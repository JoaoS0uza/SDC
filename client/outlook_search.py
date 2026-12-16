
# ============================================================
# client/outlook_search.py
#
# Busca otimizada de e-mails em todos os armazenamentos
# disponíveis no perfil do Outlook.
#
# Mecanismo principal:
#   - Outlook Content Indexer
#   - DASL / ci_phrasematch
#   - Folder.GetTable()
#
# Pesquisa:
#   - Assunto
#   - Corpo do e-mail
#   - Conteúdo indexado de anexos
#   - Pastas e subpastas
#   - Arquivos PST conectados
#
# Fallback:
#   - Busca convencional quando a indexação não estiver
#     disponível ou falhar em determinada pasta.
#
# Requisitos:
#   - Windows
#   - Outlook desktop clássico
#   - pywin32
# ============================================================

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import threading
import time


# ============================================================
# EXCEÇÕES E CONFIGURAÇÕES
# ============================================================

class OutlookUnavailableError(Exception):
    """Outlook desktop ou pywin32 indisponível."""


class _ComInit:
    """Inicializa COM na thread atual."""

    def __enter__(self):
        import pythoncom

        pythoncom.CoInitialize()
        self._pythoncom = pythoncom
        return self

    def __exit__(self, *args):
        self._pythoncom.CoUninitialize()


# Mapeia EntryID para StoreID durante a execução.
# Necessário para abrir mensagens de PSTs diferentes.
_ENTRY_STORE_MAP: Dict[str, str] = {}

# Cache de metadados das pastas. Não guarda proxies COM: cada pesquisa
# resolve os EntryIDs na thread que inicializou COM.
_FOLDER_CACHE_TTL = 300  # segundos
_FOLDER_CACHE_LOCK = threading.RLock()
_FOLDER_CACHE: List[Tuple[str, str, bool]] = []
_FOLDER_CACHE_STORES: Tuple[str, ...] = ()
_FOLDER_CACHE_CREATED_AT = 0.0

# Diagnóstico da última pesquisa (sem alterar o retorno público).
_LAST_SEARCH_METRICS: Dict[str, Any] = {}


def get_last_search_metrics() -> Dict[str, Any]:
    """Retorna tempos e contadores da última pesquisa."""
    return dict(_LAST_SEARCH_METRICS)


# Propriedades MAPI utilizadas na pesquisa indexada.
PROP_SUBJECT = "urn:schemas:httpmail:subject"

PROP_BODY = "urn:schemas:httpmail:textdescription"

PROP_ATTACHMENTS = (
    "http://schemas.microsoft.com/mapi/proptag/0x0EA5001E"
)


# ============================================================
# CONEXÃO COM OUTLOOK
# ============================================================

def _get_namespace() -> Any:
    """Obtém o namespace MAPI do Outlook."""

    try:
        import win32com.client

    except ImportError as exc:
        raise OutlookUnavailableError(
            "Biblioteca pywin32 não instalada.\n"
            "Instale com: pip install pywin32"
        ) from exc

    try:
        outlook = win32com.client.Dispatch(
            "Outlook.Application"
        )

        return outlook.GetNamespace("MAPI")

    except Exception as exc:
        raise OutlookUnavailableError(
            f"Não foi possível acessar o Outlook:\n{exc}"
        ) from exc


# ============================================================
# ESTRUTURA DE PASTAS E ARMAZENAMENTOS
# ============================================================

def _get_store_ids(namespace: Any) -> Tuple[str, ...]:
    """Obtém a assinatura atual dos armazenamentos conectados."""
    stores = namespace.Stores
    ids = []
    for i in range(1, stores.Count + 1):
        try:
            ids.append(str(stores.Item(i).StoreID))
        except Exception:
            continue
    return tuple(sorted(ids))


