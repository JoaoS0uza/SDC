# ============================================================
#  main.py
#  Servidor FastAPI — SNF Compras Server
# ============================================================

import asyncio
import os
import sys
import json
import logging
from datetime import datetime
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import (
    FastAPI, HTTPException, Depends, Header, WebSocket, WebSocketDisconnect,
    BackgroundTasks, UploadFile, File, Form
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, Response

try:
    from ..version import __version__, __build_date__
except ImportError:
    __version__ = "2.0.0"
    __build_date__ = "2026-08-07"
from .config import (
    HOST,
    PORT,
    DB_PATH,
    LOCAL_EXCEL_PATH,
    DEFAULT_SHAREPOINT_URL,
    setup_logging,
)
from .models import (
    SearchRequest, SearchResult, FollowUpRecord, FollowUpAddRequest,
    ReindexRequest, PortalUserRequest,
    FollowUpHistoryEntry, SyncResult, UserPermission, HealthCheck, ServerConfig,
    AdminPasswordRequest, AdminDeleteFollowupsRequest, FeedbackRequest,
    UpdateReportRequest
)
from . import database
from . import update_store

setup_logging()
from .database import (
    get_db, search_orders_fts, get_order_count,
    get_followup_list, add_followup_tratativa, get_followup_history,
    get_followup_items,
    check_user_access, add_admin_user, get_all_users,
    get_config, set_config,
    admin_password_is_set, set_admin_password, verify_admin_password,
    delete_followup, delete_all_followups
)
from .auth import get_current_user, require_admin
from .indexer import index_manager, full_reindex, discover_year_folders
from .auto_reindex import start_scheduler
from .portal import router as portal_router
from .followup_sync import sync_from_excel
from .mailer import send_feedback, MailerError


# ============================================================
#  LIFESPAN — Inicialização e Shutdown
# ============================================================

import threading

_indexing_thread: Optional[threading.Thread] = None
_indexing_status = {"running": False, "total": 0, "completed": 0}


def _background_reindex():
    """Roda indexação em thread separada para não bloquear o servidor."""
    global _indexing_status
    _indexing_status["running"] = True
    try:
        result = full_reindex()
        _indexing_status["completed"] = result.get("indexed_count", 0)
    except Exception as e:
        print(f"[Server] Erro na indexação: {e}")
    finally:
        _indexing_status["running"] = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gerencia ciclo de vida do servidor."""
    print("[Server] Iniciando SNF Compras Server v2.0.0...")

    # Inicializa banco de dados
    db = get_db()
    print(f"[Server] Banco: {DB_PATH}")

    # Inicia watchdog e agendador da varredura incremental (00:00 e 12:00)
    index_manager.start()
    start_scheduler()

    # Reindexação inicial em background (não bloqueia startup)
    count = get_order_count()
    if count == 0:
        print("[Server] Banco vazio. Iniciando indexação em background...")
        global _indexing_thread
        _indexing_thread = threading.Thread(target=_background_reindex, daemon=True)
        _indexing_thread.start()
    else:
        print(f"[Server] Pedidos já indexados: {count}")

    yield

    # Shutdown
    print("[Server] Encerrando...")
    index_manager.stop()
    if _indexing_thread and _indexing_thread.is_alive():
        _indexing_thread.join(timeout=5)
    db.close()
    print("[Server] Parado.")


# ============================================================
#  APP FASTAPI
# ============================================================

app = FastAPI(
    title="SNF Compras Server",
    description="Servidor de busca e follow-up para ordens de compra SNF",
    version=__version__,
    lifespan=lifespan
)

# Portal de tratativas por setor (páginas + API, isolamento por CC no servidor)
app.include_router(portal_router)

# CORS — permite acesso da rede interna
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
#  WEBSOCKET — Notificações em Tempo Real
# ============================================================

class ConnectionManager:
    """Gerencia conexões WebSocket de forma thread-safe com asyncio.Lock.

    Todas as operações mutáveis (connect, disconnect, broadcast) são
    serializadas para evitar race conditions entre múltiplas corrotinas.
    """

    def __init__(self) -> None:
        self._active_connections: List[WebSocket] = []
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        """Aceita e registra uma nova conexão WebSocket."""
        await websocket.accept()
        async with self._lock:
            self._active_connections.append(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove uma conexão WebSocket da lista ativa."""
        async with self._lock:
            if websocket in self._active_connections:
                self._active_connections.remove(websocket)

    async def broadcast(self, message: dict) -> None:
        """Envia mensagem JSON para todas as conexões ativas.

        Conexões que falharem no envio são coletadas e removidas
        após a iteração, evitando mutação durante o loop.
        """
        disconnected: List[WebSocket] = []
        async with self._lock:
            # Cópia a lista para evitar hold do lock durante I/O.
            connections = list(self._active_connections)

        for conn in connections:
            try:
                await conn.send_json(message)
            except Exception:
                disconnected.append(conn)

        if disconnected:
            async with self._lock:
                for conn in disconnected:
                    if conn in self._active_connections:
                        self._active_connections.remove(conn)


manager = ConnectionManager()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            # Echo ou processamento de mensagens do cliente
            await websocket.send_json(
                {"type": "pong", "time": datetime.now().isoformat()}
            )
    except WebSocketDisconnect:
        await manager.disconnect(websocket)


# ============================================================
#  ENDPOINTS DE BUSCA
# ============================================================

@app.get("/api/search", response_model=List[SearchResult])
async def search_orders(
    q: str,
    type: str = "supplier",
    limit: int = 500,
    user: dict = Depends(get_current_user)
):
    """Busca pedidos por fornecedor, material ou número do PC."""
    if not q or len(q.strip()) < 1:
        raise HTTPException(status_code=400, detail="Termo de busca vazio")
    
    results = search_orders_fts(q.strip(), type, limit)
    return results


# ============================================================
#  ENDPOINTS DE FOLLOW-UP
# ============================================================

@app.get("/api/followup")
async def list_followups(
    filter_type: str = "Todos",
    user: dict = Depends(get_current_user)
):
    """Lista todos os follow-ups com filtros."""
    results = get_followup_list(filter_type)
    return results


@app.post("/api/followup")
async def add_followup(
    request: FollowUpAddRequest,
    user: dict = Depends(get_current_user)
):
    """Registra nova tratativa de follow-up."""
    try:
        success = add_followup_tratativa(
            pc_number=request.pc_number,
            user_windows=request.user_windows,
            fu_status=request.status,
            observation=request.observation,
            promised_date=request.promised_date or "",
            reminder_date=request.reminder_date or ""
        )
        
        # Notifica todos os clientes conectados
        await manager.broadcast({
            "type": "followup_updated",
            "pc_number": request.pc_number,
            "user": request.user_windows,
            "status": request.status
        })
        
        return {"success": True, "message": "Tratativa registrada com sucesso."}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/followup/{pc_number}/history")
async def get_history(
    pc_number: str,
    user: dict = Depends(get_current_user)
):
    """Retorna histórico de tratativas de um PC."""
    history = get_followup_history(pc_number)
    return history


@app.get("/api/followup/{pc_number}/items")
async def get_items(
    pc_number: str,
    user: dict = Depends(get_current_user)
):
    """Retorna todos os itens de um PC (múltiplos itens por PC)."""
    items = get_followup_items(pc_number)
    return [{"item_description": desc} for desc in items]


# ============================================================
#  ENDPOINT DE SYNC (SHAREPOINT)
# ============================================================

@app.post("/api/sync", response_model=SyncResult)
async def sync_followup(
    background_tasks: BackgroundTasks,
    source: str = "AUTO",
    user: dict = Depends(get_current_user)
):
    """Sincroniza follow-up com planilha do SharePoint."""
    # sync_from_excel é bloqueante e usa COM (Excel): NÃO pode rodar
    # na thread do event loop — causa deadlocks e respostas corrompidas
    # ("Response content longer than Content-Length"). Roda em threadpool.
    from starlette.concurrency import run_in_threadpool
    result = await run_in_threadpool(sync_from_excel, source)
    
    if result["success"]:
        await manager.broadcast({
            "type": "sync_completed",
            "processed": result["processed_count"],
            "sheet": result.get("sheet_used", "")
        })
    
    return result


# ============================================================
#  ENDPOINTS ADMIN
# ============================================================

@app.post("/api/admin/reindex")
async def admin_reindex(
    request: Optional[ReindexRequest] = None,
    user: dict = Depends(require_admin),
):
    """Reindexa pastas, completa ou por ano (executa em background).

    Inicia a reindexação via executor e retorna imediatamente.
    O cliente acompanha o progresso via health check (campo ``indexing``)
    ou pelo arquivo de log ``logs/server.log``.
    """
    _log = logging.getLogger("snf_server")

    years = request.years if request else None
    if years is not None:
        valid_years = {p.rsplit(" ", 1)[-1] for p in discover_year_folders()}
        invalid = [y for y in years if y not in valid_years]
        if invalid:
            raise HTTPException(
                status_code=400,
                detail=f"Anos inválidos: {invalid}. Válidos: {sorted(valid_years)}",
            )
        if not years:
            years = None

    def _do_reindex():
        _indexing_status["running"] = True
        _indexing_status["scope"] = years or "todos"
        try:
            result = full_reindex(years=years)
            _indexing_status["completed"] = result.get("indexed_count", 0)
            _log.info(f"[REINDEX] Concluída: {result}")
        except Exception as e:
            _log.error(f"[REINDEX] Erro: {e}", exc_info=True)
        finally:
            _indexing_status["running"] = False

    # Roda em thread separada via asyncio — mais confiável que threading.Thread
    asyncio.get_running_loop().run_in_executor(None, _do_reindex)

    scope_label = ", ".join(years) if years else "todos os anos"
    return {
        "success": True,
        "started": True,
        "scope": scope_label,
        "message": (
            f"Reindexação de {scope_label} iniciada em background. "
            "Acompanhe via health check (campo indexing) ou logs/server.log."
        ),
    }


@app.get("/api/admin/password-status")
async def admin_password_status(user: dict = Depends(require_admin)):
    """Informa se a senha de admin (ações destrutivas) já foi definida."""
    return {"password_set": admin_password_is_set()}


@app.post("/api/admin/password")
async def admin_set_password(
    request: AdminPasswordRequest,
    user: dict = Depends(require_admin)
):
    """Define ou troca a senha de admin.

    Se já existe senha, a atual precisa ser informada e valida.
    """
    if admin_password_is_set():
        if not verify_admin_password(request.current_password):
            raise HTTPException(status_code=403, detail="Senha atual incorreta.")
    try:
        set_admin_password(request.new_password)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"success": True, "message": "Senha de administrador atualizada."}


