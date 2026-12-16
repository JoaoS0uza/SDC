# ============================================================
#  updater.py
#  Canal de atualização do SDC Client.
#
#  Fluxo:
#   1. Consulta GET /api/updates/latest (metadados assinados)
#   2. Se houver versão mais nova, mostra diálogo ao usuário
#   3. Baixa o instalador para arquivo .part
#   4. Verifica tamanho + SHA256 + assinatura Ed25519 com a
#      chave pública embutida no cliente
#   5. Renomeia e executa o instalador, encerrando o app
#
#  ATENÇÃO: o payload canônico precisa ser IDÊNTICO, byte a
#  byte, ao de server/update_store.py e publisher/signing.py.
# ============================================================
import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import httpx
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QPlainTextEdit, QMessageBox,
)

from . import __version__
from .ui_config import load_settings, get_accent

logger = logging.getLogger(__name__)

CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000  # 6 horas
STARTUP_DELAY_MS = 15 * 1000            # 15 s após abrir o app


# ------------------------------------------------------------
#  Funções puras (testáveis sem Qt)
# ------------------------------------------------------------

def canonical_payload(meta: Dict[str, Any]) -> bytes:
    """Serialização canônica dos metadados assinados (formato fixo)."""
    fields = [
        "sdc-update-v1",
        str(meta["version"]),
        str(meta.get("min_client_version", "0.0.0")),
        str(meta["published_at"]),
        str(meta["filename"]),
        str(meta["size"]),
        str(meta["sha256"]),
        "1" if meta.get("mandatory") else "0",
        str(meta.get("notes", "")),
    ]
    return "\n".join(fields).encode("utf-8")


def version_newer(candidate: str, current: str) -> bool:
    """Comparação semântica simples: 2.1 > 2.0.3, 10 > 9.9.9."""
    def _parts(v: str) -> tuple:
        return tuple(int(p) for p in str(v).split(".") if p.isdigit())

    a, b = _parts(candidate), _parts(current)
    size = max(len(a), len(b))
    a += (0,) * (size - len(a))
    b += (0,) * (size - len(b))
    return a > b


def version_supported(meta: Dict[str, Any], current: str) -> bool:
    """O cliente atual atende à versão mínima exigida pela atualização?"""
    minimum = str(meta.get("min_client_version", "0.0.0"))
    return not version_newer(minimum, current)


def _public_key_pem() -> str:
    """Carrega a chave pública embutida (funciona em código e em exe)."""
    candidates = [
        Path(__file__).resolve().parent / "update_public_key.pem",
    ]
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.insert(0, Path(base) / "client" / "update_public_key.pem")
        candidates.insert(1, Path(base) / "update_public_key.pem")
    for path in candidates:
        if path.exists():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError("Chave pública de atualização não embutida no cliente.")


