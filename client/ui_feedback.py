# ============================================================
#  client/ui_feedback.py
#  Dialogs de Feedback e Contatar Suporte (menu Ajuda).
#
#  O envio vai ao servidor, que manda e-mail ANÔNIMO para o
#  responsável — a identidade do usuário só aparece se ele
#  autorizar contato.
# ============================================================

from typing import Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QMessageBox, QRadioButton, QButtonGroup,
    QStackedWidget, QWidget,
)

from .api_client import api


class _FeedbackSendWorker(QThread):
    """Envia o feedback sem bloquear a UI."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, category: str, message: str, allow_contact: bool):
        super().__init__()
        self.category = category
        self.message = message
        self.allow_contact = allow_contact

    def run(self):
        try:
            self.finished.emit(
                api.send_feedback(self.category, self.message, self.allow_contact)
            )
        except Exception as e:
            self.error.emit(str(e))


_CATEGORIES = [
    ("elogio", "Fazer um elogio", "Conte o que você gostou no SDC."),
    ("problema", "Comunicar um problema", "Descreva o que não funcionou ou o que te atrapalhou."),
    ("sugestão", "Fazer uma sugestão", "Conte sua ideia para melhorar o SDC."),
]


class FeedbackDialog(QDialog):
    """Popup de feedback: escolha do tipo + texto + opção de contato.

    Com initial_category definido ("suporte"), pula a escolha e vai
    direto ao formulário — usado pelo menu "Contatar Suporte".
    """

    def __init__(self, parent=None, initial_category: Optional[str] = None):
        super().__init__(parent)
        self._category: Optional[str] = None
        self._sending = False
        self.setWindowTitle("Feedback")
        self.setMinimumSize(420, 380)

        self._stack = QStackedWidget(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self._stack)

        self._build_choice_page()
        self._build_form_page()

        if initial_category:
            self.setWindowTitle("Contatar Suporte")
            self._select_category(initial_category)
        else:
            self._stack.setCurrentIndex(0)

    # ----------------------------------------------------------
    #  Página 1: escolha do tipo de feedback
    # ----------------------------------------------------------

    def _build_choice_page(self):
        page = QWidget()
        vbox = QVBoxLayout(page)
        vbox.setSpacing(10)
        vbox.setContentsMargins(10, 15, 10, 15)

        vbox.addWidget(QLabel("<b>Como podemos ouvir você?</b>"))

        for key, label, hint in _CATEGORIES:
            btn = QPushButton(label)
            btn.setMinimumHeight(44)
            btn.setToolTip(hint)
            btn.setStyleSheet("""
                QPushButton {
                    text-align: left; padding: 8px 14px;
                    border: 1px solid #C4C4C4; border-radius: 6px;
                    font-size: 13px;
                }
            """)
            # Hover segue a cor de destaque (regra accentHover do QSS global)
            btn.setProperty("accentHover", True)
            btn.clicked.connect(lambda checked=False, k=key: self._select_category(k))
            vbox.addWidget(btn)

        vbox.addStretch()
        self._stack.addWidget(page)

    # ----------------------------------------------------------
    #  Página 2: formulário
    # ----------------------------------------------------------

    def _build_form_page(self):
        page = QWidget()
        vbox = QVBoxLayout(page)
        vbox.setSpacing(8)
        vbox.setContentsMargins(10, 10, 10, 10)

        self.lbl_form_title = QLabel()
        vbox.addWidget(self.lbl_form_title)

        vbox.addWidget(QLabel("Escreva sua mensagem: *"))
        self.txt_message = QPlainTextEdit()
        self.txt_message.setPlaceholderText(
            "Não inclua informações pessoais ou confidenciais."
        )
        vbox.addWidget(self.txt_message, 1)

        vbox.addWidget(QLabel("Podemos contatar você sobre esse envio?"))
        # Indicador estilo classico (círculo / bola preenchida com anel
        # interno) vem do QSS global — visível nos dois temas.
        self.radio_no = QRadioButton("Não, manter anônimo")
        self.radio_no.setChecked(True)
        self.radio_yes = QRadioButton("Sim, podem me contatar")
        self._contact_group = QButtonGroup(page)
        self._contact_group.addButton(self.radio_no)
        self._contact_group.addButton(self.radio_yes)
        vbox.addWidget(self.radio_no)
        vbox.addWidget(self.radio_yes)

        btn_row = QHBoxLayout()
        self.btn_back = QPushButton("Voltar")
        self.btn_back.clicked.connect(lambda: self._stack.setCurrentIndex(0))
        btn_row.addWidget(self.btn_back)
        btn_row.addStretch()
        self.btn_send = QPushButton("Enviar")
        self.btn_send.setDefault(True)
        # Cor segue o destaque configurado (regra accentBtn do QSS global)
        self.btn_send.setProperty("accentBtn", True)
        self.btn_send.setStyleSheet("""
            QPushButton {
                border-radius: 4px; padding: 8px 18px;
                font-weight: bold;
            }
        """)
        self.btn_send.clicked.connect(self._send)
        btn_row.addWidget(self.btn_send)
        vbox.addLayout(btn_row)

        self._stack.addWidget(page)

    # ----------------------------------------------------------
    #  Logica
    # ----------------------------------------------------------

    def _select_category(self, category: str):
        """Avanca para o formulário com a categoria escolhida."""
        self._category = category
        label = dict((k, lbl) for k, lbl, _ in _CATEGORIES).get(
            category, "Contatar suporte"
        )
        self.lbl_form_title.setText(f"<b>{label}</b>")
        # Suporte não tem página de escolha — esconde o botão Voltar
        self.btn_back.setVisible(self.windowTitle() == "Feedback")
        self._stack.setCurrentIndex(1)

    def _send(self):
        """Valida e envia o feedback ao servidor."""
        if self._sending:
            return
        message = self.txt_message.toPlainText().strip()
        if not message:
            QMessageBox.warning(self, "Feedback", "Escreva uma mensagem antes de enviar.")
            return

        self._sending = True
        self.btn_send.setEnabled(False)
        self.btn_send.setText("Enviando...")

        self._worker = _FeedbackSendWorker(
            self._category or "suporte", message, self.radio_yes.isChecked()
        )
        self._worker.finished.connect(self._on_sent)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_sent(self, result: dict):
        self._sending = False
        self.btn_send.setEnabled(True)
        self.btn_send.setText("Enviar")
        if result.get("success"):
            QMessageBox.information(
                self, "Feedback",
                result.get("message", "Feedback enviado. Obrigado!")
            )
            self.accept()
        else:
            QMessageBox.warning(
                self, "Feedback",
                result.get("message", "Falha ao enviar. Tente novamente.")
            )

    def _on_error(self, error_msg: str):
        self._sending = False
        self.btn_send.setEnabled(True)
        self.btn_send.setText("Enviar")
        QMessageBox.critical(self, "Feedback", f"Erro ao enviar:\n{error_msg}")