@app.post("/api/admin/followups/delete")
async def admin_delete_followups(
    request: AdminDeleteFollowupsRequest,
    user: dict = Depends(require_admin)
):
    """Apaga follow-ups — exige role admin E a senha de admin.

    Com pc_number preenchido, apaga apenas aquele PC (registro,
    histórico e itens). Vazio, apaga TODOS os follow-ups.
    """
    if not admin_password_is_set():
        raise HTTPException(
            status_code=400,
            detail="Nenhuma senha de administrador definida. Defina-a antes de excluir."
        )
    if not verify_admin_password(request.password):
        raise HTTPException(status_code=403, detail="Senha de administrador incorreta.")

    pc = request.pc_number.strip()
    if pc:
        deleted = delete_followup(pc)
        scope = f"PC {pc}"
    else:
        deleted = delete_all_followups()
        scope = "todos os follow-ups"

    # Notifica clientes conectados para recarregar a grade
    await manager.broadcast({
        "type": "followup_updated",
        "pc_number": pc or "*",
        "user": user.get("windows_user", ""),
        "status": "deleted"
    })

    return {
        "success": True,
        "deleted_rows": deleted,
        "message": f"Excluido(s): {scope} ({deleted} registros removidos)."
    }


# ============================================================
#  CANAL DE ATUALIZAÇÕES
# ============================================================

