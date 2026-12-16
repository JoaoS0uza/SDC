# ============================================================
#  indexer.py
#  Watchdog + Indexação incremental das pastas Z:
# ============================================================
import hashlib
import os
import re
from contextlib import redirect_stderr
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
from threading import Thread, Event, Lock
import time as time_module
from watchdog.observers import Observer
from watchdog.events import (
    FileSystemEventHandler, FileCreatedEvent, FileModifiedEvent,
    FileDeletedEvent, DirCreatedEvent, DirDeletedEvent, DirModifiedEvent
)
from pypdf import PdfReader
from .database import (
    upsert_order, delete_order_by_folder, get_order_count,
    get_indexed_folders, update_folder_signature,
)
from .config import BASE_ORDERS_DIR, DB_PATH
from .folder_parsers import parse_folder_name
import logging

logger = logging.getLogger(__name__)

# ============================================================
#  UTILITÁRIOS
# ============================================================
PDF_EXT = (".pdf", ".PDF")


def make_extended_path(path: str) -> str:
    """Converte para caminho longo do Windows."""
    abs_path = os.path.abspath(path)
    if abs_path.startswith("\\\\?\\"):
        return abs_path
    if abs_path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + abs_path[2:]
    return "\\\\?\\" + abs_path


YEAR_FOLDER_RE = re.compile(r"^PURCHASE ORDER (\d{4})$")


def discover_year_folders() -> List[str]:
    """Descobre dinamicamente as pastas de ano em ``BASE_ORDERS_DIR``.

    Qualquer pasta seguindo o padrão "PURCHASE ORDER NNNN" é retornada,
    ordenada — anos futuros (2027, 2028, ...) entram automaticamente,
    sem mudança de configuração. Lista vazia se o diretório estiver
    inacessível (rede fora), o que a varredura incremental trata como
    "abortar, não deletar nada".
    """
    found = []
    try:
        with os.scandir(BASE_ORDERS_DIR) as it:
            for entry in it:
                if entry.is_dir() and YEAR_FOLDER_RE.match(entry.name):
                    found.append(entry.path)
    except OSError:
        return []
    found.sort()
    return found


def compute_folder_signature(folder_path: str) -> Optional[str]:
    """Assinatura da pasta: hash de nome/tamanho/mtime dos PDFs.

    Usada pela varredura incremental para detectar mudanças sem extrair
    texto (custo de scandir + stat apenas). Retorna ``"empty"`` para
    pasta sem PDFs e ``None`` se a pasta estiver inacessível.
    """
    entries: List[str] = []
    try:
        with os.scandir(folder_path) as it:
            for entry in it:
                if entry.is_file() and entry.name.lower().endswith(PDF_EXT):
                    st = entry.stat()
                    entries.append(
                        f"{entry.name}:{st.st_size}:{st.st_mtime_ns}"
                    )
    except OSError:
        return None
    if not entries:
        return "empty"
    entries.sort()
    return hashlib.sha1("|".join(entries).encode("utf-8")).hexdigest()


def extract_pdf_text_safe(pdf_path: str) -> str:
    """Extrai texto do PDF suprimindo avisos via redirect_stderr.

    Usa contextlib.redirect_stderr em vez de mutar sys.stderr
    globalmente, garantindo restauração segura mesmo em caso de
    exceção ou crash inesperado.

    Args:
        pdf_path: Caminho absoluto para o arquivo PDF.

    Returns:
        Texto extraído do PDF, ou string vazia em caso de erro.
    """
    text_content = ""
    try:
        with open(os.devnull, "w", encoding="utf-8") as devnull:
            with redirect_stderr(devnull):
                reader = PdfReader(pdf_path, strict=False)
                for page in reader.pages:
                    t = page.extract_text()
                    if t:
                        text_content += t + " "
    except Exception:
        pass
    return re.sub(r"\s+", " ", text_content).strip()


# ============================================================
#  INDEXADOR
# ============================================================

def resolve_year_folders(years: Optional[List[str]] = None) -> List[str]:
    """Resolve as pastas a reindexar conforme o escopo de anos.

    Args:
        years: Anos desejados (ex.: ``["2019", "2021"]``). ``None`` ou
            lista vazia significa todos os anos descobertos dinamicamente.

    Returns:
        Lista de caminhos correspondentes, na ordem da descoberta dinâmica.
        Anos não configurados são ignorados com warning.
    """
    if not years:
        return discover_year_folders()
    by_year = {p.rsplit(" ", 1)[-1]: p for p in discover_year_folders()}
    selected = []
    for year in years:
        path = by_year.get(year)
        if path is not None:
            selected.append(path)
        else:
            logger.warning(f"[REINDEX] Ano não configurado, ignorado: {year}")
    return selected


