# ============================================================
#  client/ui_config.py
#  Aba Configurações — Servidor, tema, cache e caminhos
# ============================================================

import os
import sys
import json
import shutil
from datetime import datetime
from typing import Dict, Any, Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QSpinBox, QGroupBox, QFormLayout,
    QMessageBox, QScrollArea, QProgressBar, QFileDialog,
    QCheckBox, QPlainTextEdit, QFrame, QListWidget, QStackedWidget
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont

from .api_client import api
from .database import local_db
from .config import SERVER_CONFIG_PATH


# ============================================================
#  PERSISTÊNCIA DE CONFIGURAÇÕES
# ============================================================

SETTINGS_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "SNF_ConsultaPCs", "Client"
)
SETTINGS_FILE = os.path.join(SETTINGS_DIR, "settings.json")

DEFAULT_SETTINGS = {
    "server_url": "",
    "auto_discover": True,
    "theme": "light",
    "font_size": 10,
    "timeout_seconds": 5,
    "auto_refresh_interval": 60,
    "copy_dest_dir": r"Z:\PURCHASES\001 - PURCHASE ORDERS\App - Consulta de PCs recentes\Resultado",
    # Follow-up
    "followup_initial_filter": "Todos",
    "followup_default_reminder_days": 3,
    "followup_notify_updates": True,
    # Consulta de Pedidos
    "consulta_search_limit": 500,
    "consulta_open_dest_after_copy": False,
    "consulta_confirm_before_copy": True,
    "consulta_copy_sound": False,
    "outlook_max_results": 100,
    # Aparência / Acessibilidade
    "accent_color": "#002D71",
    "table_density": "comfortable",
    "high_contrast": False,
    "reduce_animations": False,
    # Aplicativo
    "start_with_windows": False,
    "restore_last_tab": True,
    "last_tab_index": 0,
    # Servidor
    "sync_queue_on_start": False,
    # Atualizações
    "updates_auto_check": True,
}

# Cores de destaque disponíveis (Aparência). O padrão é o azul-marinho
# institucional da logo SDC, o mesmo usado na barra superior.
ACCENT_COLORS = {
    "Azul SDC (padrão)": "#002D71",
    "Azul Classico": "#005A9E",
    "Verde": "#1E7B34",
    "Roxo": "#6F42C1",
    "Laranja": "#C55A11",
}

DEFAULT_ACCENT = ACCENT_COLORS["Azul SDC (padrão)"]


def get_accent() -> str:
    """Retorna a cor de destaque configurada (padrão: azul-marinho SDC)."""
    try:
        return str(load_settings().get("accent_color", DEFAULT_ACCENT))
    except Exception:
        return DEFAULT_ACCENT


def adjust_color(hex_color: str, factor: float) -> str:
    """Clareia (factor > 0) ou escurece (factor < 0) uma cor #RRGGBB.

    factor varia de -1 a 1; ex.: -0.2 escurece 20% em direcao ao preto.
    """
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    if factor >= 0:
        r = int(r + (255 - r) * factor)
        g = int(g + (255 - g) * factor)
        b = int(b + (255 - b) * factor)
    else:
        r = int(r * (1 + factor))
        g = int(g * (1 + factor))
        b = int(b * (1 + factor))
    return f"#{r:02X}{g:02X}{b:02X}"


def set_start_with_windows(enabled: bool, exe_path: Optional[str] = None) -> None:
    """Registra/remove o cliente na inicialização do Windows (HKCU\\Run).

    Sem privilégios de administrador — chave por usuário. Fora do
    Windows (ex.: testes em Linux), a função é um no-op silencioso.
    """
    if os.name != "nt":
        return
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    value_name = "SDC_Compras"
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            target = exe_path or sys.executable
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, f'"{target}"')
        else:
            try:
                winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass


def load_settings() -> Dict[str, Any]:
    """Carrega configurações do arquivo JSON."""
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
                # Merge com defaults para garantir todas as chaves
                settings = DEFAULT_SETTINGS.copy()
                settings.update(loaded)
                return settings
        except Exception:
            pass
    return DEFAULT_SETTINGS.copy()


def save_settings(settings: Dict[str, Any]):
    """Salva configurações no arquivo JSON."""
    os.makedirs(SETTINGS_DIR, exist_ok=True)
    with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)