def _build_folder_cache(namespace: Any) -> Tuple[List[Tuple[str, str, bool]], Tuple[str, ...]]:
    """Percorre os Stores e guarda somente EntryID/StoreID/status de índice."""
    records: List[Tuple[str, str, bool]] = []
    stores = namespace.Stores
    store_ids = []

    for i in range(1, stores.Count + 1):
        try:
            store = stores.Item(i)
            store_id = str(store.StoreID)
            store_ids.append(store_id)

            try:
                indexing_enabled = bool(store.IsInstantSearchEnabled)
            except Exception:
                indexing_enabled = False

            root = store.GetRootFolder()

            def walk(folder: Any) -> None:
                try:
                    entry_id = str(folder.EntryID)
                    if entry_id:
                        records.append((entry_id, store_id, indexing_enabled))
                except Exception:
                    pass
                try:
                    children = folder.Folders
                    for j in range(1, children.Count + 1):
                        try:
                            walk(children.Item(j))
                        except Exception:
                            continue
                except Exception:
                    pass

            walk(root)
        except Exception:
            continue

    return records, tuple(sorted(store_ids))


def _get_all_folders(
    namespace: Any,
    force_refresh: bool = False
) -> Tuple[List[Tuple[Any, str, bool]], bool]:
    """
    Resolve as pastas do cache na thread COM atual.

    Retorna (pastas, cache_hit). O cache expira em 5 minutos e é
    reconstruído se a lista de Stores mudar ou se algum EntryID ficar inválido.
    """
    global _FOLDER_CACHE, _FOLDER_CACHE_STORES, _FOLDER_CACHE_CREATED_AT

    now = time.monotonic()
    current_store_ids = _get_store_ids(namespace)

    with _FOLDER_CACHE_LOCK:
        expired = (now - _FOLDER_CACHE_CREATED_AT) >= _FOLDER_CACHE_TTL
        invalid = (
            force_refresh
            or not _FOLDER_CACHE
            or expired
            or current_store_ids != _FOLDER_CACHE_STORES
        )

        if invalid:
            records, discovered_stores = _build_folder_cache(namespace)
            _FOLDER_CACHE = records
            _FOLDER_CACHE_STORES = discovered_stores
            _FOLDER_CACHE_CREATED_AT = time.monotonic()
            cache_hit = False
        else:
            records = list(_FOLDER_CACHE)
            cache_hit = True

    resolved: List[Tuple[Any, str, bool]] = []
    failed = False
    for entry_id, store_id, indexing_enabled in records:
        try:
            folder = namespace.GetFolderFromID(entry_id, store_id)
            resolved.append((folder, store_id, indexing_enabled))
        except Exception:
            failed = True

    if failed and cache_hit and not force_refresh:
        return _get_all_folders(namespace, force_refresh=True)

    return resolved, cache_hit


# CONSTRUÇÃO DA CONSULTA INDEXADA
# ============================================================

def _build_dasl_query(query: str) -> str:
    """
    Monta consulta DASL para pesquisar simultaneamente:

      - Assunto
      - Corpo
      - Conteúdo dos anexos indexados

    Utiliza ci_phrasematch, mecanismo do Content Indexer.
    """

    # Escapa apóstrofos para evitar erros na consulta.
    term = query.replace("'", "''")

    properties = [
        PROP_SUBJECT,
        PROP_BODY,
        PROP_ATTACHMENTS
    ]

    conditions = [
        f'"{prop}" ci_phrasematch \'{term}\''
        for prop in properties
    ]

    return "@SQL=" + " OR ".join(
        f"({condition})"
        for condition in conditions
    )


# ============================================================
# PESQUISA INDEXADA
# ============================================================

def _search_indexed_folder(
    folder: Any,
    store_id: str,
    query_filter: str,
    date_from: str = ""
) -> List[Dict[str, Any]]:
    """
    Executa pesquisa indexada na pasta.

    Recupera somente os e-mails encontrados pelo índice,
    evitando percorrer e carregar o corpo de todas as mensagens.
    """

    results = []

    table = folder.GetTable(query_filter)

    while not table.EndOfTable:

        row = table.GetNextRow()

        try:
            entry_id = str(row["EntryID"] or "")

            if not entry_id:
                continue

            # Recupera a mensagem somente após a correspondência.
            mail = folder.Store.GetItem(entry_id)

        except Exception:
            # Store.GetItem não é utilizado em todas as versões.
            # A recuperação é feita pelo namespace no chamador.
            continue

        # A montagem dos resultados ocorre no chamador.
        # Esta função é mantida para compatibilidade estrutural.

    return results


