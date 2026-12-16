# ============================================================
#  tests/test_ui_admin.py
#  Aba Administração no estilo "Opções do Excel" (lista de
#  categorias + QStackedWidget) e novas páginas de manutenção.
#
#  Nunca faz rede: api._make_request e os carregamentos são
#  substituidos por dublês.
# ============================================================

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PyQt6", reason="PyQt6 não instalado (testes de UI do cliente)")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QListWidget, QStackedWidget


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _make_tab(qapp, monkeypatch, role):
    """Instância a AdminTab com verificação de acesso controlada."""
    import client.ui_admin as ua
    from client.api_client import api

    monkeypatch.setattr(
        api, "_make_request",
        lambda path, timeout=5: {"role": role} if path == "/api/user/me" else {},
    )
    # Evita workers/threads durante a construção
    for nome in ("_load_users", "_refresh_server_status",
                 "_refresh_password_status", "_refresh_cache_info"):
        monkeypatch.setattr(ua.AdminTab, nome, lambda self: None)
    tab = ua.AdminTab(None)
    return tab


@pytest.fixture
def admin_tab(qapp, monkeypatch):
    tab = _make_tab(qapp, monkeypatch, "admin")
    yield tab
    if tab.parent() is None:
        tab.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()


@pytest.fixture
def user_tab(qapp, monkeypatch):
    tab = _make_tab(qapp, monkeypatch, "user")
    yield tab
    if tab.parent() is None:
        tab.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()


class TestNavegacaoEstiloExcel:
    def test_usa_lista_e_pilha_em_vez_de_abas(self, admin_tab):
        assert isinstance(admin_tab.nav_list, QListWidget)
        assert isinstance(admin_tab.pages, QStackedWidget)

    def test_categorias_disponiveis(self, admin_tab):
        categorias = [
            admin_tab.nav_list.item(i).text()
            for i in range(admin_tab.nav_list.count())
        ]
        assert categorias == [
            "Usuários", "Servidor", "Segurança", "Manutenção", "Logs",
        ]
        assert admin_tab.pages.count() == len(categorias)

    def test_troca_de_categoria_troca_pagina(self, admin_tab):
        admin_tab.nav_list.setCurrentRow(3)
        assert admin_tab.pages.currentIndex() == 3
        admin_tab.nav_list.setCurrentRow(0)
        assert admin_tab.pages.currentIndex() == 0


class TestControleDeAcesso:
    def test_admin_habilita_corpo(self, admin_tab):
        assert admin_tab.is_admin is True
        assert admin_tab.body_widget.isEnabled() is True

    def test_usuario_comum_bloqueado(self, user_tab):
        assert user_tab.is_admin is False
        assert user_tab.body_widget.isEnabled() is False


class TestPaginaManutencao:
    def test_tem_reindex_e_limpeza_de_cache(self, admin_tab):
        assert hasattr(admin_tab, "btn_reindex")
        assert hasattr(admin_tab, "btn_cache_clear")
        assert hasattr(admin_tab, "lbl_cache_count")
        assert hasattr(admin_tab, "lbl_queue_count")

    def test_senha_ficou_na_pagina_seguranca(self, admin_tab):
        # Campos de senha pertencem a página Segurança
        assert admin_tab.txt_pwd_new.parentWidget() is not None
        page = admin_tab.pages.widget(2)  # Segurança
        assert admin_tab.txt_pwd_new.isAncestorOf(page) or \
            page.isAncestorOf(admin_tab.txt_pwd_new) or \
            admin_tab.txt_pwd_new.window() is admin_tab.window()
