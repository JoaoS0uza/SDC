# ============================================================
#  client/ui_main.py
#  Janela principal PyQt6 — Temas, abas, status
# ============================================================

import os
import sys
from datetime import datetime

try:
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QTabWidget, QLabel, QStatusBar, QMenuBar, QMenu, QMessageBox,
        QPushButton, QFrame, QSplitter
    )
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal
    from PyQt6.QtGui import (
        QFont, QIcon, QAction, QPixmap, QPainter, QColor, QPen, QBrush,
    )
    PYQT6_AVAILABLE = True
except ImportError:
    PYQT6_AVAILABLE = False

from .api_client import api
from .database import local_db

# ============================================================
#  TEMAS SNF
# ============================================================

THEMES = {
    "light": {
        "window_bg": "#FFFFFF",
        "text_color": "#000000",
        "tab_bg": "#F0F0F0",
        "tab_selected": "#0078D7",
        "button_bg": "#0078D7",
        "button_text": "#FFFFFF",
        "grid_bg": "#FFFFFF",
        "grid_alt": "#F5F5F5",
        "grid_header": "#E0E0E0",
        "border": "#CCCCCC",
        "status_online": "#28A745",
        "status_offline": "#DC3545",
        "card_bg": "#FFFFFF",
        "input_bg": "#FFFFFF",
        "highlight": "#0078D7",
        "tab_hover": "#DEE2E6"
    },
    "dark": {
        "window_bg": "#1E1E1E",
        "text_color": "#E0E0E0",
        "tab_bg": "#2D2D2D",
        "tab_selected": "#0078D7",
        "button_bg": "#0078D7",
        "button_text": "#FFFFFF",
        "grid_bg": "#252526",
        "grid_alt": "#2D2D2D",
        "grid_header": "#3C3C3C",
        "border": "#555555",
        "status_online": "#28A745",
        "status_offline": "#DC3545",
        "card_bg": "#252526",
        "input_bg": "#3C3C3C",
        "highlight": "#0078D7",
        "tab_hover": "#3A3A3A"
    }
}

def _asset_path(filename: str) -> str:
    """Resolve o caminho de um asset (logo, ícone) em qualquer modo.

    No código-fonte, os assets ficam em client/assets/. Num bundle
    PyInstaller --onefile, os módulos Python vivem num arquivo
    compactado (o __file__ não aponta para um arquivo real), então
    procuramos também em sys._MEIPASS — para onde o --add-data cópia.
    Retorna "" se o arquivo não existir em nenhum lugar.
    """
    candidatos = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "assets", filename),
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidatos.append(os.path.join(meipass, "client", "assets", filename))
        candidatos.append(os.path.join(meipass, "assets", filename))
    for path in candidatos:
        if os.path.exists(path):
            return path
    return ""


def _radio_indicator_paths(dark: bool) -> tuple:
    """Gera (ou reaproveita) os PNGs dos indicadores de radio button.

    Desmarcado: apenas o contorno do círculo. Marcado: círculo
    preenchido com um anel interno na cor de fundo — o estilo
    classico de radio. No tema escuro o desenho inverte (branco
    sobre fundo escuro) para manter a visibilidade. Os arquivos
    ficam no diretório temporário e são regerados quando o tema muda.
    """
    import tempfile
    tag = "dark" if dark else "light"
    fg = QColor("#FFFFFF") if dark else QColor("#000000")
    gap = QColor("#2D2D2D") if dark else QColor("#FFFFFF")
    paths = []
    for kind in ("unchecked", "checked"):
        path = os.path.join(
            tempfile.gettempdir(), f"sdc_radio_{tag}_{kind}.png"
        ).replace("\\", "/")
        if not os.path.exists(path):
            pix = QPixmap(36, 36)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if kind == "unchecked":
                pen = QPen(fg, 4)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(4, 4, 28, 28)
            else:
                # bola preenchida
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(fg))
                painter.drawEllipse(2, 2, 32, 32)
                # anel interno na cor de fundo
                pen = QPen(gap, 4)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(9, 9, 18, 18)
                # centro preenchido
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(fg))
                painter.drawEllipse(12, 12, 12, 12)
            painter.end()
            pix.save(path, "PNG")
        paths.append(path)
    return paths[0], paths[1]