@app.get("/api/updates/latest")
async def updates_latest():
    """Retorna os metadados da atualização mais recente (ou 204 se não houver).

    Resposta pública: não inclui chaves nem dados internos — apenas os
    metadados assinados que o cliente verifica localmente.
    """
    latest = update_store.get_latest()
    if not latest:
        return Response(status_code=204)
    return latest


@app.get("/api/updates/download")
async def updates_download():
    """Entrega o instalador da atualização mais recente."""
    path = update_store.get_installer_path()
    if path is None:
        raise HTTPException(status_code=404, detail="Nenhuma atualização disponível.")
    return FileResponse(
        str(path),
        filename=path.name,
        media_type="application/octet-stream"
    )


@app.post("/api/updates/report")
async def updates_report(request: UpdateReportRequest):
    """Recebe telemetria do cliente sobre uma tentativa de atualização."""
    update_store.record_report(request.model_dump())
    return {"success": True}


@app.post("/api/admin/updates/publish")
async def admin_publish_update(
    file: UploadFile = File(...),
    version: str = Form(...),
    sha256: str = Form(...),
    signature: str = Form(...),
    publisher_pubkey: str = Form(...),
    notes: str = Form(""),
    mandatory: bool = Form(False),
    min_client_version: str = Form("0.0.0"),
    published_at: str = Form(...),
    password: str = Form(...),
    user: dict = Depends(require_admin)
):
    """Publica uma nova atualização (uso exclusivo do app Publisher).

    Exige role admin E a senha de administrador. Além disso, os metadados
    precisam estar assinados com a chave privada do Publisher (Ed25519) e
    a chave pública precisa ser a mesma fixada na primeira publicação.
    """
    if not admin_password_is_set():
        raise HTTPException(
            status_code=400,
            detail="Nenhuma senha de administrador definida. Defina-a antes de publicar."
        )
    if not verify_admin_password(password):
        raise HTTPException(status_code=403, detail="Senha de administrador incorreta.")

    file_bytes = await file.read()
    meta = {
        "version": version.strip(),
        "min_client_version": min_client_version.strip() or "0.0.0",
        # published_at vem do Publisher e faz parte do payload assinado —
        # o servidor NÃO pode regenerá-lo, senão invalida a assinatura.
        "published_at": published_at.strip(),
        "filename": file.filename or "",
        "size": len(file_bytes),
        "sha256": sha256.strip().lower(),
        "signature": signature.strip(),
        "notes": notes,
        "mandatory": bool(mandatory),
    }

    try:
        published = update_store.publish(
            file_bytes=file_bytes,
            meta=meta,
            publisher_public_key_pem=publisher_pubkey,
            published_by=user.get("windows_user", "desconhecido"),
        )
    except update_store.UpdateStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return {"success": True, "version": published["version"], "sha256": published["sha256"]}