def _search_indexed(
    folder: Any,
    store_id: str,
    namespace: Any,
    query_filter: str,
    date_from: str = ""
) -> List[Dict[str, Any]]:
    """Pesquisa indexada e recupera os dados das mensagens."""

    results = []

    table = folder.GetTable(query_filter)

    date_limit = (
        datetime.strptime(date_from, "%Y-%m-%d").date()
        if date_from else None
    )

    while not table.EndOfTable:

        row = table.GetNextRow()

        try:
            entry_id = str(row["EntryID"] or "")

            if not entry_id:
                continue

            # Recuperação respeitando o armazenamento de origem.
            mail = namespace.GetItemFromID(
                entry_id,
                store_id
            )

            if mail.Class != 43:
                continue

            subject = str(
                getattr(mail, "Subject", "") or ""
            )

            received = (
                getattr(mail, "ReceivedTime", None)
                or getattr(mail, "SentOn", None)
            )

            if received and date_limit:
                if received.date() < date_limit:
                    continue

            received_str = (
                received.strftime("%Y-%m-%d %H:%M")
                if received else ""
            )

            _ENTRY_STORE_MAP[entry_id] = store_id

            results.append({
                "received": received_str,
                "sender": str(
                    getattr(mail, "SenderName", "") or ""
                ),
                "subject": subject,
                "entry_id": entry_id,
                "_sort_date": received_str
            })

        except Exception:
            continue

    return results


# ============================================================
# FALLBACK CONVENCIONAL
# ============================================================

def _search_folder_fallback(
    folder: Any,
    store_id: str,
    query: str,
    date_from: str = ""
) -> List[Dict[str, Any]]:
    """
    Pesquisa convencional quando a indexação não está disponível.

    Mantém a busca textual no assunto e no corpo.
    """

    results = []

    date_limit = (
        datetime.strptime(date_from, "%Y-%m-%d").date()
        if date_from else None
    )

    try:
        items = folder.Items
        count = items.Count

    except Exception:
        return results

    for i in range(1, count + 1):

        try:
            mail = items.Item(i)

            if mail.Class != 43:
                continue

            subject = str(
                getattr(mail, "Subject", "") or ""
            )

            # Primeiro verifica o assunto.
            # Só lê o corpo se necessário.
            match = query in subject.lower()

            if not match:
                body = str(
                    getattr(mail, "Body", "") or ""
                )

                match = query in body.lower()

            if not match:
                continue

            received = (
                getattr(mail, "ReceivedTime", None)
                or getattr(mail, "SentOn", None)
            )

            if received and date_limit:
                if received.date() < date_limit:
                    continue

            entry_id = str(
                getattr(mail, "EntryID", "") or ""
            )

            if entry_id:
                _ENTRY_STORE_MAP[entry_id] = store_id

            received_str = (
                received.strftime("%Y-%m-%d %H:%M")
                if received else ""
            )

            results.append({
                "received": received_str,
                "sender": str(
                    getattr(mail, "SenderName", "") or ""
                ),
                "subject": subject,
                "entry_id": entry_id,
                "_sort_date": received_str
            })

        except Exception:
            continue

    return results


# ============================================================
# FUNÇÃO PRINCIPAL
# ============================================================

