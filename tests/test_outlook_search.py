# ============================================================
#  tests/test_outlook_search.py
#  Busca de e-mails no Outlook — logica testada com COM mockado
#  (não ha Outlook/pywin32 no ambiente de teste).
# ============================================================

import sys
from types import SimpleNamespace

import pytest

from client import outlook_search


class _FakeMail:
    def __init__(self, subject, body, sender="Fornecedor X", received="2026-08-18 10:00"):
        self.Subject = subject
        self.Body = body
        self.SenderName = sender
        self.ReceivedTime = received
        self.EntryID = f"ID-{subject}"
        self.displayed = False

    def Display(self):
        self.displayed = True


class _FakeItems:
    """Simula a coleção MAPI Items (1-based)."""

    def __init__(self, mails):
        self._mails = list(mails)

    @property
    def Count(self):
        return len(self._mails)

    def Item(self, i):
        return self._mails[i - 1]

    def Sort(self, field, descending):
        self._sorted = (field, descending)


def _patch_inbox(monkeypatch, mails):
    """Injeta caixa de entrada fake, sem importar win32com."""
    monkeypatch.setattr(
        outlook_search, "_get_inbox_items", lambda: _FakeItems(mails)
    )


class TestSearchInbox:
    def test_busca_por_assunto(self, monkeypatch):
        _patch_inbox(monkeypatch, [
            _FakeMail("PC 0905-2026 - cotação", ""),
            _FakeMail("Outro assunto", ""),
        ])
        results = outlook_search.search_inbox("0905-2026")
        assert len(results) == 1
        assert results[0]["subject"] == "PC 0905-2026 - cotação"
        assert results[0]["entry_id"]

    def test_busca_no_corpo(self, monkeypatch):
        _patch_inbox(monkeypatch, [
            _FakeMail("Cotação", "Segue proposta do pedido 0905-2026."),
        ])
        results = outlook_search.search_inbox("0905-2026")
        assert len(results) == 1

    def test_case_insensitive(self, monkeypatch):
        _patch_inbox(monkeypatch, [_FakeMail("pc 0905-2026 URGENTE", "")])
        assert len(outlook_search.search_inbox("0905-2026".upper())) == 1

    def test_limite_de_resultados(self, monkeypatch):
        _patch_inbox(monkeypatch, [
            _FakeMail(f"0905-2026 msg {i}", "") for i in range(10)
        ])
        assert len(outlook_search.search_inbox("0905-2026", max_results=3)) == 3

    def test_termo_vazio_levanta_erro(self, monkeypatch):
        _patch_inbox(monkeypatch, [])
        with pytest.raises(ValueError):
            outlook_search.search_inbox("   ")

    def test_item_com_falha_e_ignorado(self, monkeypatch):
        """Item que quebra na leitura não derruba a varredura."""
        class BadMail:
            @property
            def Subject(self):
                raise RuntimeError("item corrompido")

        _patch_inbox(monkeypatch, [BadMail(), _FakeMail("0905-2026 ok", "")])
        assert len(outlook_search.search_inbox("0905-2026")) == 1


class TestOutlookUnavailable:
    def test_sem_pywin32_mensagem_clara(self, monkeypatch):
        """Sem pywin32, erro orienta a instalação."""
        monkeypatch.setitem(sys.modules, "win32com", None)
        monkeypatch.setitem(sys.modules, "win32com.client", None)
        with pytest.raises(outlook_search.OutlookUnavailableError) as exc:
            outlook_search._get_inbox_items()
        assert "pywin32" in str(exc.value)


class TestOpenEmail:
    def test_entry_id_vazio_levanta_erro(self):
        with pytest.raises(ValueError):
            outlook_search.open_email("")