@app.post("/api/admin/updates/retract")
async def admin_retract_update(
    request: AdminDeleteFollowupsRequest,
    user: dict = Depends(require_admin)
):
    """Retira do ar a atualização mais recente (clientes param de vê-la)."""
    if not admin_password_is_set():
        raise HTTPException(
            status_code=400,
            detail="Nenhuma senha de administrador definida. Defina-a antes de retrair."
        )
    if not verify_admin_password(request.password):
        raise HTTPException(status_code=403, detail="Senha de administrador incorreta.")

    removed = update_store.retract(user.get("windows_user", "desconhecido"))
    if not removed:
        raise HTTPException(status_code=404, detail="Não há atualização publicada para retrair.")
    return {"success": True, "message": "Atualização retirada do ar."}


@app.get("/api/admin/updates/adoption")
async def admin_updates_adoption(user: dict = Depends(require_admin)):
    """Painel de adoção: relatórios de atualização enviados pelos clientes."""
    return {
        "latest": update_store.get_latest(),
        "reports": update_store.get_adoption(),
    }


@app.post("/api/admin/user")
async def admin_add_user(
    windows_user: str,
    user: dict = Depends(require_admin)
):
    """Promove usuário existente a admin.

    Regra de segurança: o usuário deve ter acessado o sistema pelo menos
    uma vez (auto-cadastro como 'user') para ser promovido. Isso evita
    cadastro de usuários fantasmas que nunca logaram.
    """
    from .database import user_exists

    clean_user = windows_user.split("\\")[-1].lower()
    admin_user = user.get("windows_user", "unknown")

    if not user_exists(clean_user):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Usuário '{clean_user}' não encontrado. "
                "O usuário deve acessar o sistema pelo menos uma vez "
                "antes de ser promovido a admin."
            )
        )

    result = add_admin_user(clean_user)

    # Auditoria: loga quem promoveu quem
    logger = logging.getLogger("snf_server")
    logger.info("AUDIT: Admin '%s' promoveu usuário '%s' a admin", admin_user, clean_user)

    return result