def search_inbox(
    query: str,
    max_results: int = 100,
    date_from: str = ""
) -> List[Dict[str, Any]]:
    """
    Pesquisa em todos os armazenamentos do Outlook.

    Mantém a assinatura e o formato de retorno usados pelo SDC.
    A estrutura de pastas é reutilizada por até 5 minutos.
    """
    global _LAST_SEARCH_METRICS

    started_at = time.perf_counter()
    query = (query or "").strip().lower()

    if not query:
        raise ValueError("Termo de busca vazio.")
    if max_results < 1:
        raise ValueError("max_results deve ser maior que zero.")
    if date_from:
        try:
            datetime.strptime(date_from, "%Y-%m-%d")
        except ValueError:
            raise ValueError("Data inválida. Utilize YYYY-MM-DD.")

    all_results = []
    query_filter = _build_dasl_query(query)
    indexed_folders = 0
    fallback_folders = 0

    with _ComInit():
        namespace = _get_namespace()

        cache_started = time.perf_counter()
        folders, cache_hit = _get_all_folders(namespace)
        cache_seconds = time.perf_counter() - cache_started

        search_started = time.perf_counter()
        for folder, store_id, indexing_enabled in folders:
            try:
                if indexing_enabled:
                    try:
                        folder_results = _search_indexed(
                            folder=folder,
                            store_id=store_id,
                            namespace=namespace,
                            query_filter=query_filter,
                            date_from=date_from
                        )
                        all_results.extend(folder_results)
                        indexed_folders += 1
                        continue
                    except Exception:
                        pass

                folder_results = _search_folder_fallback(
                    folder=folder,
                    store_id=store_id,
                    query=query,
                    date_from=date_from
                )
                all_results.extend(folder_results)
                fallback_folders += 1
            except Exception:
                continue
        search_seconds = time.perf_counter() - search_started

    unique_results = {}
    for item in all_results:
        key = (
            item["entry_id"],
            _ENTRY_STORE_MAP.get(item["entry_id"], "")
        )
        if key not in unique_results:
            unique_results[key] = item

    all_results = list(unique_results.values())
    all_results.sort(
        key=lambda item: item["_sort_date"],
        reverse=True
    )
    all_results = all_results[:max_results]

    for item in all_results:
        item.pop("_sort_date", None)

    total_seconds = time.perf_counter() - started_at
    _LAST_SEARCH_METRICS = {
        "cache_hit": cache_hit,
        "folders": len(folders),
        "indexed_folders": indexed_folders,
        "fallback_folders": fallback_folders,
        "results": len(all_results),
        "folder_cache_seconds": round(cache_seconds, 4),
        "search_seconds": round(search_seconds, 4),
        "total_seconds": round(total_seconds, 4),
    }
    return all_results


# ABRIR E-MAIL
# ============================================================

def open_email(entry_id: str) -> None:
    """
    Abre um e-mail pelo EntryID.

    Utiliza StoreID quando disponível para permitir
    a abertura de mensagens arquivadas em PSTs.
    """

    if not entry_id:
        raise ValueError("EntryID vazio.")

    try:
        import win32com.client

    except ImportError as exc:
        raise OutlookUnavailableError(
            "Biblioteca pywin32 não instalada.\n"
            "Instale com: pip install pywin32"
        ) from exc

    with _ComInit():

        try:
            outlook = win32com.client.Dispatch(
                "Outlook.Application"
            )

            namespace = outlook.GetNamespace("MAPI")

            store_id = _ENTRY_STORE_MAP.get(entry_id)

            if store_id:
                mail = namespace.GetItemFromID(
                    entry_id,
                    store_id
                )
            else:
                mail = namespace.GetItemFromID(entry_id)

            mail.Display()

            _bring_outlook_to_front(
                subject_hint=str(
                    getattr(mail, "Subject", "") or ""
                )
            )

        except Exception as exc:
            raise ValueError(
                f"Não foi possível abrir o e-mail: {exc}"
            ) from exc


# ============================================================
# FOCO NA JANELA DO OUTLOOK
# ============================================================

def _bring_outlook_to_front(
    subject_hint: str = ""
) -> None:
    """Tenta trazer a janela do e-mail para primeiro plano."""

    try:
        import time
        import win32gui

        time.sleep(0.4)

        target = None

        def _enum(hwnd, _):
            nonlocal target

            if target is not None:
                return

            if not win32gui.IsWindowVisible(hwnd):
                return

            try:
                title = win32gui.GetWindowText(hwnd)
                cls = win32gui.GetClassName(hwnd)

                if cls == "rctrl_renwnd32" or (
                    subject_hint
                    and subject_hint[:30] in title
                ):
                    target = hwnd

            except Exception:
                return

        win32gui.EnumWindows(_enum, None)

        if target:
            win32gui.SetForegroundWindow(target)

    except Exception:
        pass