# ============================================================
#  ABA CONFIGURAÇÕES
# ============================================================

class ConfigTab(QWidget):
    """Aba de configurações do aplicativo."""

    theme_changed = pyqtSignal(str)
    server_changed = pyqtSignal(str)

    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.settings = load_settings()
        self._init_ui()
        self._load_current_values()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(15, 15, 15, 15)

        # Páginas consolidadas (categorias unidas, estilo Excel):
        # Geral / Aparência / Consulta e Caminhos / Servidor e Cache.
        page_geral = QWidget()
        geral_layout = QVBoxLayout(page_geral)
        geral_layout.setContentsMargins(10, 10, 10, 10)
        geral_layout.setSpacing(10)
        self._init_followup_group(geral_layout)
        self._init_copy_group(geral_layout)
        self._init_app_group(geral_layout)
        geral_layout.addStretch()

        page_aparencia = QWidget()
        ap_layout = QVBoxLayout(page_aparencia)
        ap_layout.setContentsMargins(10, 10, 10, 10)
        ap_layout.setSpacing(10)
        self._init_appearance_group(ap_layout)
        self._init_accessibility_group(ap_layout)
        ap_layout.addStretch()

        page_consulta = QWidget()
        con_layout = QVBoxLayout(page_consulta)
        con_layout.setContentsMargins(10, 10, 10, 10)
        con_layout.setSpacing(10)
        self._init_consulta_group(con_layout)
        self._init_paths_group(con_layout)
        con_layout.addStretch()

        page_servidor = QWidget()
        srv_layout = QVBoxLayout(page_servidor)
        srv_layout.setContentsMargins(10, 10, 10, 10)
        srv_layout.setSpacing(10)
        self._init_server_group(srv_layout)
        self._init_cache_group(srv_layout)
        srv_layout.addStretch()

        # Layout estilo "Opções do Excel": lista de categorias a
        # esquerda + painel de conteúdo a direita (QStackedWidget).
        body = QHBoxLayout()
        body.setSpacing(12)

        self.nav_list = QListWidget()
        self.nav_list.setFixedWidth(200)
        # Seleção e cores vem do QSS global (regra accentNav), que segue
        # a cor de destaque configurada e o tema claro/escuro.
        self.nav_list.setProperty("accentNav", True)

        self.pages = QStackedWidget()
        for titulo, widget in (
            ("Geral", page_geral),
            ("Aparência", page_aparencia),
            ("Consulta e Caminhos", page_consulta),
            ("Servidor e Cache", page_servidor),
        ):
            self.nav_list.addItem(titulo)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(widget)
            self.pages.addWidget(scroll)

        self.nav_list.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav_list.setCurrentRow(0)

        body.addWidget(self.nav_list)
        body.addWidget(self.pages, 1)
        layout.addLayout(body, 1)

        # Botões globais
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_save = QPushButton("Salvar Configurações")
        self.btn_save.setMinimumWidth(150)
        self.btn_save.clicked.connect(self._save_all)
        btn_layout.addWidget(self.btn_save)

        self.btn_reset = QPushButton("Restaurar Padrões")
        self.btn_reset.setMinimumWidth(150)
        self.btn_reset.clicked.connect(self._reset_defaults)
        btn_layout.addWidget(self.btn_reset)

        layout.addLayout(btn_layout)

        # Status
        self.lbl_status = QLabel("Pronto.")
        layout.addWidget(self.lbl_status)

    # ========================================================
    #  ABA SERVIDOR
    # ========================================================

    def _init_server_group(self, layout: QVBoxLayout):
        group = QGroupBox("Conexão com Servidor")
        form = QFormLayout(group)

        self.chk_auto_discover = QCheckBox("Usar descoberta automática via server_config.json na rede")
        self.chk_auto_discover.stateChanged.connect(self._toggle_server_url)
        form.addRow(self.chk_auto_discover)

        self.txt_server_url = QLineEdit()
        self.txt_server_url.setPlaceholderText("http://192.168.1.100:8000")
        self.txt_server_url.setMinimumWidth(350)
        form.addRow("URL do Servidor:", self.txt_server_url)

        self.spin_timeout = QSpinBox()
        self.spin_timeout.setRange(1, 60)
        self.spin_timeout.setSuffix(" segundos")
        form.addRow("Timeout de Conexão:", self.spin_timeout)

        self.spin_refresh = QSpinBox()
        self.spin_refresh.setRange(10, 600)
        self.spin_refresh.setSuffix(" segundos")
        form.addRow("Intervalo de Refresh:", self.spin_refresh)

        btn_test = QPushButton("Testar Conexão")
        btn_test.clicked.connect(self._test_connection)
        form.addRow(btn_test)

        self.lbl_test_result = QLabel("")
        self.lbl_test_result.setWordWrap(True)
        form.addRow(self.lbl_test_result)

        self.chk_sync_start = QCheckBox("Sincronizar fila local ao iniciar o aplicativo")
        form.addRow(self.chk_sync_start)

        layout.addWidget(group)

    def _toggle_server_url(self):
        """Habilita/desabilita campo URL baseado no checkbox."""
        self.txt_server_url.setEnabled(not self.chk_auto_discover.isChecked())

    def _test_connection(self):
        """Testa conectividade com o servidor."""
        url = self.txt_server_url.text().strip()
        if not url and not self.chk_auto_discover.isChecked():
            QMessageBox.warning(self, "Testar", "Informe a URL do servidor.")
            return

        # Temporariamente sobrescreve URL do api_client para teste
        old_url = api.server_url
        if url:
            api.server_url = url

        self.lbl_test_result.setText("Testando...")
        self.lbl_test_result.setStyleSheet("color: #666;")

        try:
            online = api.is_online(force_check=True)
            if online:
                health = api._make_request("/api/health", timeout=5)
                version = health.get("version", "?") if health else "?"
                orders = health.get("indexed_orders", 0) if health else 0
                self.lbl_test_result.setText(
                    f"Conexão OK!  |  Versão: {version}  |  Pedidos indexados: {orders}"
                )
                self.lbl_test_result.setStyleSheet("color: #28A745; font-weight: bold;")
            else:
                self.lbl_test_result.setText("Servidor não responde. Verifique URL e firewall.")
                self.lbl_test_result.setStyleSheet("color: #DC3545; font-weight: bold;")
        except Exception as e:
            self.lbl_test_result.setText(f"Erro: {str(e)}")
            self.lbl_test_result.setStyleSheet("color: #DC3545;")
        finally:
            api.server_url = old_url

    # ========================================================
    #  ABA APARÊNCIA
    # ========================================================

    def _init_appearance_group(self, layout: QVBoxLayout):
        group = QGroupBox("Tema e Fontes")
        form = QFormLayout(group)

        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(["Claro", "Escuro"])
        form.addRow("Tema:", self.cmb_theme)

        self.cmb_accent = QComboBox()
        self.cmb_accent.addItems(ACCENT_COLORS.keys())
        form.addRow("Cor de Destaque:", self.cmb_accent)

        self.spin_font = QSpinBox()
        self.spin_font.setRange(8, 16)
        self.spin_font.setSuffix(" pt")
        form.addRow("Tamanho da Fonte:", self.spin_font)

        btn_preview = QPushButton("Aplicar Tema (Preview)")
        btn_preview.clicked.connect(self._apply_theme_preview)
        form.addRow(btn_preview)

        layout.addWidget(group)

    def _apply_theme_preview(self):
        """Aplica tema imediatamente para preview."""
        theme = "dark" if self.cmb_theme.currentText() == "Escuro" else "light"
        self.theme_changed.emit(theme)
        self.lbl_status.setText(f"Tema '{theme}' aplicado.")

    # ========================================================
    #  ABA CACHE
    # ========================================================

    def _init_cache_group(self, layout: QVBoxLayout):
        # Estatísticas
        stats_group = QGroupBox("Estatísticas do Cache Local")
        stats_layout = QFormLayout(stats_group)

        self.lbl_local_count = QLabel("0")
        stats_layout.addRow("Pedidos indexados localmente:", self.lbl_local_count)

        self.lbl_pending_count = QLabel("0")
        stats_layout.addRow("Itens pendentes na fila:", self.lbl_pending_count)

        self.lbl_db_size = QLabel("0 KB")
        stats_layout.addRow("Tamanho do banco local:", self.lbl_db_size)

        self.lbl_settings_size = QLabel("0 KB")
        stats_layout.addRow("Tamanho das configurações:", self.lbl_settings_size)

        layout.addWidget(stats_group)

        # Ações
        actions_group = QGroupBox("Ações")
        actions_layout = QVBoxLayout(actions_group)

        btn_refresh_stats = QPushButton("Atualizar Estatísticas")
        btn_refresh_stats.clicked.connect(self._refresh_cache_stats)
        actions_layout.addWidget(btn_refresh_stats)

        btn_clear_cache = QPushButton("Limpar Cache Local")
        btn_clear_cache.setStyleSheet("color: #DC3545;")
        btn_clear_cache.clicked.connect(self._clear_cache)
        actions_layout.addWidget(btn_clear_cache)

        btn_export_cache = QPushButton("Exportar Backup do Cache")
        btn_export_cache.clicked.connect(self._export_cache)
        actions_layout.addWidget(btn_export_cache)

        btn_force_sync = QPushButton("Forçar Sincronização da Fila")
        btn_force_sync.clicked.connect(self._force_sync_queue)
        actions_layout.addWidget(btn_force_sync)

        layout.addWidget(actions_group)

    def _refresh_cache_stats(self):
        """Atualiza estatísticas do cache."""
        try:
            count = local_db.get_local_count()
            self.lbl_local_count.setText(str(count))
        except Exception as e:
            self.lbl_local_count.setText(f"Erro: {e}")

        try:
            pending = api.get_pending_count()
            self.lbl_pending_count.setText(str(pending))
        except Exception as e:
            self.lbl_pending_count.setText(f"Erro: {e}")

        try:
            from .database import INDEX_DB, QUEUE_DB
            size = 0
            for db_path in [INDEX_DB, QUEUE_DB]:
                if os.path.exists(db_path):
                    size += os.path.getsize(db_path)
            self.lbl_db_size.setText(f"{size / 1024:.1f} KB")
        except Exception as e:
            self.lbl_db_size.setText(f"Erro: {e}")

        try:
            if os.path.exists(SETTINGS_FILE):
                size = os.path.getsize(SETTINGS_FILE)
                self.lbl_settings_size.setText(f"{size / 1024:.1f} KB")
            else:
                self.lbl_settings_size.setText("0 KB")
        except Exception as e:
            self.lbl_settings_size.setText(f"Erro: {e}")

        self.lbl_status.setText("Estatísticas atualizadas.")

    def _clear_cache(self):
        """Limpa cache local após confirmação."""
        reply = QMessageBox.question(
            self, "Limpar Cache",
            "Tem certeza que deseja limpar o cache local?\n"
            "Isso removera todos os pedidos indexados localmente.\n"
            "Os dados do servidor não serão afetados.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            local_db.clear_local_index()
            self.lbl_status.setText("Cache local limpo.")
            self._refresh_cache_stats()
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao limpar cache:\n{str(e)}")

    def _export_cache(self):
        """Exporta banco local para arquivo de backup."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"snf_cache_backup_{timestamp}.zip"

        dest, _ = QFileDialog.getSaveFileName(
            self, "Exportar Backup", default_name, "ZIP Files (*.zip)"
        )
        if not dest:
            return

        try:
            from .database import INDEX_DB, QUEUE_DB
            import zipfile

            with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as zf:
                for db_path in [INDEX_DB, QUEUE_DB]:
                    if os.path.exists(db_path):
                        zf.write(db_path, os.path.basename(db_path))
                if os.path.exists(SETTINGS_FILE):
                    zf.write(SETTINGS_FILE, "settings.json")

            self.lbl_status.setText(f"Backup exportado: {dest}")
            QMessageBox.information(self, "Backup", f"Backup salvo em:\n{dest}")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao exportar:\n{str(e)}")

    def _force_sync_queue(self):
        """Forca sincronização da fila local sem bloquear a UI thread."""
        from PyQt6.QtCore import QTimer

        self.lbl_status.setText("Sincronizando fila...")
        try:
            pending = api.get_pending_count()
            if pending == 0:
                self.lbl_status.setText("Fila vazia. Nada a sincronizar.")
                return

            api.start_sync_thread()

            # Agenda verificação após 3s na thread da UI (não bloqueia)
            QTimer.singleShot(3000, lambda: self._on_sync_queue_finished(pending))
        except Exception as e:
            self.lbl_status.setText(f"Erro: {str(e)}")

    def _on_sync_queue_finished(self, original_pending: int):
        """Callback após timeout do sync — roda na UI thread."""
        api.stop_sync_thread()
        new_pending = api.get_pending_count()
        synced = original_pending - new_pending
        self.lbl_status.setText(f"Sincronizados: {synced} de {original_pending} itens.")
        self._refresh_cache_stats()

    # ========================================================
    #  ABA CAMINHOS
    # ========================================================

    def _init_paths_group(self, layout: QVBoxLayout):
        group = QGroupBox("Caminhos de Aplicativos Externos")
        form = QFormLayout(group)

        # O campo "Outlook Searcher" (PoOutlookSearcher.exe) foi removido:
        # a busca no Outlook agora é nativa via COM, sem executável externo.
        self.txt_server_config = QLineEdit()
        self.txt_server_config.setPlaceholderText(r"Z:\PURCHASES\...\server_config.json")
        self.txt_server_config.setMinimumWidth(400)
        self.txt_server_config.setReadOnly(True)
        form.addRow("Config de Rede:", self.txt_server_config)

        layout.addWidget(group)

        # Grupo: Pasta de Destino para Cópias
        group_dest = QGroupBox("Pasta de Destino para Cópias")
        form_dest = QFormLayout(group_dest)

        self.txt_copy_dest = QLineEdit()
        self.txt_copy_dest.setPlaceholderText(r"Z:\PURCHASES\...\Resultado")
        self.txt_copy_dest.setMinimumWidth(400)
        btn_browse_dest = QPushButton("Procurar...")
        btn_browse_dest.clicked.connect(self._browse_dest_folder)

        dest_layout = QHBoxLayout()
        dest_layout.addWidget(self.txt_copy_dest)
        dest_layout.addWidget(btn_browse_dest)
        form_dest.addRow("Pasta de Destino:", dest_layout)

        layout.addWidget(group_dest)

    def _browse_dest_folder(self):
        """Abre dialog para selecionar pasta de destino."""
        path = QFileDialog.getExistingDirectory(
            self, "Selecionar Pasta de Destino", self.txt_copy_dest.text() or ""
        )
        if path:
            self.txt_copy_dest.setText(path)

    # ========================================================
    #  GRUPO FOLLOW-UP
    # ========================================================

    def _init_followup_group(self, layout: QVBoxLayout):
        group = QGroupBox("Follow-up")
        form = QFormLayout(group)

        self.cmb_fu_filter = QComboBox()
        self.cmb_fu_filter.addItems(
            ["Todos", "EM ANDAMENTO", "ENTREGA PARCIAL", "EM ATRASO"]
        )
        form.addRow("Filtro inicial ao abrir:", self.cmb_fu_filter)

        self.spin_reminder_days = QSpinBox()
        self.spin_reminder_days.setRange(0, 30)
        self.spin_reminder_days.setSuffix(" dias")
        form.addRow("Lembrete padrão (novas tratativas):", self.spin_reminder_days)

        self.chk_notify_updates = QCheckBox(
            "Avisar quando outro usuário atualizar um follow-up"
        )
        form.addRow(self.chk_notify_updates)

        layout.addWidget(group)

    def _init_copy_group(self, layout: QVBoxLayout):
        group = QGroupBox("Cópia de Pedidos")
        form = QFormLayout(group)

        self.chk_confirm_copy = QCheckBox("Confirmar antes de copiar pedidos")
        form.addRow(self.chk_confirm_copy)

        self.chk_open_dest = QCheckBox("Abrir pasta de destino após copiar")
        form.addRow(self.chk_open_dest)

        self.chk_copy_sound = QCheckBox("Tocar som ao concluir a cópia")
        form.addRow(self.chk_copy_sound)

        layout.addWidget(group)

    # ========================================================
    #  GRUPO CONSULTA DE PEDIDOS
    # ========================================================

    def _init_consulta_group(self, layout: QVBoxLayout):
        group = QGroupBox("Busca de Pedidos e E-mails")
        form = QFormLayout(group)

        self.spin_search_limit = QSpinBox()
        self.spin_search_limit.setRange(100, 2000)
        self.spin_search_limit.setSingleStep(100)
        form.addRow("Limite de resultados por busca:", self.spin_search_limit)

        self.spin_outlook_limit = QSpinBox()
        self.spin_outlook_limit.setRange(10, 500)
        self.spin_outlook_limit.setSingleStep(10)
        form.addRow("Limite de e-mails (busca no Outlook):", self.spin_outlook_limit)

        layout.addWidget(group)

    # ========================================================
    #  GRUPO ACESSIBILIDADE
    # ========================================================

    def _init_accessibility_group(self, layout: QVBoxLayout):
        group = QGroupBox("Acessibilidade")
        form = QFormLayout(group)

        self.cmb_density = QComboBox()
        self.cmb_density.addItems(["Confortável", "Compacta"])
        form.addRow("Densidade das tabelas:", self.cmb_density)

        self.chk_high_contrast = QCheckBox(
            "Alto contraste (bordas e textos reforcados)"
        )
        form.addRow(self.chk_high_contrast)

        self.chk_reduce_anim = QCheckBox("Reduzir animações da interface")
        form.addRow(self.chk_reduce_anim)

        layout.addWidget(group)

    # ========================================================
    #  GRUPO APLICATIVO
    # ========================================================

    def _init_app_group(self, layout: QVBoxLayout):
        group = QGroupBox("Inicialização do Aplicativo")
        form = QFormLayout(group)

        self.chk_start_windows = QCheckBox("Iniciar com o Windows")
        form.addRow(self.chk_start_windows)

        self.chk_restore_tab = QCheckBox("Restaurar última aba aberta ao iniciar")
        form.addRow(self.chk_restore_tab)

        layout.addWidget(group)

    # ========================================================
    #  CARREGAR / SALVAR
    # ========================================================

    def _load_current_values(self):
        """Carrega valores salvos nos controles."""
        self.chk_auto_discover.setChecked(self.settings.get("auto_discover", True))
        self.txt_server_url.setText(self.settings.get("server_url", ""))
        self.txt_server_url.setEnabled(not self.chk_auto_discover.isChecked())
        self.spin_timeout.setValue(self.settings.get("timeout_seconds", 5))
        self.spin_refresh.setValue(self.settings.get("auto_refresh_interval", 60))

        theme = self.settings.get("theme", "light")
        self.cmb_theme.setCurrentText("Escuro" if theme == "dark" else "Claro")
        self.spin_font.setValue(self.settings.get("font_size", 10))

        self.txt_server_config.setText(SERVER_CONFIG_PATH)
        self.txt_copy_dest.setText(self.settings.get("copy_dest_dir", DEFAULT_SETTINGS["copy_dest_dir"]))

        # Follow-up
        self.cmb_fu_filter.setCurrentText(
            self.settings.get("followup_initial_filter", "Todos")
        )
        self.spin_reminder_days.setValue(
            int(self.settings.get("followup_default_reminder_days", 3))
        )
        self.chk_notify_updates.setChecked(
            bool(self.settings.get("followup_notify_updates", True))
        )

        # Consulta de Pedidos / Cópia
        self.spin_search_limit.setValue(
            int(self.settings.get("consulta_search_limit", 500))
        )
        self.chk_open_dest.setChecked(
            bool(self.settings.get("consulta_open_dest_after_copy", False))
        )
        self.chk_confirm_copy.setChecked(
            bool(self.settings.get("consulta_confirm_before_copy", True))
        )
        self.chk_copy_sound.setChecked(
            bool(self.settings.get("consulta_copy_sound", False))
        )
        self.spin_outlook_limit.setValue(
            int(self.settings.get("outlook_max_results", 100))
        )

        # Cor de destaque
        accent = self.settings.get("accent_color", DEFAULT_ACCENT)
        accent_name = next(
            (n for n, c in ACCENT_COLORS.items() if c == accent),
            "Azul (padrão)",
        )
        self.cmb_accent.setCurrentText(accent_name)

        # Servidor extra
        self.chk_sync_start.setChecked(
            bool(self.settings.get("sync_queue_on_start", False))
        )

        # Acessibilidade
        density = self.settings.get("table_density", "comfortable")
        self.cmb_density.setCurrentText(
            "Compacta" if density == "compact" else "Confortável"
        )
        self.chk_high_contrast.setChecked(
            bool(self.settings.get("high_contrast", False))
        )
        self.chk_reduce_anim.setChecked(
            bool(self.settings.get("reduce_animations", False))
        )

        # Aplicativo
        self.chk_start_windows.setChecked(
            bool(self.settings.get("start_with_windows", False))
        )
        self.chk_restore_tab.setChecked(
            bool(self.settings.get("restore_last_tab", True))
        )

        self._refresh_cache_stats()

    def _save_all(self):
        """Salva todas as configurações."""
        self.settings["auto_discover"] = self.chk_auto_discover.isChecked()
        self.settings["server_url"] = self.txt_server_url.text().strip()
        self.settings["timeout_seconds"] = self.spin_timeout.value()
        self.settings["auto_refresh_interval"] = self.spin_refresh.value()
        self.settings["theme"] = "dark" if self.cmb_theme.currentText() == "Escuro" else "light"
        self.settings["font_size"] = self.spin_font.value()
        self.settings["copy_dest_dir"] = self.txt_copy_dest.text().strip()

        # Follow-up
        self.settings["followup_initial_filter"] = self.cmb_fu_filter.currentText()
        self.settings["followup_default_reminder_days"] = self.spin_reminder_days.value()
        self.settings["followup_notify_updates"] = self.chk_notify_updates.isChecked()

        # Consulta de Pedidos / Cópia
        self.settings["consulta_search_limit"] = self.spin_search_limit.value()
        self.settings["consulta_open_dest_after_copy"] = self.chk_open_dest.isChecked()
        self.settings["consulta_confirm_before_copy"] = self.chk_confirm_copy.isChecked()
        self.settings["consulta_copy_sound"] = self.chk_copy_sound.isChecked()
        self.settings["outlook_max_results"] = self.spin_outlook_limit.value()

        # Cor de destaque
        self.settings["accent_color"] = ACCENT_COLORS.get(
            self.cmb_accent.currentText(), DEFAULT_ACCENT
        )

        # Servidor extra
        self.settings["sync_queue_on_start"] = self.chk_sync_start.isChecked()

        # Acessibilidade
        self.settings["table_density"] = (
            "compact" if self.cmb_density.currentText() == "Compacta" else "comfortable"
        )
        self.settings["high_contrast"] = self.chk_high_contrast.isChecked()
        self.settings["reduce_animations"] = self.chk_reduce_anim.isChecked()

        # Aplicativo
        self.settings["start_with_windows"] = self.chk_start_windows.isChecked()
        self.settings["restore_last_tab"] = self.chk_restore_tab.isChecked()

        try:
            save_settings(self.settings)

            # Inicialização com o Windows (registro HKCU, sem admin)
            try:
                set_start_with_windows(self.settings["start_with_windows"])
            except Exception as e:
                self.lbl_status.setText(f"Aviso: não foi possível registrar inicialização: {e}")

            # Reaplica tema para refletir densidade/contraste/animações
            if hasattr(self.parent_window, "_apply_theme"):
                self.parent_window._apply_theme(self.settings["theme"])

            # Aplica tema imediatamente
            self.theme_changed.emit(self.settings["theme"])

            # Notifica mudanca de servidor
            if self.settings["server_url"]:
                self.server_changed.emit(self.settings["server_url"])

            self.lbl_status.setText("Configurações salvas com sucesso.")
            QMessageBox.information(self, "Salvar", "Configurações salvas.")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao salvar:\n{str(e)}")

    def _reset_defaults(self):
        """Restaura configurações padrão."""
        reply = QMessageBox.question(
            self, "Restaurar",
            "Restaurar todas as configurações para os valores padrão?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.settings = DEFAULT_SETTINGS.copy()
        self._load_current_values()
        save_settings(self.settings)
        self.theme_changed.emit("light")
        self.lbl_status.setText("Configurações restauradas para padrão.")