# ------------------------------------------------------------
#  Admin do Portal de Tratativas — acessos por setor (Etapa 4)
# ------------------------------------------------------------

@app.get("/api/admin/portal-users")
async def admin_portal_users(user: dict = Depends(require_admin)):
    """Lista os acessos cadastrados no portal."""
    return {"success": True, "users": database.list_portal_access()}


@app.post("/api/admin/portal-users")
async def admin_portal_users_upsert(
    payload: PortalUserRequest,
    user: dict = Depends(require_admin),
):
    if payload.role not in ("usuario", "almoxarifado", "admin", "setor"):
        raise HTTPException(status_code=400, detail="Papel inválido.")
    database.upsert_portal_access(
        payload.username.strip(), payload.role,
        [s.strip() for s in payload.sectors.split(",") if s.strip()],
    )
    _log = logging.getLogger("snf_server")
    _log.info(
        "AUDIT: admin '%s' cadastrou portal '%s' papel=%s setores=%s",
        user.get("username"), payload.username, payload.role,
        payload.sectors,
    )
    return {"success": True,
            "message": f"Acesso de '{payload.username}' salvo."}


@app.get("/api/admin/portal-sectors")
async def admin_portal_sectors(user: dict = Depends(require_admin)):
    """Setores distintos do follow-up (para a lista de seleção)."""
    return {"success": True, "sectors": database.list_sectors()}


@app.delete("/api/admin/portal-users/{username}")
async def admin_portal_users_delete(
    username: str, user: dict = Depends(require_admin)
):
    if database.delete_portal_access(username):
        return {"success": True,
                "message": f"Acesso de '{username}' removido."}
    return {"success": False, "message": f"'{username}' não tinha acesso."}


@app.get("/api/admin/users")
async def admin_list_users(
    user: dict = Depends(require_admin)
):
    """Lista todos os usuários cadastrados."""
    return get_all_users()


# ============================================================
#  ENDPOINTS DE USUÁRIO
# ============================================================

@app.get("/api/user/me")
async def get_me(
    x_windows_user: Optional[str] = Header(None)
):
    """Retorna informações do usuário logado."""
    if not x_windows_user:
        raise HTTPException(status_code=401, detail="Header X-Windows-User ausente")
    
    result = check_user_access(x_windows_user)
    return result


# ============================================================
#  HEALTH CHECK
# ============================================================