# Template QSS centralizado — evita string gigante inline.
# Usa placeholders que serão interpolados pelo tema ativo.
QSS_TEMPLATE = """
QMainWindow {{
    background-color: {window_bg};
    color: {text_color};
}}
QWidget {{
    background-color: {window_bg};
    color: {text_color};
    font-family: "Segoe UI", Arial;
    font-size: 10pt;
}}
QTabWidget::pane {{
    border: 1px solid {border};
    background-color: {window_bg};
}}
QTabBar::tab {{
    background-color: {tab_bg};
    color: {text_color};
    padding: 8px 20px;
    border: 1px solid {border};
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background-color: {window_bg};
    color: {accent};
    border: 1px solid {border};
    border-bottom: 3px solid {accent};
    font-weight: bold;
}}
QTabBar::tab:hover:!selected {{
    background-color: {tab_hover};
}}
QPushButton {{
    background-color: {button_bg};
    color: {button_text};
    border: none;
    padding: 6px 16px;
    border-radius: 3px;
}}
QPushButton:hover {{
    background-color: {accent};
}}
QPushButton:pressed {{
    background-color: {accent_pressed};
}}
QLineEdit, QComboBox, QTextEdit, QPlainTextEdit, QDateEdit, QSpinBox {{
    background-color: {input_bg};
    color: {text_color};
    border: 1px solid {border};
    padding: 4px;
}}
QComboBox QAbstractItemView {{
    background-color: {input_bg};
    color: {text_color};
    border: 1px solid {border};
    selection-background-color: {highlight};
    selection-color: #FFFFFF;
}}
QListWidget {{
    background-color: {grid_bg};
    color: {text_color};
    border: 1px solid {border};
}}
QDateEdit::drop-down, QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QTableWidget {{
    background-color: {grid_bg};
    color: {text_color};
    gridline-color: {border};
    border: 1px solid {border};
}}
QTableWidget::item:selected {{
    background-color: {highlight};
    color: white;
}}
QHeaderView::section {{
    background-color: {grid_header};
    color: {text_color};
    padding: {header_pad};
    border: 1px solid {border};
    font-weight: bold;
}}
QTableWidget::item {{
    padding: {cell_pad};
}}
QStatusBar {{
    background-color: {tab_bg};
    color: {text_color};
    border-top: 1px solid {border};
}}
QMenuBar {{
    background-color: {accent};
    color: #FFFFFF;
    border-bottom: none;
}}
QMenuBar::item {{
    padding: 6px 12px;
    background: transparent;
    color: #FFFFFF;
}}
QMenuBar::item:selected {{
    background-color: {accent_hover};
    border-radius: 3px;
}}
QMenu {{
    background-color: {window_bg};
    color: {text_color};
    border: 1px solid {border};
}}
QMenu::item:selected {{
    background-color: {highlight};
    color: white;
}}
QFrame {{
    background-color: {window_bg};
}}
QLabel {{
    color: {text_color};
}}

/* ---- Elementos que seguem a cor de destaque configurada ----
   Uso: widget.setProperty("accentBtn"/"accentText"/"accentNav"/
   "accentHover", True). Como o QSS é reaplicado a cada mudanca de
   tema ou de cor, os widgets marcados acompanham automaticamente. */
QPushButton[accentBtn="true"] {{
    background-color: {accent};
    color: #FFFFFF;
    border: none;
    border-radius: 4px;
    padding: 6px 12px;
}}
QPushButton[accentBtn="true"]:hover {{
    background-color: {accent_hover};
}}
QPushButton[accentBtn="true"]:disabled {{
    background-color: {accent_disabled};
    color: #F0F0F0;
}}
QPushButton[accentHover="true"]:hover {{
    background-color: {accent};
    color: #FFFFFF;
}}
QLabel[accentText="true"] {{
    color: {accent};
    font-weight: bold;
}}
QListWidget[accentNav="true"]::item {{
    padding: 8px 10px;
    border-radius: 3px;
}}
QListWidget[accentNav="true"]::item:selected {{
    background-color: {accent};
    color: #FFFFFF;
}}

/* ---- Radio buttons: círculo vazio; ao marcar, bola preenchida
   com anel interno na cor de fundo (estilo classico de radio) ---- */
QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    border: none;
    background: transparent;
    image: url("{radio_unchecked}");
}}
QRadioButton::indicator:checked {{
    image: url("{radio_checked}");
}}
"""