class OrderIndexer:
    """Indexador de pastas de ordens de compra."""

    def __init__(self):
        self.indexed_count = 0
        self.is_running = False
        self._stop_event = Event()
        self._observer = None
        # Lock global de indexação: reindex manual e varredura automática
        # se filam e nunca rodam simultaneamente (decisão de design C).
        self._reindex_lock = Lock()

    def index_directory(self, root_dir: str, stop_event=None) -> int:
        """Varre diretório e atualiza banco.

        Args:
            root_dir: Caminho da pasta do ano a ser indexada.
            stop_event: Evento opcional para interromper a varredura
                (usado pelo watchdog). Se None, ignora.
        """
        root_ext = make_extended_path(root_dir)
        if not os.path.exists(root_ext):
            logger.warning(f"[INDEX] Diretório não encontrado: {root_dir}")
            return 0

        count = 0
        logger.info(f"[INDEX] Iniciando: {root_dir}")

        for entry in os.scandir(root_ext):
            if stop_event is not None and stop_event.is_set():
                logger.info(f"[INDEX] Parado por stop_event")
                break
            if entry.is_dir():
                folder_name = entry.name
                full_path = entry.path
                parsed = parse_folder_name(folder_name)
                pc_num, year, supplier = parsed.pc_number, parsed.year, parsed.supplier

                # Log para debug — mostra o que está sendo processado
                if count < 5 or count % 100 == 0:
                    logger.info(f"[INDEX] Pasta #{count}: '{folder_name}' -> PC:{pc_num} Ano:{year}")

                pdf_text = ""
                try:
                    for file_entry in os.scandir(entry.path):
                        if file_entry.is_file() and file_entry.name.lower().endswith(PDF_EXT):
                            pdf_text += extract_pdf_text_safe(file_entry.path) + " "
                except Exception as e:
                    logger.debug(f"Erro PDFs {folder_name}: {e}")

                try:
                    upsert_order(pc_num, year, supplier, folder_name, full_path, pdf_text)
                    count += 1
                except Exception as e:
                    logger.error(f"Erro indexar {folder_name}: {e}")

        logger.info(f"[INDEX] Concluído: {count} pastas em {root_dir}")
        return count

    def full_reindex(self, years: Optional[List[str]] = None) -> Dict[str, Any]:
        """Reindexa pastas, opcionalmente restrito a anos específicos.

        NOTA: nao usa self._stop_event (que pode estar setado de execucao
        anterior do watchdog). A reindexacao manual e independente.

        Args:
            years: Escopo de anos (ex.: ``["2019", "2021"]``). ``None``
                reindexa todos os anos.

        Returns:
            Dict com ``success``, ``indexed_count``, ``scope`` e ``years``
            (anos efetivamente processados).
        """
        with self._reindex_lock:
            folders = resolve_year_folders(years)
            if not folders:
                logger.warning(f"[REINDEX] Nenhuma pasta válida para o escopo: {years}")
                return {"success": False, "indexed_count": 0,
                        "scope": years or [], "years": []}
            scope = [f.rsplit(" ", 1)[-1] for f in folders]
            logger.info(f"[REINDEX] Iniciando full_reindex. Escopo: {scope}")
            total = 0
            for folder in folders:
                logger.info(f"[REINDEX] Indexando: {folder}")
                count = self.index_directory(folder, stop_event=None)
                logger.info(f"[REINDEX] Resultado: {count} pastas")
                total += count
            logger.info(f"[REINDEX] Total: {total} pastas (escopo: {scope})")
            return {"success": True, "indexed_count": total,
                    "scope": scope, "years": scope}

    def index_folder(self, folder_path: str) -> bool:
        """Indexa uma única pasta (extração de PDFs + upsert no banco).

        Usado pela varredura incremental e pelo handler do watchdog.
        """
        folder_name = os.path.basename(folder_path)
        parsed = parse_folder_name(folder_name)
        pdf_text = ""
        try:
            for entry in os.scandir(folder_path):
                if entry.is_file() and entry.name.lower().endswith(PDF_EXT):
                    pdf_text += extract_pdf_text_safe(entry.path) + " "
        except Exception:
            pass
        upsert_order(
            parsed.pc_number, parsed.year, parsed.supplier,
            folder_name, folder_path, pdf_text
        )
        return True

    def refresh_watchers(self) -> None:
        """Re-age os observers do watchdog com a lista atual de anos.

        Chamado ao final de cada varredura incremental: pastas de ano
        novas (ex.: PURCHASE ORDER 2027) passam a ser vigiadas em
        tempo real. O ``start()`` já para e recria o observer.
        """
        self.start()
        logger.info("[AUTO] Watchdog re-agendado com a lista atual de anos")

    def scan_incremental(self) -> Dict[str, Any]:
        """Varredura incremental: indexa só pastas novas ou modificadas.

        Agendada para 00:00 e 12:00 (ver ``server.auto_reindex``). Segura
        para rede instável: anos inacessíveis são pulados e órfãos NUNCA
        são removidos automaticamente — apenas logados.

        Primeira execução após a migração v4: popula as assinaturas das
        pastas já indexadas SEM reextrair PDF (decisão de design A).
        """
        folders = discover_year_folders()
        if not folders:
            logger.warning(
                "[AUTO] Nenhuma pasta de ano acessível — varredura "
                "abortada (rede indisponível?)"
            )
            return {"success": False, "reason": "no_year_folders",
                    "new": 0, "modified": 0, "orphans": 0}
        stats: Dict[str, Any] = {"success": True, "new": 0,
                                 "modified": 0, "orphans": 0}
        with self._reindex_lock:
            for year_folder in folders:
                year = year_folder.rsplit(" ", 1)[-1]
                disk: Dict[str, str] = {}
                try:
                    with os.scandir(year_folder) as it:
                        for entry in it:
                            if entry.is_dir():
                                sig = compute_folder_signature(entry.path)
                                if sig is not None:
                                    disk[entry.name] = sig
                except OSError as e:
                    logger.warning(
                        f"[AUTO] Ano {year} inacessível, pulando: {e}"
                    )
                    continue
                indexed = get_indexed_folders(year)
                for name, sig in disk.items():
                    try:
                        path = os.path.join(year_folder, name)
                        if name not in indexed:
                            self.index_folder(path)
                            update_folder_signature(name, sig)
                            stats["new"] += 1
                        elif indexed[name] is None:
                            # Registro pré-migração v4: popula a
                            # assinatura sem reextrair PDF (decisão A).
                            update_folder_signature(name, sig)
                        elif indexed[name] != sig:
                            self.index_folder(path)
                            update_folder_signature(name, sig)
                            stats["modified"] += 1
                    except Exception as e:
                        logger.error(f"[AUTO] Erro ao processar {name}: {e}")
                for name in indexed:
                    if name not in disk:
                        logger.info(
                            f"[AUTO] Órfão detectado (não removido): "
                            f"{year}/{name}"
                        )
                        stats["orphans"] += 1
            self.refresh_watchers()
        logger.info(
            f"[AUTO] Varredura: {stats['new']} novas, "
            f"{stats['modified']} modificadas, {stats['orphans']} órfãos"
        )
        return stats

    def start(self):
        """Inicia watchdog."""
        if self._observer is not None:
            return
        # Reseta evento de parada (pode estar setado de execução anterior)
        self._stop_event.clear()
        self._observer = Observer()
        handler = OrderEventHandler(self)
        for folder in discover_year_folders():
            if os.path.exists(folder):
                self._observer.schedule(handler, folder, recursive=False)
                logger.info(f"Watchdog: {folder}")
        self._observer.start()
        self.is_running = True
        logger.info("Watchdog iniciado")

    def stop(self):
        """Para watchdog."""
        self._stop_event.set()
        if self._observer:
            self._observer.stop()
            self._observer.join()
            self._observer = None
        self.is_running = False
        logger.info("Watchdog parado")