@app.post("/api/feedback")
async def submit_feedback(
    request: FeedbackRequest,
    user: dict = Depends(get_current_user)
):
    """Recebe feedback/suporte e envia e-mail anônimo ao responsável.

    O e-mail sai da conta do Outlook da máquina servidora — o usuário
    não aparece, salvo se autorizar contato.
    """
    try:
        send_feedback(
            category=request.category,
            message=request.message,
            allow_contact=request.allow_contact,
            windows_user=user.get("windows_user", ""),
        )
        return {"success": True, "message": "Feedback enviado. Obrigado!"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except MailerError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/health", response_model=HealthCheck)
async def health_check():
    """Verifica status do servidor."""
    return HealthCheck(
        status="ok",
        version=__version__,
        database=DB_PATH,
        indexed_orders=get_order_count(),
        indexing=_indexing_status,
        server_time=datetime.now().isoformat(),
        years=[p.rsplit(" ", 1)[-1] for p in discover_year_folders()]
    )


@app.get("/api/version")
async def get_version():
    """Retorna versão do servidor."""
    return {"version": __version__, "build": __build_date__}


# ============================================================
#  CONFIGURAÇÃO DO SERVIDOR
# ============================================================

@app.get("/api/config")
async def get_server_config():
    """Retorna configuração publica do servidor."""
    return ServerConfig(
        server_ip=HOST,
        port=PORT,
        version=__version__,
        last_updated=datetime.now().isoformat()
    )


@app.get("/api/admin/sharepoint-config")
async def get_sharepoint_config(user: dict = Depends(require_admin)):
    """Retorna configuração atual do SharePoint para follow-up."""
    from .config import SHAREPOINT_USER, SHAREPOINT_PASS, LOCAL_EXCEL_PATH, DEFAULT_SHAREPOINT_URL
    return {
        "local_excel_path": LOCAL_EXCEL_PATH or "",
        "sharepoint_url": DEFAULT_SHAREPOINT_URL,
        "sharepoint_user_configured": bool(SHAREPOINT_USER),
        "sharepoint_pass_configured": bool(SHAREPOINT_PASS),
        "env_vars": {
            "SNF_EXCEL_PATH": "Caminho local do .xlsb (OneDrive sync, opcional)",
            "SNF_SP_USER": "Email do SharePoint (ex: jsouza@flopamdobrasil.com.br)",
            "SNF_SP_PASS": "Senha do SharePoint",
        },
        "instructions": (
            "Configure as credenciais via variaveis de ambiente:\n"
            "  [Environment]::SetEnvironmentVariable('SNF_SP_USER', 'seu_email', 'User')\n"
            "  [Environment]::SetEnvironmentVariable('SNF_SP_PASS', 'sua_senha', 'User')\n"
            "Reinicie o servidor após configurar."
        ),
    }


@app.post("/api/admin/sharepoint-config")
async def set_sharepoint_config(
    local_path: str = "",
    user: dict = Depends(require_admin)
):
    """Salva caminho local do Excel no banco de configurações."""
    set_config("local_excel_path", local_path)
    return {
        "success": True,
        "message": "Caminho salvo. Reinicie o servidor para aplicar.",
        "local_excel_path": local_path,
    }


# ============================================================
#  TRATAMENTO DE ERROS
# ============================================================

@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    """Preserva status code e detalhe de HTTPException (401, 403, 400, etc)."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "message": exc.detail}
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    """Retorna 422 com detalhes de validação do Pydantic."""
    return JSONResponse(
        status_code=422,
        content={
            "success": False,
            "message": "Erro de validação nos dados enviados",
            "detail": exc.errors()
        }
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    """Catch-all: apenas erros genuinamente inesperados."""
    logger = logging.getLogger("snf_server")
    logger.exception("Erro não tratado: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"success": False, "message": f"Erro interno: {str(exc)}"}
    )


# ============================================================
#  MAIN — Ponto de entrada
# ============================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")