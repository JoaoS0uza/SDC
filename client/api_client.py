# ============================================================
#  client/api_client.py
#  Cliente HTTP para o servidor + fallback offline
#  Refatorado (A2): urllib bloqueante -> httpx com retries/timeout.
# ============================================================

import os
import json
import time
import threading
from dataclasses import dataclass
from typing import List, Dict, Any, Optional

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False
    httpx = None  # type: ignore[assignment]

from .database import local_db
try:
    from ..version import __version__
except ImportError:
    from . import __version__
from .config import DEFAULT_SERVER_URL, SERVER_CONFIG_PATH


@dataclass(frozen=True)
class ApiError(Exception):
    """Erro da API com categoria para tratamento diferenciado."""
    message: str
    category: str  # "auth", "timeout", "server", "network", "unknown"


class ApiClient:
    """Cliente HTTP para o SNF Compras Server com fallback offline.

    Usa httpx.Client persistente com timeout configurável e retries
    automaticos em falhas transientes de rede.
    """

    def __init__(self, timeout: int = 5) -> None:
        self.server_url = self._discover_server()
        self.windows_user = os.environ.get("USERNAME", "unknown")
        self._online = False
        self._last_check = 0.0
        self._sync_thread: Optional[threading.Thread] = None
        self._sync_running = False
        self._timeout = timeout

        if HTTPX_AVAILABLE and httpx is not None:
            transport = httpx.HTTPTransport(retries=2)
            self._client = httpx.Client(
                transport=transport,
                timeout=httpx.Timeout(timeout, connect=3.0),
                headers={
                    "Content-Type": "application/json",
                    "X-Windows-User": self.windows_user,
                    "User-Agent": f"SNF-Client/{__version__}",
                },
            )
        else:
            self._client = None
            # Fallback para urllib se httpx não estiver instalado
            from urllib.request import urlopen, Request
            from urllib.error import URLError, HTTPError
            from urllib.parse import urlencode
            self._urlopen = urlopen
            self._Request = Request
            self._URLError = URLError
            self._HTTPError = HTTPError
            self._urlencode = urlencode

    def _discover_server(self) -> str:
        """Descobre URL do servidor via arquivo de config ou fallback."""
        if os.path.exists(SERVER_CONFIG_PATH):
            try:
                with open(SERVER_CONFIG_PATH, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    ip = cfg.get("server_ip", "localhost")
                    port = cfg.get("port", 8000)
                    return f"http://{ip}:{port}"
            except Exception:
                pass

        env_url = os.environ.get("SNF_SERVER_URL")
        if env_url:
            return env_url

        return DEFAULT_SERVER_URL

    def _make_request(
        self,
        endpoint: str,
        method: str = "GET",
        data: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Faz requisição HTTP para o servidor com tratamento de status.

        Distingue erros por categoria:
        - 401/403 -> ApiError(category="auth")
        - timeout -> ApiError(category="timeout")
        - 5xx -> ApiError(category="server")
        - network -> ApiError(category="network")
        """
        url = f"{self.server_url}{endpoint}"
        to = timeout if timeout is not None else self._timeout

        if self._client is not None:
            try:
                if method == "GET" and data:
                    response = self._client.get(url, params=data, timeout=to)
                elif method == "POST" and data:
                    response = self._client.post(url, json=data, timeout=to)
                else:
                    response = self._client.request(method, url, timeout=to)

                if response.status_code in (401, 403):
                    # Propaga o detalhe do servidor (ex.: "Senha incorreta")
                    detail = ""
                    try:
                        detail = response.json().get("detail", "")
                    except Exception:
                        pass
                    raise ApiError(
                        detail or f"Acesso negado ({response.status_code})",
                        category="auth"
                    )
                if response.status_code == 400:
                    detail = ""
                    try:
                        detail = response.json().get("detail", "")
                    except Exception:
                        pass
                    raise ApiError(
                        detail or f"Requisição invalida (400)", category="server"
                    )
                if response.status_code >= 500:
                    raise ApiError(
                        f"Erro no servidor ({response.status_code})", category="server"
                    )
                response.raise_for_status()
                return response.json()

            except ApiError:
                raise
            except httpx.TimeoutException as exc:
                raise ApiError("Timeout na conexão com servidor", category="timeout") from exc
            except httpx.ConnectError as exc:
                raise ApiError("Falha de conexão com servidor", category="network") from exc
            except httpx.HTTPStatusError as exc:
                raise ApiError(f"HTTP {exc.response.status_code}", category="server") from exc
            except Exception as exc:
                raise ApiError(f"Erro inesperado: {exc}", category="unknown") from exc
        else:
            # Fallback urllib
            headers = {
                "Content-Type": "application/json",
                "X-Windows-User": self.windows_user,
            }
            try:
                if method == "GET" and data:
                    url += "?" + self._urlencode(data)
                    req = self._Request(url, headers=headers, method="GET")
                elif method == "POST" and data:
                    req = self._Request(
                        url, data=json.dumps(data).encode("utf-8"),
                        headers=headers, method="POST"
                    )
                else:
                    req = self._Request(url, headers=headers, method=method)

                with self._urlopen(req, timeout=to) as response:
                    return json.loads(response.read().decode("utf-8"))
            except (self._URLError, self._HTTPError, TimeoutError):
                return None
            except Exception:
                return None

    def is_online(self, force_check: bool = False) -> bool:
        """Verifica se servidor esta acessível."""
        now = time.time()
        if not force_check and (now - self._last_check) < 10:
            return self._online

        if self._client is not None:
            try:
                response = self._client.get(
                    f"{self.server_url}/api/health", timeout=2
                )
                self._online = (
                    response.status_code == 200
                    and response.json().get("status") == "ok"
                )
            except Exception:
                self._online = False
        else:
            result = self._make_request("/api/health", timeout=2)
            self._online = result is not None and result.get("status") == "ok"

        self._last_check = now
        return self._online

    # ============================================================
    #  BUSCA
    # ============================================================

    def search(
        self, query: str, search_type: str = "supplier", limit: int = 500
    ) -> List[Dict[str, Any]]:
        """Busca pedidos. Tenta servidor primeiro, fallback para local."""
        if self.is_online():
            try:
                result = self._make_request(
                    "/api/search", "GET",
                    {"q": query, "type": search_type, "limit": limit}
                )
                if result is not None:
                    threading.Thread(
                        target=self._update_local_index_from_result,
                        args=(result,), daemon=True
                    ).start()
                    return result
            except ApiError:
                pass  # Fallback offline

        return local_db.search_local(query, search_type, limit)

    def _update_local_index_from_result(self, results: List[Dict[str, Any]]) -> None:
        """Atualiza índice local com resultados do servidor."""
        for item in results:
            local_db.upsert_local_order(
                pc_number=item.get("pc_number", ""),
                year=item.get("year", ""),
                supplier=item.get("supplier", ""),
                folder_name=item.get("folder_name", ""),
                full_path=item.get("full_path", ""),
            )

    # ============================================================
    #  FOLLOW-UP
    # ============================================================

    def get_followups(self, filter_type: str = "Todos") -> List[Dict[str, Any]]:
        """Lista follow-ups."""
        if self.is_online():
            try:
                result = self._make_request(
                    "/api/followup", "GET", {"filter_type": filter_type}
                )
                if result is not None:
                    return result
            except ApiError:
                pass
        return []

    def add_followup(
        self,
        pc_number: str,
        status: str,
        observation: str,
        promised_date: str = "",
        reminder_date: str = "",
    ) -> Dict[str, Any]:
        """Registra follow-up.

        Tenta servidor primeiro; só enfileira localmente se offline
        ou se o servidor falhar.
        """
        payload = {
            "pc_number": pc_number,
            "user_windows": self.windows_user,
            "status": status,
            "observation": observation,
            "promised_date": promised_date,
            "reminder_date": reminder_date,
        }

        if self.is_online():
            try:
                result = self._make_request("/api/followup", "POST", payload)
                if result is not None and result.get("success"):
                    return result
            except ApiError:
                pass

        # Fallback: enfileira para sync posterior
        local_db.enqueue("/api/followup", payload)
        return {
            "success": True,
            "message": "Tratativa salva localmente. Sincronizara quando o servidor voltar.",
        }

    def get_history(self, pc_number: str) -> List[Dict[str, Any]]:
        """Retorna histórico de um PC."""
        if self.is_online():
            try:
                result = self._make_request(
                    f"/api/followup/{pc_number}/history", "GET"
                )
                if result is not None:
                    return result
            except ApiError:
                pass
        return []

    def get_followup_items(self, pc_number: str) -> List[str]:
        """Retorna todos os itens de um PC (múltiplos itens por PC).

        Tenta servidor primeiro; fallback para banco local se offline.
        """
        if self.is_online():
            try:
                result = self._make_request(
                    f"/api/followup/{pc_number}/items", "GET"
                )
                if result is not None:
                    items = [item.get("item_description", "") for item in result]
                    # Atualiza cache local em background
                    threading.Thread(
                        target=self._update_local_items,
                        args=(pc_number, items),
                        daemon=True,
                    ).start()
                    return items
            except ApiError:
                pass
        return local_db.get_local_followup_items(pc_number)

    def _update_local_items(self, pc_number: str, items: List[str]) -> None:
        """Atualiza cache local de itens de um PC."""
        local_db.clear_local_followup_items_for_pc(pc_number)
        for desc in items:
            local_db.add_local_followup_item(pc_number, desc)

    # ============================================================
    #  SYNC
    # ============================================================

    def sync(self) -> Dict[str, Any]:
        """Solicita sincronização com SharePoint."""
        if self.is_online():
            try:
                return (
                    self._make_request("/api/sync", "POST", {})
                    or {"success": False, "message": "Erro no sync"}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline. Sync não disponível."}

    # ============================================================
    #  ADMIN
    # ============================================================

    def portal_users_list(self) -> Dict[str, Any]:
        """Lista os acessos ao portal (admin)."""
        return self._make_request("/api/admin/portal-users", "GET", {})

    def portal_users_upsert(self, username: str, role: str,
                            sectors: str) -> Dict[str, Any]:
        """Cadastra ou atualiza acesso ao portal (admin)."""
        body = {"username": username, "role": role, "sectors": sectors}
        return self._make_request("/api/admin/portal-users", "POST", body)

    def portal_sectors(self) -> Dict[str, Any]:
        """Lista os setores distintos do follow-up (admin)."""
        return self._make_request("/api/admin/portal-sectors", "GET", {})

    def portal_users_remove(self, username: str) -> Dict[str, Any]:
        """Remove acesso ao portal (admin)."""
        return self._make_request(
            f"/api/admin/portal-users/{username}", "DELETE", {}
        )

    def reindex(self, years: Optional[List[str]] = None) -> Dict[str, Any]:
        """Solicita reindexação, completa ou por ano (timeout: 5 minutos).

        Args:
            years: Anos a reindexar (ex.: ["2019", "2021"]).
                None ou vazio reindexa todos.
        """
        body = {"years": years} if years else {}
        if self.is_online():
            try:
                return (
                    self._make_request(
                        "/api/admin/reindex", "POST", body, timeout=300
                    )
                    or {"success": False}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline."}

    def admin_password_status(self) -> Dict[str, Any]:
        """Informa se a senha de admin já foi definida."""
        if self.is_online():
            try:
                return (
                    self._make_request("/api/admin/password-status", "GET")
                    or {"password_set": False}
                )
            except ApiError as exc:
                return {"password_set": False, "message": exc.message}
        return {"password_set": False, "message": "Servidor offline."}

    def set_admin_password(self, current_password: str, new_password: str) -> Dict[str, Any]:
        """Define ou troca a senha de admin no servidor."""
        if self.is_online():
            try:
                return (
                    self._make_request(
                        "/api/admin/password", "POST",
                        {"current_password": current_password,
                         "new_password": new_password}
                    )
                    or {"success": False}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline."}

    def report_update_result(
        self, version: str, result: str,
        detail: str = "", client_version: str = ""
    ) -> Dict[str, Any]:
        """Reporta ao servidor o resultado de uma tentativa de atualização."""
        if self.is_online():
            try:
                return (
                    self._make_request(
                        "/api/updates/report", "POST",
                        {"version": version, "result": result,
                         "detail": detail, "client_version": client_version}
                    )
                    or {"success": False}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline."}

    def delete_followups(self, password: str, pc_number: str = "") -> Dict[str, Any]:
        """Apaga follow-ups (um PC específico ou todos, se pc_number vazio)."""
        if self.is_online():
            try:
                return (
                    self._make_request(
                        "/api/admin/followups/delete", "POST",
                        {"password": password, "pc_number": pc_number}
                    )
                    or {"success": False}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline."}

    def send_feedback(self, category: str, message: str,
                      allow_contact: bool = False) -> Dict[str, Any]:
        """Envia feedback/suporte; o servidor manda e-mail anônimo."""
        if self.is_online():
            try:
                return (
                    self._make_request(
                        "/api/feedback", "POST",
                        {"category": category, "message": message,
                         "allow_contact": allow_contact}
                    )
                    or {"success": False}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline."}

    def get_users(self) -> List[Dict[str, Any]]:
        """Lista usuários."""
        if self.is_online():
            try:
                result = self._make_request("/api/admin/users", "GET")
                if result is not None:
                    return result
            except ApiError:
                pass
        return []

    def add_admin(self, windows_user: str) -> Dict[str, Any]:
        """Promove usuário a admin."""
        if self.is_online():
            try:
                return (
                    self._make_request(
                        f"/api/admin/user?windows_user={windows_user}", "POST", {}
                    )
                    or {"success": False}
                )
            except ApiError as exc:
                return {"success": False, "message": exc.message}
        return {"success": False, "message": "Servidor offline."}

    # ============================================================
    #  SYNC THREAD
    # ============================================================

    def start_sync_thread(self) -> None:
        """Inicia thread que envia fila local periodicamente."""
        if self._sync_running:
            return
        self._sync_running = True
        self._sync_thread = threading.Thread(target=self._sync_worker, daemon=True)
        self._sync_thread.start()

    def stop_sync_thread(self) -> None:
        """Para thread de sync."""
        self._sync_running = False

    def _sync_worker(self) -> None:
        """Worker que processa fila local a cada 5 segundos."""
        while self._sync_running:
            if self.is_online():
                pending = local_db.get_pending(limit=10)
                for item in pending:
                    try:
                        result = self._make_request(
                            item["endpoint"], "POST", item["payload"]
                        )
                        if result is not None and result.get("success"):
                            local_db.mark_synced(item["id"])
                        else:
                            local_db.mark_failed(item["id"])
                    except ApiError:
                        local_db.mark_failed(item["id"])
            time.sleep(5)

    def get_pending_count(self) -> int:
        """Retorna número de itens pendentes na fila."""
        return local_db.get_pending_count()

    def close(self) -> None:
        """Fecha o cliente HTTP persistente."""
        if self._client is not None:
            self._client.close()


# Instância global
api = ApiClient()