def verify_update(meta: Dict[str, Any]) -> bool:
    """Confere a assinatura Ed25519 dos metadados com a chave embutida."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
        from cryptography.hazmat.primitives.serialization import (
            load_pem_public_key,
        )
        key = load_pem_public_key(_public_key_pem().encode("utf-8"))
        if not isinstance(key, Ed25519PublicKey):
            return False
        key.verify(bytes.fromhex(str(meta.get("signature", ""))),
                   canonical_payload(meta))
        return True
    except Exception:
        logger.exception("Falha ao verificar assinatura da atualização")
        return False


def verify_downloaded_file(path: Path, meta: Dict[str, Any]) -> bool:
    """Confere tamanho e SHA256 do instalador baixado."""
    try:
        if path.stat().st_size != int(meta.get("size", -1)):
            return False
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest() == str(meta.get("sha256", "")).lower()
    except OSError:
        return False


# ------------------------------------------------------------
#  Workers
# ------------------------------------------------------------

class CheckWorker(QThread):
    """Consulta /api/updates/latest em segundo plano."""

    found = pyqtSignal(dict)   # metadados verificados
    none_found = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, server_url: str, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.server_url = server_url

    def run(self):
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(f"{self.server_url}/api/updates/latest")
            if resp.status_code == 204:
                self.none_found.emit()
                return
            if resp.status_code != 200:
                self.failed.emit(f"HTTP {resp.status_code}")
                return
            meta = resp.json()
        except Exception as exc:
            self.failed.emit(str(exc))
            return

        if not verify_update(meta):
            self.failed.emit("Assinatura da atualização inválida.")
            return
        if not version_newer(str(meta.get("version", "0")), __version__):
            self.none_found.emit()
            return
        self.found.emit(meta)


class DownloadWorker(QThread):
    """Baixa o instalador para .part, verifica e renomeia."""

    progress = pyqtSignal(int)      # 0-100
    done = pyqtSignal(str)          # caminho final do instalador
    failed = pyqtSignal(str)

    def __init__(self, server_url: str, meta: Dict[str, Any],
                 dest_dir: Path, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.server_url = server_url
        self.meta = meta
        self.dest_dir = dest_dir

    def run(self):
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        filename = str(self.meta.get("filename") or "SDC-Client-Update.exe")
        final_path = self.dest_dir / filename
        part_path = final_path.with_suffix(final_path.suffix + ".part")
        expected = int(self.meta.get("size", 0))

        try:
            received = 0
            with httpx.Client(timeout=httpx.Timeout(30.0, read=600.0)) as client:
                with client.stream(
                    "GET", f"{self.server_url}/api/updates/download"
                ) as resp:
                    if resp.status_code != 200:
                        self.failed.emit(f"HTTP {resp.status_code}")
                        return
                    with open(part_path, "wb") as f:
                        for chunk in resp.iter_bytes(1024 * 256):
                            f.write(chunk)
                            received += len(chunk)
                            if expected:
                                self.progress.emit(
                                    min(99, int(received / expected * 100))
                                )
        except Exception as exc:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.failed.emit(str(exc))
            return

        if not verify_downloaded_file(part_path, self.meta):
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.failed.emit("Arquivo baixado não confere (hash/tamanho).")
            return

        os.replace(str(part_path), str(final_path))
        self.progress.emit(100)
        self.done.emit(str(final_path))


# ------------------------------------------------------------
#  Diálogo de atualização
# ------------------------------------------------------------

class UpdateDialog(QDialog):
    """Diálogo de nova versão — segue a cor de destaque do tema."""

    def __init__(self, meta: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.meta = meta
        self.accepted_update = False
        self.setWindowTitle("Atualização disponível — SDC")
        self.setMinimumWidth(480)

        accent = get_accent()
        layout = QVBoxLayout(self)

        title = QLabel(f"Versão {meta.get('version')} disponível")
        title.setStyleSheet(
            f"color: {accent}; font-size: 16px; font-weight: bold;"
        )
        layout.addWidget(title)

        layout.addWidget(QLabel(
            f"Você está na versão {__version__}. "
            "Uma nova versão do SDC está pronta para instalação."
        ))

        notes = str(meta.get("notes", "")).strip()
        if notes:
            box = QPlainTextEdit()
            box.setReadOnly(True)
            box.setPlainText(notes)
            box.setMaximumHeight(140)
            layout.addWidget(box)

        if meta.get("mandatory"):
            aviso = QLabel(
                "Esta é uma atualização obrigatória. "
                "O aplicativo será encerrado para instalação."
            )
            aviso.setStyleSheet("font-weight: bold;")
            aviso.setWordWrap(True)
            layout.addWidget(aviso)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_later = QPushButton("Depois")
        self.btn_now = QPushButton("Atualizar agora")
        self.btn_now.setStyleSheet(
            f"background: {accent}; color: white; font-weight: bold; padding: 8px 16px;"
        )
        if meta.get("mandatory"):
            self.btn_later.setVisible(False)
        self.btn_now.clicked.connect(self._accept)
        self.btn_later.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_later)
        btn_row.addWidget(self.btn_now)
        layout.addLayout(btn_row)

    def _accept(self):
        self.accepted_update = True
        self.accept()


# ------------------------------------------------------------
#  Orquestrador
# ------------------------------------------------------------

class UpdateManager(QObject):
    """Gerencia verificação periódica, download e instalação."""

    def __init__(self, api_client, parent_window):
        super().__init__(parent_window)
        self.api = api_client
        self.window = parent_window
        self._check_worker: Optional[CheckWorker] = None
        self._download_worker: Optional[DownloadWorker] = None
        self._dialog: Optional[UpdateDialog] = None

        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_INTERVAL_MS)
        self._timer.timeout.connect(self.check)

    def start(self):
        """Agenda a primeira verificação e as periódicas."""
        settings = load_settings()
        if not settings.get("updates_auto_check", True):
            return
        QTimer.singleShot(STARTUP_DELAY_MS, self.check)
        self._timer.start()

    # -- verificação ------------------------------------------
    def check(self):
        if self._check_worker is not None and self._check_worker.isRunning():
            return
        self._check_worker = CheckWorker(self.api.server_url, self)
        self._check_worker.found.connect(self._on_update_found)
        self._check_worker.none_found.connect(self._on_check_done)
        self._check_worker.failed.connect(self._on_check_failed)
        self._check_worker.start()

    def _on_check_done(self):
        pass

    def _on_check_failed(self, msg: str):
        logger.warning("Verificação de atualização falhou: %s", msg)

    # -- diálogo -----------------------------------------------
    def _on_update_found(self, meta: Dict[str, Any]):
        if not version_supported(meta, __version__):
            logger.info(
                "Atualização %s exige cliente >= %s; ignorando.",
                meta.get("version"), meta.get("min_client_version"),
            )
            return
        self._dialog = UpdateDialog(meta, self.window)
        self._dialog.exec()
        if self._dialog.accepted_update:
            self._start_download(meta)
        else:
            self._report(meta, "declined")

    # -- download + instalação ---------------------------------
    def _start_download(self, meta: Dict[str, Any]):
        dest = Path.home() / ".snf_compras" / "updates"
        self._download_worker = DownloadWorker(
            self.api.server_url, meta, dest, self
        )
        if self._dialog:
            self._dialog.progress.setVisible(True)
            self._dialog.btn_now.setEnabled(False)
            self._download_worker.progress.connect(self._dialog.progress.setValue)
        self._download_worker.done.connect(
            lambda path: self._on_download_done(meta, path)
        )
        self._download_worker.failed.connect(
            lambda msg: self._on_download_failed(meta, msg)
        )
        self._download_worker.start()

    def _on_download_done(self, meta: Dict[str, Any], path: str):
        self._report(meta, "downloaded")
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([path])
            self._report(meta, "launched")
        except OSError as exc:
            self._report(meta, "failed", str(exc))
            QMessageBox.critical(
                self.window, "Atualização",
                f"Não foi possível executar o instalador:\n{exc}\n\n"
                f"O arquivo está em:\n{path}"
            )
            return
        # Encerra o app para o instalador substituir os arquivos
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().quit()

    def _on_download_failed(self, meta: Dict[str, Any], msg: str):
        self._report(meta, "failed", msg)
        QMessageBox.warning(
            self.window, "Atualização",
            f"Falha ao baixar a atualização:\n{msg}\n\n"
            "Tente novamente mais tarde."
        )

    # -- telemetria --------------------------------------------
    def _report(self, meta: Dict[str, Any], result: str, detail: str = ""):
        try:
            self.api.report_update_result(
                version=str(meta.get("version", "")),
                result=result,
                detail=detail,
                client_version=__version__,
            )
        except Exception:
            logger.exception("Falha ao reportar resultado de atualização")
