# ============================================================
#  tests/test_ui_main.py
#  Janela principal: título SDC e abas ocultas no menu Sistema.
# ============================================================

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PyQt6", reason="PyQt6 não instalado (testes de UI do cliente)")

from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def main_window(qapp, monkeypatch):
    """Instância a MainWindow sem rede e sem timers."""
    import client.ui_main as um

    monkeypatch.setattr(um.MainWindow, "_start_status_timer", lambda self: None)
    window = um.MainWindow()
    yield window
    window.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


class TestBranding:
    def test_titulo_da_janela_eh_sdc(self, main_window):
        assert "SDC" in main_window.windowTitle()
        assert "Sistema Definitivo de Compras" in main_window.windowTitle()

    def test_header_sem_nome_antigo(self, main_window):
        from PyQt6.QtWidgets import QLabel

        textos = [
            lbl.text() for lbl in main_window.findChildren(QLabel)
        ]
        assert not any("Consulta de PCs" in t for t in textos)
        assert not any("Sistema de Ordens de Compra" in t for t in textos)


class TestHiddenTabs:
    def test_config_e_admin_ocultos_na_barra(self, main_window):
        bar = main_window.tabs.tabBar()
        visiveis = [
            bar.tabText(i) for i in range(bar.count()) if bar.isTabVisible(i)
        ]
        assert "Configurações" not in visiveis
        assert "Admin" not in visiveis
        # Abas principais continuam visiveis
        assert any("Consulta" in t for t in visiveis)
        assert any("Follow-up" in t for t in visiveis)

    def test_menu_sistema_abre_abas_ocultas(self, main_window):
        menus = [a.text() for a in main_window.menuBar().actions()]
        assert "Sistema" in menus

        system_menu = next(
            a.menu() for a in main_window.menuBar().actions()
            if a.text() == "Sistema"
        )
        acoes = {a.text(): a for a in system_menu.actions()}
        assert "Configurações" in acoes

        acoes["Configurações"].trigger()
        assert main_window.tabs.currentIndex() == main_window._idx_config


class TestAboutDialog:
    """Dialogo Sobre o Aplicativo com versão e direitos autorais."""

    def test_conteudo_do_sobre(self, main_window, qapp, monkeypatch):
        from PyQt6.QtWidgets import QDialog
        textos = []

        def fake_exec(self):
            textos.extend(
                lbl.text() for lbl in self.findChildren(QLabel)
            )
            return 0

        from PyQt6.QtWidgets import QLabel
        monkeypatch.setattr(QDialog, "exec", fake_exec)
        main_window._show_about()

        corpo = "\n".join(textos)
        assert "SDC — Sistema Definitivo de Compras" in corpo
        assert "Versão Atual: 2.0" in corpo
        assert "© 2026 SNF Flopam do Brasil" in corpo
        assert "uso exclusivo interno" in corpo
        assert "Follow-up" in corpo and "Consulta de Pedidos" in corpo


# ============================================================
#  Barra superior: sem badge de versão e com a cor de destaque
#  configurada (padrão = azul-marinho da logo SDC).
# ============================================================

class TestHeader:
    def test_sem_badge_de_versao(self, main_window):
        from PyQt6.QtWidgets import QLabel
        textos = [
            lbl.text() for lbl in main_window._header.findChildren(QLabel)
        ]
        assert "v2.0" not in textos
        assert "Sistema Definitivo de Compras" in textos

    def test_header_usa_cor_de_destaque_padrao(self, main_window):
        qss = main_window._header.styleSheet()
        assert "#002D71" in qss.upper()

    def test_header_muda_com_a_cor_de_destaque(self, main_window, monkeypatch):
        monkeypatch.setattr(
            "client.ui_config.get_accent", lambda: "#C55A11"
        )
        main_window._style_header()
        assert "#C55A11" in main_window._header.styleSheet().upper()
        # Texto continua branco/legível sobre a nova cor
        assert "color: white" in main_window._header.styleSheet().lower()
