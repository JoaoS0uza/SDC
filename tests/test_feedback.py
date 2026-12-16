# ============================================================
#  tests/test_feedback.py
#  Feedback anônimo: mailer do servidor + dialog do client.
#  O envio real de e-mail é mockado (sem Outlook no sandbox).
# ============================================================

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import server.mailer as mailer


@pytest.fixture
def mock_send(monkeypatch):
    """Captura os e-mails em vez de enviar pelo Outlook."""
    sent = []
    monkeypatch.setattr(
        mailer, "_send_via_outlook",
        lambda subject, body: sent.append((subject, body))
    )
    return sent


class TestMailer:
    def test_email_anonimo_por_padrao(self, mock_send):
        mailer.send_feedback("problema", "Botão travou", windows_user="jsouza")
        subject, body = mock_send[0]
        assert "[SDC]" in subject and "problema" in subject.lower()
        assert "Botão travou" in body
        assert "jsouza" not in body  # anônimo: usuário não vai no corpo
        assert "anonimamente" in body.lower()

    def test_contato_autorizado_inclui_usuario(self, mock_send):
        mailer.send_feedback(
            "sugestão", "Adicionar exportação", allow_contact=True,
            windows_user="jsouza",
        )
        _, body = mock_send[0]
        assert "jsouza" in body

    def test_categoria_invalida_rejeitada(self, mock_send):
        with pytest.raises(ValueError):
            mailer.send_feedback("spam", "msg")
        assert not mock_send

    def test_mensagem_vazia_rejeitada(self, mock_send):
        with pytest.raises(ValueError):
            mailer.send_feedback("elogio", "   ")
        assert not mock_send

    def test_destinatario_fixo(self):
        assert mailer.FEEDBACK_RECIPIENT == "jsouza@snf.com"


# ------------------------------------------------------------
#  Dialog do client
# ------------------------------------------------------------

pytest.importorskip("PyQt6", reason="PyQt6 não instalado (testes de UI)")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QPushButton


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def dialog(qapp):
    from client.ui_feedback import FeedbackDialog

    dlg = FeedbackDialog()
    yield dlg
    dlg.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


class TestFeedbackDialog:
    def test_tres_opcoes_na_escolha(self, dialog):
        labels = [b.text() for b in dialog.findChildren(QPushButton)]
        assert "Fazer um elogio" in labels
        assert "Comunicar um problema" in labels
        assert "Fazer uma sugestão" in labels

    def test_selecionar_categoria_abre_formulario(self, dialog):
        dialog._select_category("problema")
        assert dialog._category == "problema"
        assert dialog._stack.currentIndex() == 1
        assert "problema" in dialog.lbl_form_title.text().lower()

    def test_envio_sem_mensagem_bloqueado(self, dialog, monkeypatch):
        dialog._select_category("elogio")
        dialog.txt_message.setPlainText("   ")
        called = []
        monkeypatch.setattr(
            "client.ui_feedback._FeedbackSendWorker.start",
            lambda self: called.append(True),
        )
        # QMessageBox.warning bloquearia — substitui por no-op
        monkeypatch.setattr(
            "client.ui_feedback.QMessageBox.warning", lambda *a, **k: None
        )
        dialog._send()
        assert not called  # worker nunca disparou

    def test_suporte_pula_escolha(self, qapp):
        from client.ui_feedback import FeedbackDialog

        dlg = FeedbackDialog(initial_category="suporte")
        try:
            assert dlg._category == "suporte"
            assert dlg._stack.currentIndex() == 1
            assert not dlg.btn_back.isVisibleTo(dlg)
        finally:
            dlg.deleteLater()
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()

    def test_anonimo_eh_o_padrao(self, dialog):
        assert dialog.radio_no.isChecked()
        assert not dialog.radio_yes.isChecked()
