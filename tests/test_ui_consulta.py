# ============================================================
#  tests/test_ui_consulta.py
#  Extracao de pedido/material com separadores colados,
#  visibilidade do checkbox e largura uniforme das colunas.
# ============================================================

import pytest
from PyQt6.QtWidgets import QApplication, QHeaderView, QCheckBox

from client.ui_consulta import ConsultaTab, extract_pedido
from server.database import _extract_material


class TestExtractPedido:
    def test_separador_normal(self):
        assert extract_pedido(
            "PC 0024-2026 - ACIDO CITRICO - FORNECEDOR X"
        ) == "PC 0024-2026"

    def test_separador_colado(self):
        assert extract_pedido(
            "PC 0261-2025- PEROXIDO HIDORGENIO BOMBONAS -COREMAL"
        ) == "PC 0261-2025"

    def test_po_com_rm(self):
        assert extract_pedido(
            "PO 2025-0261 RM - FILTRO PRENSA -ACME"
        ) == "PO 2025-0261 RM"

    def test_sem_espacos(self):
        assert extract_pedido("PC 0001-2026-MATERIAL COLADO") == "PC 0001-2026"

    def test_vazio(self):
        assert extract_pedido("") == ""


class TestExtractMaterial:
    def test_separador_colado(self):
        assert _extract_material(
            "PC 0261-2025- PEROXIDO HIDORGENIO BOMBONAS -COREMAL"
        ) == "PEROXIDO HIDORGENIO BOMBONAS"

    def test_formato_normal(self):
        assert _extract_material(
            "PC 0024-2026 - ACIDO CITRICO - FORNECEDOR X"
        ) == "ACIDO CITRICO"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def consulta_tab(app, monkeypatch, tmp_path):
    # Isola o settings.json do usuário real
    import client.ui_config as uc
    monkeypatch.setattr(uc, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    return ConsultaTab(parent_window=None)


class TestGridLayout:
    def test_larguras_das_colunas(self, consulta_tab):
        header = consulta_tab.grid.horizontalHeader()
        # Material flexivel (maior); Ano e Selecionar fixos e compactos
        assert header.sectionResizeMode(2) == QHeaderView.ResizeMode.Stretch
        assert header.sectionResizeMode(3) == QHeaderView.ResizeMode.Fixed
        assert header.sectionResizeMode(4) == QHeaderView.ResizeMode.Fixed
        assert header.sectionSize(3) <= 70
        assert header.sectionSize(2) >= header.sectionSize(3)

    def test_checkbox_maior(self, consulta_tab):
        consulta_tab._on_search_finished([{
            "folder_name": "PC 0261-2025- PEROXIDO -COREMAL",
            "supplier": "COREMAL", "material": "PEROXIDO",
            "year": "2025",
        }])
        chk_widget = consulta_tab.grid.cellWidget(0, 4)
        checkbox = chk_widget.findChild(QCheckBox)
        assert checkbox is not None
        assert "width: 18px" in checkbox.styleSheet()

    def test_pedido_extraido_na_coluna(self, consulta_tab):
        consulta_tab._on_search_finished([{
            "folder_name": "PC 0261-2025- PEROXIDO -COREMAL",
            "supplier": "COREMAL", "material": "PEROXIDO",
            "year": "2025",
        }])
        assert consulta_tab.grid.item(0, 1).text() == "PC 0261-2025"


class TestDarkTheme:
    """Regressão: aba Consulta legível no tema escuro."""

    def _popular(self, tab):
        tab._on_search_finished([{
            "folder_name": "PC 0261-2025- PEROXIDO -COREMAL",
            "supplier": "COREMAL", "material": "PEROXIDO",
            "year": "2025",
        }])

    def test_labels_visiveis_no_escuro(self, consulta_tab):
        consulta_tab._on_theme_changed("dark")
        assert "#E0E0E0" in consulta_tab.lbl_results.styleSheet()
        assert "#252526" in consulta_tab.bottom_panel.styleSheet()

    def test_destaque_linha_escuro_tem_texto_claro(self, consulta_tab):
        self._popular(consulta_tab)
        consulta_tab._on_theme_changed("dark")
        consulta_tab._highlight_row(0, True)
        item = consulta_tab.grid.item(0, 0)
        assert item.background().color().name() == "#0f4c81"
        assert item.foreground().color().name() == "#ffffff"

    def test_troca_de_tema_redestaca_selecionados(self, consulta_tab):
        self._popular(consulta_tab)
        widget = consulta_tab.grid.cellWidget(0, 4)
        widget.findChild(QCheckBox).setChecked(True)
        consulta_tab._on_theme_changed("dark")
        item = consulta_tab.grid.item(0, 0)
        assert item.background().color().name() == "#0f4c81"

    def test_volta_ao_claro(self, consulta_tab):
        consulta_tab._on_theme_changed("dark")
        consulta_tab._on_theme_changed("light")
        assert "#333" in consulta_tab.lbl_results.styleSheet()
        assert "#F0F0F0" in consulta_tab.bottom_panel.styleSheet()


class TestCheckboxCheckmark:
    def test_tique_explicito_no_estado_marcado(self, consulta_tab):
        consulta_tab._on_search_finished([{
            "folder_name": "PC 0261-2025- PEROXIDO -COREMAL",
            "supplier": "COREMAL", "material": "PEROXIDO", "year": "2025",
        }])
        checkbox = consulta_tab.grid.cellWidget(0, 4).findChild(QCheckBox)
        ss = checkbox.styleSheet()
        assert "border: 1px solid" in ss
        assert "image: url(" in ss

    def test_png_do_tique_existe(self):
        from client.ui_consulta import _checkmark_path
        import os
        assert os.path.exists(_checkmark_path())


class TestCheckboxCaminhoComEspaco:
    """Regressão: caminho do PNG com espaço/acento (usuário do Windows
    tipo "C:\\Users\\Jose Silva\\...") quebrava o parse do QSS — o
    checkbox voltava ao estilo nativo e ficava invisível no tema claro.
    O url() precisa ir entre aspas."""

    def test_url_do_tique_vai_entre_aspas(self, consulta_tab, monkeypatch):
        import client.ui_consulta as uc
        monkeypatch.setattr(
            uc, "_checkmark_path",
            lambda: "C:/Users/José Silva/AppData/Local/Temp/sdc check.png",
        )
        consulta_tab._on_search_finished([{
            "folder_name": "PC 0261-2025- PEROXIDO -COREMAL",
            "supplier": "COREMAL", "material": "PEROXIDO", "year": "2025",
        }])
        checkbox = consulta_tab.grid.cellWidget(0, 4).findChild(QCheckBox)
        ss = checkbox.styleSheet()
        assert 'image: url("' in ss

    def test_qss_parseia_mesmo_com_espaco_e_acento(self, app, consulta_tab, monkeypatch):
        import client.ui_consulta as uc
        from PyQt6.QtCore import qInstallMessageHandler
        monkeypatch.setattr(
            uc, "_checkmark_path",
            lambda: "C:/Users/José Silva/AppData/Local/Temp/sdc check.png",
        )
        consulta_tab._on_search_finished([{
            "folder_name": "PC 0261-2025- PEROXIDO -COREMAL",
            "supplier": "COREMAL", "material": "PEROXIDO", "year": "2025",
        }])
        checkbox = consulta_tab.grid.cellWidget(0, 4).findChild(QCheckBox)
        warnings: list = []
        qInstallMessageHandler(lambda mode, ctx, msg: warnings.append(msg))
        try:
            # Reaplicar forca o parse da folha pelo Qt
            checkbox.setStyleSheet(checkbox.styleSheet())
            checkbox.ensurePolished()
            app.processEvents()
        finally:
            qInstallMessageHandler(None)
        assert not any("Could not parse" in w for w in warnings)