class OrderEventHandler(FileSystemEventHandler):
    """Handler de eventos do watchdog."""

    def __init__(self, indexer: OrderIndexer):
        self.indexer = indexer

    def _index_folder(self, folder_path: str) -> None:
        """Indexa uma única pasta: delega ao ``OrderIndexer.index_folder``."""
        folder_name = os.path.basename(folder_path)
        try:
            self.indexer.index_folder(folder_path)
        except Exception as e:
            logger.error(f"Erro indexar {folder_name}: {e}")

    def on_created(self, event):
        if event.is_directory:
            folder_name = os.path.basename(event.src_path)
            self._index_folder(event.src_path)
            logger.info(f"Nova pasta: {folder_name}")

    def on_deleted(self, event):
        if event.is_directory:
            folder_name = os.path.basename(event.src_path)
            try:
                delete_order_by_folder(folder_name)
                logger.info(f"Removida: {folder_name}")
            except Exception as e:
                logger.error(f"Erro remover {folder_name}: {e}")

    def on_moved(self, event):
        """Renomeação/movimentação de pasta: remove a origem e indexa o destino.

        Sem este handler, reorganizações de pastas (renomeações em massa,
        como a de 2019/2021) passavam despercebidas: o nome novo nunca era
        indexado e o antigo ficava órfão no banco.
        """
        if not event.is_directory:
            return
        old_name = os.path.basename(event.src_path)
        new_name = os.path.basename(event.dest_path)
        try:
            delete_order_by_folder(old_name)
        except Exception as e:
            logger.error(f"Erro remover antiga {old_name}: {e}")
        self._index_folder(event.dest_path)
        logger.info(f"Renomeada: {old_name} -> {new_name}")

    def on_modified(self, event):
        if not event.is_directory and event.src_path.lower().endswith(PDF_EXT):
            folder_path = os.path.dirname(event.src_path)
            folder_name = os.path.basename(folder_path)
            self._index_folder(folder_path)
            logger.info(f"Reindexada: {folder_name}")


# Instância global
index_manager = OrderIndexer()


def full_reindex(years: Optional[List[str]] = None) -> Dict[str, Any]:
    """Função helper para reindexação, opcionalmente por ano."""
    return index_manager.full_reindex(years=years)