# ============================================================
#  tests/test_config_extras.py
#  Novas configurações: follow-up, consulta, acessibilidade,
#  aplicativo — defaults, persistência e integração.
# ============================================================

import pytest
from PyQt6.QtWidgets import QApplication

from client.ui_config import (
    DEFAULT_SETTINGS, ConfigTab, load_settings, save_settings,
    set_start_with_windows,
)


NEW_KEYS = [
    "followup_initial_filter", "followup_default_reminder_days",
    "followup_notify_updates", "consulta_search_limit",
    "consulta_open_dest_after_copy", "outlook_max_results",
    "table_density", "high_contrast", "reduce_animations",
    "start_with_windows", "restore_last_tab", "last_tab_index",
]


class TestDefaults:
    def test_novas_chaves_existem(self):
        for key in NEW_KEYS:
            assert key in DEFAULT_SETTINGS, f"chave ausente: {key}"

    def test_start_with_windows_noop_fora_do_windows(self):
        # No Linux de teste não pode lancar exceção
        set_start_with_windows(True)
        set_start_with_windows(False)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def config_tab(qapp, monkeypatch, tmp_path):
    import client.ui_config as uc
    monkeypatch.setattr(uc, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(uc.ConfigTab, "_refresh_cache_stats", lambda self: None)
    parent = type("W", (), {"current_theme": "light", "_apply_theme": lambda s, t: None})()
    return ConfigTab(parent)


class TestConfigUI:
    def test_controles_carregam_valores(self, config_tab):
        assert config_tab.cmb_fu_filter.currentText() == "Todos"
        assert config_tab.spin_reminder_days.value() == 3
        assert config_tab.spin_search_limit.value() == 500
        assert config_tab.spin_outlook_limit.value() == 100
        assert config_tab.cmb_density.currentText() == "Confortável"
        assert not config_tab.chk_start_windows.isChecked()
        assert config_tab.chk_restore_tab.isChecked()

    def test_salvar_persiste_novas_chaves(self, config_tab, monkeypatch):
        monkeypatch.setattr(
            "client.ui_config.QMessageBox.information", lambda *a: None
        )
        config_tab.cmb_fu_filter.setCurrentText("EM ATRASO")
        config_tab.spin_search_limit.setValue(900)
        config_tab.cmb_density.setCurrentText("Compacta")
        config_tab.chk_high_contrast.setChecked(True)
        config_tab._save_all()

        saved = load_settings()
        assert saved["followup_initial_filter"] == "EM ATRASO"
        assert saved["consulta_search_limit"] == 900
        assert saved["table_density"] == "compact"
        assert saved["high_contrast"] is True


class TestIntegracaoConsulta:
    def test_limite_de_busca_das_configuracoes(self, qapp, monkeypatch, tmp_path):
        import client.ui_config as uc
        import client.ui_consulta as cons
        monkeypatch.setattr(uc, "SETTINGS_FILE", str(tmp_path / "s.json"))
        save_settings({**DEFAULT_SETTINGS, "consulta_search_limit": 700})
        tab = cons.ConsultaTab(parent_window=None)
        assert tab._get_setting("consulta_search_limit", 500) == 700

    def test_pasta_destino_lida_das_configuracoes(self, qapp, monkeypatch, tmp_path):
        """Regressão: local_db.get_config() não existe — a pasta de
        destino configurada nunca era lida (fallback silencioso)."""
        import client.ui_config as uc
        import client.ui_consulta as cons
        dest = tmp_path / "destino"
        dest.mkdir()
        monkeypatch.setattr(uc, "SETTINGS_FILE", str(tmp_path / "s.json"))
        save_settings({**DEFAULT_SETTINGS, "copy_dest_dir": str(dest)})
        tab = cons.ConsultaTab(parent_window=None)
        assert tab._dest_dir == str(dest)


class TestLayoutEstiloExcel:
    """Configurações com navegação lateral + páginas empilhadas."""

    def test_lista_de_categorias(self, config_tab):
        categorias = [
            config_tab.nav_list.item(i).text()
            for i in range(config_tab.nav_list.count())
        ]
        assert categorias == [
            "Geral", "Aparência", "Consulta e Caminhos", "Servidor e Cache",
        ]

    def test_navegacao_troca_pagina(self, config_tab):
        assert config_tab.pages.currentIndex() == 0
        config_tab.nav_list.setCurrentRow(3)
        assert config_tab.pages.currentIndex() == 3


class TestNovasOpcoes:
    def test_defaults_copia_e_destaque(self):
        assert DEFAULT_SETTINGS["consulta_confirm_before_copy"] is True
        assert DEFAULT_SETTINGS["consulta_copy_sound"] is False
        assert DEFAULT_SETTINGS["accent_color"] == "#002D71"
        assert DEFAULT_SETTINGS["sync_queue_on_start"] is False

    def test_salvar_novas_opcoes(self, config_tab, monkeypatch):
        monkeypatch.setattr(
            "client.ui_config.QMessageBox.information", lambda *a: None
        )
        config_tab.chk_confirm_copy.setChecked(False)
        config_tab.chk_copy_sound.setChecked(True)
        config_tab.cmb_accent.setCurrentText("Verde")
        config_tab.chk_sync_start.setChecked(True)
        config_tab._save_all()

        saved = load_settings()
        assert saved["consulta_confirm_before_copy"] is False
        assert saved["consulta_copy_sound"] is True
        assert saved["accent_color"] == "#1E7B34"
        assert saved["sync_queue_on_start"] is True

    def test_accent_no_qss(self, qapp, monkeypatch, tmp_path):
        """Cor de destaque configurada aparece na folha de estilo."""
        import client.ui_config as uc
        import client.ui_main as um
        monkeypatch.setattr(uc, "SETTINGS_FILE", str(tmp_path / "s.json"))
        save_settings({**DEFAULT_SETTINGS, "accent_color": "#6F42C1"})
        monkeypatch.setattr(um.MainWindow, "_start_status_timer", lambda self: None)
        win = um.MainWindow()
        assert "#6F42C1" in win.styleSheet()
        win.deleteLater()

    def test_accent_nos_cabecalhos_das_tabelas(self, qapp, monkeypatch, tmp_path):
        """Cabeçalhos do Follow-up e Consulta usam a cor de destaque."""
        import client.ui_config as uc
        monkeypatch.setattr(uc, "SETTINGS_FILE", str(tmp_path / "s.json"))
        save_settings({**DEFAULT_SETTINGS, "accent_color": "#6F42C1"})

        import client.ui_followup as fu
        monkeypatch.setattr(fu.FollowUpTab, "_start_auto_refresh", lambda self: None)
        monkeypatch.setattr(fu.FollowUpTab, "_load_followups", lambda self: None)
        tab = fu.FollowUpTab(None)
        assert "#6F42C1" in tab.grid.styleSheet()
        tab.deleteLater()

        import client.ui_consulta as cons
        ctab = cons.ConsultaTab(parent_window=None)
        assert "#6F42C1" in ctab.grid.styleSheet()
        ctab.deleteLater()
