# ============================================================
#  publisher_app.py
#  SDC Publisher — interface para publicar atualizações do
#  SDC Client no servidor.
#
#  Este app roda APENAS na máquina do responsável (você).
#  Ele assina os metadados com a chave privada local e envia
#  o instalador + assinatura para o servidor. Os clientes
#  verificam a assinatura com a chave pública embutida.
# ============================================================
import sys
from datetime import datetime, timezone
from pathlib import Path

# Determina o diretorio base conforme o modo de execucao
if getattr(sys, 'frozen', False):
    # PyInstaller --onefile: arquivos extraidos para pasta temporaria
    BASE_DIR = Path(sys._MEIPASS)
else:
    # Modo desenvolvimento: diretorio do script
    BASE_DIR = Path(__file__).parent.resolve()

# Garante que o diretorio base esteja no path para importar signing
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import httpx
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLabel, QLineEdit, QPushButton, QFileDialog,
    QPlainTextEdit, QCheckBox, QGroupBox, QMessageBox, QProgressBar,
    QTableWidget, QTableWidgetItem, QHeaderView, QTabWidget, QDialog,
    QDialogButtonBox,
)

try:
    from signing import (
        canonical_payload, load_private_key, load_public_key_pem,
        generate_keypair, sha256_of_file, sign_update,
        PRIVATE_KEY_FILE,
    )
except ImportError as exc:
    # Fallback: tenta importar novamente apos garantir o path
    import importlib.util
    signing_path = BASE_DIR / 'signing.py'
    if signing_path.exists():
        spec = importlib.util.spec_from_file_location("signing", str(signing_path))
        signing_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(signing_mod)
        canonical_payload = signing_mod.canonical_payload
        load_private_key = signing_mod.load_private_key
        load_public_key_pem = signing_mod.load_public_key_pem
        generate_keypair = signing_mod.generate_keypair
        sha256_of_file = signing_mod.sha256_of_file
        sign_update = signing_mod.sign_update
        PRIVATE_KEY_FILE = signing_mod.PRIVATE_KEY_FILE
    else:
        raise ImportError(f"Nao foi possivel encontrar signing.py em {BASE_DIR}") from exc

APP_TITLE = "SDC Publisher"
ACCENT = "#002D71"


class PublishWorker(QThread):
    """Envia o instalador em segundo plano, com progresso."""

    progress = pyqtSignal(int)          # 0-100
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, url, form_fields, file_path, parent=None):
        super().__init__(parent)
        self.url = url
        self.form_fields = form_fields
        self.file_path = file_path

    def run(self):
        try:
            total = self.file_path.stat().st_size
            sent = 0

            def gen():
                nonlocal sent
                with open(self.file_path, "rb") as f:
                    while True:
                        chunk = f.read(1024 * 1024)
                        if not chunk:
                            break
                        sent += len(chunk)
                        self.progress.emit(min(99, int(sent / max(total, 1) * 100)))
                        yield chunk

            files = {"file": (self.file_path.name, gen(), "application/octet-stream")}
            with httpx.Client(timeout=httpx.Timeout(60.0, read=300.0)) as client:
                resp = client.post(
                    self.url, data=self.form_fields, files=files,
                    headers={"X-Windows-User": "publisher"},
                )
            if resp.status_code == 200:
                self.progress.emit(100)
                self.finished_ok.emit(resp.json())
            else:
                try:
                    detail = resp.json().get("message") or resp.json().get("detail") or resp.text
                except Exception:
                    detail = resp.text
                self.failed.emit(f"HTTP {resp.status_code}: {detail}")
        except Exception as exc:
            self.failed.emit(str(exc))


class PublisherWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(760, 640)
        self._worker = None
        self._build_ui()
        self._check_key()

    # ---------------------------------------------------------
    #  UI
    # ---------------------------------------------------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 12, 12, 12)

        header = QLabel(APP_TITLE)
        header.setStyleSheet(
            f"background: {ACCENT}; color: white; font-size: 18px; "
            "font-weight: bold; padding: 12px; border-radius: 6px;"
        )
        layout.addWidget(header)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        # --- Aba Publicar ---
        pub = QWidget()
        pub_layout = QVBoxLayout(pub)

        conn = QGroupBox("Servidor")
        conn_form = QFormLayout(conn)
        self.ed_server = QLineEdit("http://127.0.0.1:8000")
        self.ed_password = QLineEdit()
        self.ed_password.setEchoMode(QLineEdit.EchoMode.Password)
        conn_form.addRow("URL do servidor:", self.ed_server)
        conn_form.addRow("Senha de administrador:", self.ed_password)
        pub_layout.addWidget(conn)

        upd = QGroupBox("Atualização")
        upd_form = QFormLayout(upd)

        file_row = QHBoxLayout()
        self.ed_file = QLineEdit()
        self.ed_file.setPlaceholderText("Selecione o instalador gerado (.exe)...")
        btn_pick = QPushButton("Procurar...")
        btn_pick.clicked.connect(self._pick_file)
        file_row.addWidget(self.ed_file, 1)
        file_row.addWidget(btn_pick)
        upd_form.addRow("Instalador:", file_row)

        self.ed_version = QLineEdit()
        self.ed_version.setPlaceholderText("Ex.: 2.1.0")
        self.ed_min = QLineEdit("2.0.0")
        self.ed_min.setToolTip(
            "Versão mínima do cliente que pode instalar esta atualização"
        )
        upd_form.addRow("Versão nova:", self.ed_version)
        upd_form.addRow("Versão mínima do cliente:", self.ed_min)

        self.chk_mandatory = QCheckBox("Atualização obrigatória (cliente não pode adiar)")
        upd_form.addRow(self.chk_mandatory)

        self.ed_notes = QPlainTextEdit()
        self.ed_notes.setPlaceholderText("Notas de release — o que mudou nesta versão...")
        self.ed_notes.setMaximumHeight(120)
        upd_form.addRow("Notas de release:", self.ed_notes)
        pub_layout.addWidget(upd)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        pub_layout.addWidget(self.progress)

        self.btn_publish = QPushButton("Assinar e Publicar")
        self.btn_publish.setStyleSheet(
            f"background: {ACCENT}; color: white; font-weight: bold; padding: 10px;"
        )
        self.btn_publish.clicked.connect(self._publish)
        pub_layout.addWidget(self.btn_publish)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        pub_layout.addWidget(self.lbl_status)
        pub_layout.addStretch(1)
        self.tabs.addTab(pub, "Publicar")

        # --- Aba Situação ---
        status_tab = QWidget()
        st_layout = QVBoxLayout(status_tab)

        self.lbl_published = QLabel("Atualização publicada: —")
        st_layout.addWidget(self.lbl_published)

        self.tbl_reports = QTableWidget(0, 4)
        self.tbl_reports.setHorizontalHeaderLabels(
            ["Versão tentada", "Resultado", "Versão do cliente", "Recebido em"]
        )
        self.tbl_reports.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        st_layout.addWidget(self.tbl_reports)

        btn_row = QHBoxLayout()
        btn_refresh = QPushButton("Atualizar situação")
        btn_refresh.clicked.connect(self._refresh_status)
        btn_retract = QPushButton("Retirar atualização do ar")
        btn_retract.clicked.connect(self._retract)
        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_retract)
        btn_row.addStretch(1)
        st_layout.addLayout(btn_row)
        self.tabs.addTab(status_tab, "Situação")

    def _check_key(self):
        if not PRIVATE_KEY_FILE.exists():
            QMessageBox.warning(
                self, APP_TITLE,
                "Nenhuma chave privada encontrada. Ela é necessária para "
                "assinar atualizações.\n\nA chave foi gerada junto com o "
                "projeto; se você a perdeu, gere outra (e lembre-se: os "
                "clientes embutem a chave PÚBLICA — trocar a chave exige "
                "reinstalar o app nos clientes)."
            )

    # ---------------------------------------------------------
    #  Ações
    # ---------------------------------------------------------
    def _pick_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Selecionar instalador", "", "Instaladores (*.exe)"
        )
        if path:
            self.ed_file.setText(path)

    def _server_base(self) -> str:
        return self.ed_server.text().strip().rstrip("/")

    def _publish(self):
        file_path = Path(self.ed_file.text().strip())
        version = self.ed_version.text().strip()
        password = self.ed_password.text()

        if not file_path.is_file():
            self._set_status("Selecione um arquivo de instalador válido.", erro=True)
            return
        if not version:
            self._set_status("Informe a versão da atualização.", erro=True)
            return
        if not password:
            self._set_status("Informe a senha de administrador.", erro=True)
            return

        try:
            load_private_key()
        except Exception as exc:
            self._set_status(f"Chave privada indisponível: {exc}", erro=True)
            return

        notes = self.ed_notes.toPlainText().strip()
        filename = f"SDC-Client-Update-{version}.exe"
        meta = {
            "version": version,
            "min_client_version": self.ed_min.text().strip() or "0.0.0",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "filename": filename,
            "size": file_path.stat().st_size,
            "sha256": sha256_of_file(file_path),
            "mandatory": self.chk_mandatory.isChecked(),
            "notes": notes,
        }
        signature = sign_update(meta)

        fields = {
            "version": meta["version"],
            "sha256": meta["sha256"],
            "signature": signature,
            "publisher_pubkey": load_public_key_pem(),
            "notes": notes,
            "mandatory": str(meta["mandatory"]).lower(),
            "min_client_version": meta["min_client_version"],
            "published_at": meta["published_at"],
            "password": password,
        }

        self.btn_publish.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self._set_status("Enviando instalador assinado...")

        self._worker = PublishWorker(
            f"{self._server_base()}/api/admin/updates/publish",
            fields, file_path, self,
        )
        self._worker.progress.connect(self.progress.setValue)
        self._worker.finished_ok.connect(self._on_publish_ok)
        self._worker.failed.connect(self._on_publish_fail)
        self._worker.start()

    def _on_publish_ok(self, data: dict):
        self.btn_publish.setEnabled(True)
        self.progress.setVisible(False)
        self._set_status(
            f"Atualização {data.get('version')} publicada com sucesso. "
            f"SHA256: {data.get('sha256')}"
        )
        self._refresh_status()

    def _on_publish_fail(self, msg: str):
        self.btn_publish.setEnabled(True)
        self.progress.setVisible(False)
        self._set_status(f"Falha ao publicar: {msg}", erro=True)

    def _refresh_status(self):
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(
                    f"{self._server_base()}/api/admin/updates/adoption",
                    headers={"X-Windows-User": "publisher"},
                )
            if resp.status_code != 200:
                self._set_status(f"Situação indisponível: HTTP {resp.status_code}", erro=True)
                return
            data = resp.json()
        except Exception as exc:
            self._set_status(f"Servidor inacessível: {exc}", erro=True)
            return

        latest = data.get("latest")
        if latest:
            obrig = " (obrigatória)" if latest.get("mandatory") else ""
            self.lbl_published.setText(
                f"Atualização publicada: {latest.get('version')}{obrig} — "
                f"{latest.get('published_at')}"
            )
        else:
            self.lbl_published.setText("Atualização publicada: nenhuma")

        reports = data.get("reports", [])
        self.tbl_reports.setRowCount(len(reports))
        for row, rep in enumerate(reversed(reports[-200:])):
            self.tbl_reports.setItem(row, 0, QTableWidgetItem(str(rep.get("version", ""))))
            self.tbl_reports.setItem(row, 1, QTableWidgetItem(str(rep.get("result", ""))))
            self.tbl_reports.setItem(row, 2, QTableWidgetItem(str(rep.get("client_version", ""))))
            self.tbl_reports.setItem(row, 3, QTableWidgetItem(str(rep.get("received_at", ""))))

    def _retract(self):
        password = self.ed_password.text()
        if not password:
            self._set_status("Informe a senha de administrador para retrair.", erro=True)
            return
        dlg = QMessageBox.question(
            self, APP_TITLE,
            "Retirar a atualização mais recente do ar?\n"
            "Os clientes deixarão de vê-la."
        )
        if dlg != QMessageBox.StandardButton.Yes:
            return
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    f"{self._server_base()}/api/admin/updates/retract",
                    json={"pc_number": "", "password": password},
                    headers={"X-Windows-User": "publisher"},
                )
            if resp.status_code == 200:
                self._set_status("Atualização retirada do ar.")
                self._refresh_status()
            else:
                try:
                    detail = resp.json().get("message") or resp.json().get("detail") or resp.text
                except Exception:
                    detail = resp.text
                self._set_status(f"Falha ao retrair: {detail}", erro=True)
        except Exception as exc:
            self._set_status(f"Servidor inacessível: {exc}", erro=True)

    def _set_status(self, msg: str, erro: bool = False):
        color = "#B00020" if erro else "#1E7B34"
        self.lbl_status.setStyleSheet(f"color: {color}; font-weight: bold;")
        self.lbl_status.setText(msg)


def main():
    app = QApplication(sys.argv)
    win = PublisherWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