class MainWindow(QMainWindow):
    """Janela principal do SDC — Sistema Definitivo de Compras."""
    
    theme_changed = pyqtSignal(str)
    
    def __init__(self):
        super().__init__()
        # Tema salvo nas configurações (padrão: claro)
        try:
            from .ui_config import load_settings
            self.current_theme = load_settings().get("theme", "light")
        except Exception:
            self.current_theme = "light"
        self._init_ui()
        self._apply_theme(self.current_theme)
        self._start_status_timer()

        # Sincroniza fila local ao iniciar, se configurado
        try:
            from .ui_config import load_settings
            if load_settings().get("sync_queue_on_start", False):
                api.start_sync_thread()
        except Exception:
            pass

        # Verificação automática de atualizações (assinadas pelo Publisher)
        try:
            from .updater import UpdateManager
            self._update_manager = UpdateManager(api, self)
            self._update_manager.start()
        except Exception:
            pass
    
    def _init_ui(self):
        """Inicializa componentes da UI."""
        self.setWindowTitle("SDC — Sistema Definitivo de Compras v2.0")
        # Ícone da janela: logo oficial (azul sobre branco)
        icon_path = _asset_path("logo_icon.png")
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))
        self.setMinimumSize(1200, 800)
        # Tamanho inicial ajustado ao validado pelo usuário (~1392x967),
        # centralizado na tela.
        self.resize(1392, 967)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.move(
                avail.x() + (avail.width() - self.width()) // 2,
                avail.y() + (avail.height() - self.height()) // 2,
            )
        
        # Widget central
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Barra de título customizada (opcional)
        self._create_header(layout)
        
        # Abas
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabPosition(QTabWidget.TabPosition.North)
        layout.addWidget(self.tabs)
        
        # Importa e adiciona abas (lazy import para evitar circular)
        self._load_tabs()
        
        # Barra de status
        self._create_status_bar()
        
        # Menu
        self._create_menu()
    
    # Azul-marinho oficial da logo SDC (amostrado do arquivo da logo)
    BRAND_NAVY = "#002D71"

    def _create_header(self, parent_layout):
        """Header compacto: logo oficial + título do sistema.

        Uma única faixa na altura de uma toolbar. O fundo segue a cor
        de destaque configurada (padrão: azul-marinho da identidade
        SDC) e é reaplicado a cada mudanca de tema/cor. A logo tem
        fundo transparente para combinar com qualquer cor.
        """
        self._header = QFrame()
        self._header.setFixedHeight(56)
        row = QHBoxLayout(self._header)
        row.setContentsMargins(14, 6, 14, 6)
        row.setSpacing(12)

        # Logo oficial (branca, fundo transparente)
        logo_path = _asset_path("logo_header.png")
        if logo_path:
            logo = QLabel()
            pix = QPixmap(logo_path).scaledToHeight(
                40, Qt.TransformationMode.SmoothTransformation
            )
            logo.setPixmap(pix)
            logo.setStyleSheet("background: transparent;")
            row.addWidget(logo)

        # Título + subtítulo empilhados, tipografia discreta
        col = QVBoxLayout()
        col.setSpacing(0)
        self._header_title = QLabel("Sistema Definitivo de Compras")
        self._header_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        col.addWidget(self._header_title)
        self._header_subtitle = QLabel("SNF Flopam do Brasil")
        self._header_subtitle.setFont(QFont("Segoe UI", 8))
        col.addWidget(self._header_subtitle)
        row.addLayout(col)

        row.addStretch()

        self._style_header()
        parent_layout.addWidget(self._header)

    def _style_header(self):
        """Pinta o header com a cor de destaque atual."""
        try:
            from .ui_config import get_accent
            accent = get_accent()
        except Exception:
            accent = self.BRAND_NAVY
        self._header.setStyleSheet(f"""
            QFrame {{
                background-color: {accent};
                border: none;
            }}
            QLabel {{
                color: white;
                background: transparent;
            }}
        """)
        self._header_subtitle.setStyleSheet(
            "color: rgba(255, 255, 255, 0.75); background: transparent;"
        )
    
    def _load_tabs(self):
        """Carrega abas do aplicativo."""
        # Aba 1: Consulta
        try:
            from .ui_consulta import ConsultaTab
            self.tab_consulta = ConsultaTab(self)
            self.tabs.addTab(self.tab_consulta, "Consulta de Pedidos")
        except Exception as e:
            self.tabs.addTab(QLabel(f"Erro ao carregar aba Consulta: {e}"), "Consulta")
        
        # Aba 2: Follow-up
        try:
            from .ui_followup import FollowUpTab
            self.tab_followup = FollowUpTab(self)
            self.tabs.addTab(self.tab_followup, "Follow-up")
        except Exception as e:
            self.tabs.addTab(QLabel(f"Erro ao carregar aba Follow-up: {e}"), "Follow-up")
        
        # Aba 3: Configurações (oculta da barra — acesso pelo menu Sistema)
        self._idx_config = -1
        try:
            from .ui_config import ConfigTab
            self.tab_config = ConfigTab(self)
            # Sem esta conexão o preview/salvar do tema não fazia nada
            self.tab_config.theme_changed.connect(self.set_theme)
            self._idx_config = self.tabs.addTab(self.tab_config, "Configurações")
        except Exception as e:
            self._idx_config = self.tabs.addTab(QLabel(f"Erro ao carregar aba Config: {e}"), "Configurações")

        # Aba 4: Admin (oculta da barra — acesso pelo menu Sistema)
        self._idx_admin = -1
        try:
            from .ui_admin import AdminTab
            self.tab_admin = AdminTab(self)
            self._idx_admin = self.tabs.addTab(self.tab_admin, "Admin")
        except Exception:
            pass

        # Esconde Configurações/Admin da barra de abas; continuam
        # acessiveis pelo menu superior (Sistema).
        tab_bar = self.tabs.tabBar()
        if self._idx_config >= 0:
            tab_bar.setTabVisible(self._idx_config, False)
        if self._idx_admin >= 0:
            tab_bar.setTabVisible(self._idx_admin, False)

        # Restaurar última aba aberta (somente abas visiveis —
        # Configurações/Admin ocultas nunca são restauradas).
        from .ui_config import load_settings, save_settings
        s = load_settings()
        if s.get("restore_last_tab", True):
            idx = int(s.get("last_tab_index", 0))
            if 0 <= idx < self.tabs.count() and tab_bar.isTabVisible(idx):
                self.tabs.setCurrentIndex(idx)

        def _save_current_tab(i: int) -> None:
            if not self.tabs.tabBar().isTabVisible(i):
                return
            try:
                cur = load_settings()
                cur["last_tab_index"] = i
                save_settings(cur)
            except Exception:
                pass

        self.tabs.currentChanged.connect(_save_current_tab)
    
    def _create_status_bar(self):
        """Cria barra de status com indicadores."""
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        
        # Indicador online/offline
        self.lbl_status = QLabel("Verificando...")
        self.status_bar.addWidget(self.lbl_status)
        
        # Separador
        self.status_bar.addWidget(QLabel("  |  "))
        
        # Itens pendentes
        self.lbl_pending = QLabel("Fila: 0")
        self.status_bar.addWidget(self.lbl_pending)
        
        # Separador
        self.status_bar.addWidget(QLabel("  |  "))
        
        # Pedidos indexados
        self.lbl_indexed = QLabel("Indexados: 0")
        self.status_bar.addWidget(self.lbl_indexed)
        
        # Separador
        self.status_bar.addWidget(QLabel("  |  "))
        
        # Hora
        self.lbl_time = QLabel("")
        self.status_bar.addPermanentWidget(self.lbl_time)
    
    def _create_menu(self):
        """Cria menu da aplicação."""
        menubar = self.menuBar()
        
        # Menu Arquivo
        file_menu = menubar.addMenu("Arquivo")
        
        act_exit = QAction("Sair", self)
        act_exit.setShortcut("Ctrl+Q")
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)
        
        # Menu Tema
        theme_menu = menubar.addMenu("Tema")
        
        act_light = QAction("Claro", self)
        act_light.triggered.connect(lambda: self.set_theme("light"))
        theme_menu.addAction(act_light)
        
        act_dark = QAction("Escuro", self)
        act_dark.triggered.connect(lambda: self.set_theme("dark"))
        theme_menu.addAction(act_dark)
        
        # Menu Sistema — abas ocultas da barra (Configurações/Admin)
        system_menu = menubar.addMenu("Sistema")

        if getattr(self, "_idx_config", -1) >= 0:
            act_config = QAction("Configurações", self)
            act_config.setShortcut("Ctrl+,")
            act_config.triggered.connect(
                lambda: self.tabs.setCurrentIndex(self._idx_config)
            )
            system_menu.addAction(act_config)

        if getattr(self, "_idx_admin", -1) >= 0:
            act_admin = QAction("Administração", self)
            act_admin.triggered.connect(
                lambda: self.tabs.setCurrentIndex(self._idx_admin)
            )
            system_menu.addAction(act_admin)

        # Menu Ajuda
        help_menu = menubar.addMenu("Ajuda")
        
        act_about = QAction("Sobre", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

        act_feedback = QAction("Feedback", self)
        act_feedback.triggered.connect(self._show_feedback)
        help_menu.addAction(act_feedback)

        act_support = QAction("Contatar Suporte", self)
        act_support.triggered.connect(self._show_support)
        help_menu.addAction(act_support)
    
    def _start_status_timer(self):
        """Inicia timer que atualiza status a cada 3 segundos."""
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self._update_status)
        self.status_timer.start(3000)
        self._update_status()
    
    def _update_status(self):
        """Atualiza indicadores da barra de status."""
        # Online/offline
        online = api.is_online()
        if online:
            self.lbl_status.setText("Servidor: Online")
            self.lbl_status.setStyleSheet(f"color: {THEMES[self.current_theme]['status_online']}; font-weight: bold;")
        else:
            self.lbl_status.setText("Servidor: Offline (modo local)")
            self.lbl_status.setStyleSheet(f"color: {THEMES[self.current_theme]['status_offline']}; font-weight: bold;")
        
        # Fila pendente
        pending = api.get_pending_count()
        self.lbl_pending.setText(f"Fila: {pending}")
        
        # Pedidos indexados
        count = local_db.get_local_count()
        self.lbl_indexed.setText(f"Indexados: {count}")
        
        # Hora
        self.lbl_time.setText(datetime.now().strftime("%H:%M:%S"))
    
    def set_theme(self, theme_name: str):
        """Muda tema da aplicação."""
        self.current_theme = theme_name
        self._apply_theme(theme_name)
        self.theme_changed.emit(theme_name)
    
    def _apply_theme(self, theme_name: str) -> None:
        """Aplica folha de estilo CSS a partir do template centralizado.

        Alem do tema claro/escuro, honra as configurações de
        acessibilidade: densidade das tabelas, alto contraste e
        redução de animações.
        """
        from .ui_config import load_settings

        s = load_settings()
        t = dict(THEMES[theme_name])

        # Cor de destaque configurável (abas, botões, barra superior)
        from .ui_config import adjust_color, DEFAULT_ACCENT
        accent = s.get("accent_color", DEFAULT_ACCENT)
        t["accent"] = accent
        t["accent_hover"] = adjust_color(accent, -0.18)
        t["accent_pressed"] = adjust_color(accent, -0.32)
        t["accent_disabled"] = adjust_color(accent, 0.55)
        t["button_bg"] = accent

        # Indicadores de radio button (imagens geradas por tema)
        t["radio_unchecked"], t["radio_checked"] = _radio_indicator_paths(
            theme_name == "dark"
        )

        # Densidade das tabelas
        if s.get("table_density") == "compact":
            t["cell_pad"] = "1px 4px"
            t["header_pad"] = "3px"
        else:
            t["cell_pad"] = "4px"
            t["header_pad"] = "6px"

        qss = QSS_TEMPLATE.format(**t)

        # Alto contraste: bordas mais grossas e escuras/claras
        if s.get("high_contrast"):
            strong = "#404040" if theme_name == "light" else "#AAAAAA"
            qss += f"""
QTableWidget, QLineEdit, QComboBox, QTextEdit, QPlainTextEdit,
QDateEdit, QSpinBox, QListWidget {{
    border: 2px solid {strong};
}}
QHeaderView::section {{
    border: 1px solid {strong};
}}
"""

        self.setStyleSheet(qss)
        self._apply_animation_setting(bool(s.get("reduce_animations", False)))

        # Barra superior acompanha a cor de destaque
        if hasattr(self, "_header"):
            self._style_header()

    @staticmethod
    def _apply_animation_setting(reduce: bool) -> None:
        """Liga/desliga animações nativas do Qt (menus, combos, tooltips)."""
        effects = [
            name for name in (
                "UI_AnimateMenu", "UI_FadeMenu", "UI_AnimateCombo",
                "UI_AnimateTooltip", "UI_FadeTooltip", "UI_AnimateToolBox",
            )
            if hasattr(Qt.UIEffect, name)
        ]
        for name in effects:
            QApplication.setEffectEnabled(
                getattr(Qt.UIEffect, name), not reduce
            )
    
    def _show_about(self):
        """Mostra dialogo Sobre o Aplicativo."""
        from PyQt6.QtWidgets import QDialog, QDialogButtonBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Sobre o Aplicativo")
        dlg.setMinimumWidth(560)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # Logo oficial no topo do dialogo
        logo_path = _asset_path("logo_full_light.png")
        if logo_path:
            lbl_logo = QLabel()
            pm = QPixmap(logo_path)
            if not pm.isNull():
                lbl_logo.setPixmap(pm.scaledToHeight(
                    72, Qt.TransformationMode.SmoothTransformation
                ))
                lbl_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(lbl_logo)

        lbl_name = QLabel("SDC — Sistema Definitivo de Compras")
        lbl_name.setStyleSheet("font-weight: bold; font-size: 13pt;")
        lbl_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(lbl_name)

        lbl_version = QLabel("Versão Atual: 2.0")
        try:
            from .ui_config import get_accent
            _accent = get_accent()
        except Exception:
            _accent = self.BRAND_NAVY
        lbl_version.setStyleSheet(
            f"color: {_accent}; font-weight: bold; font-size: 11pt;"
        )
        layout.addWidget(lbl_version)

        lbl_desc = QLabel(
            "O SDC centraliza a rotina do setor de Compras em um único "
            "sistema: a aba Consulta de Pedidos permite buscar PCs/POs "
            "por fornecedor, material ou número e copiar as pastas "
            "estruturadas dos pedidos; a aba Follow-up acompanha cada "
            "ordem com status, prazos prometidos, registro de tratativas "
            "e pesquisa de e-mails no Outlook.\n\n"
            "Este software é de uso exclusivo interno da SNF Flopam do "
            "Brasil. É proibida a reprodução ou distribuição não autorizada."
        )
        lbl_desc.setWordWrap(True)
        layout.addWidget(lbl_desc)

        layout.addWidget(QLabel(
            "© 2026 SNF Flopam do Brasil. Todos os direitos reservados."
        ))

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        btns.accepted.connect(dlg.accept)
        layout.addWidget(btns)
        dlg.exec()

    def _show_feedback(self):
        """Abre o popup de feedback (elogio / problema / sugestão)."""
        from .ui_feedback import FeedbackDialog
        FeedbackDialog(self).exec()

    def _show_support(self):
        """Abre o popup de contato com suporte (mensagem direta)."""
        from .ui_feedback import FeedbackDialog
        FeedbackDialog(self, initial_category="suporte").exec()
    
    def closeEvent(self, event):
        """Evento de fechamento da janela."""
        api.stop_sync_thread()
        # Encerra workers em andamento nas abas para não gravarem estado
        # depois do fechamento (origem do bug de follow-up "bugado" ao
        # fechar e reabrir o app).
        for tab in (getattr(self, "tab_followup", None), getattr(self, "tab_consulta", None)):
            if tab is not None and hasattr(tab, "shutdown_workers"):
                try:
                    tab.shutdown_workers()
                except Exception:
                    pass
        event.accept()


def run_app():
    """Ponto de entrada da UI."""
    if not PYQT6_AVAILABLE:
        print("Erro: PyQt6 não instalado. Execute: pip install PyQt6")
        sys.exit(1)
    
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    
    # Inicia thread de sync em background
    api.start_sync_thread()
    
    window = MainWindow()
    window.show()
    
    sys.exit(app.exec())