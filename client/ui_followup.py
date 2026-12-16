# ============================================================
#  client/ui_followup.py
#  Aba Follow-up — Gestão de tratativas de ordens de compra
# ============================================================

import os
import html
import sys
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QComboBox,
    QMessageBox, QGroupBox, QSplitter, QTextEdit, QLineEdit,
    QDateEdit, QFormLayout, QProgressBar, QMenu, QDialog,
    QDialogButtonBox, QPlainTextEdit, QFrame, QListWidget, QListWidgetItem,
    QCalendarWidget, QSpinBox, QSizePolicy, QStyleFactory, QCheckBox
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QThread, QDate
from PyQt6.QtGui import QFont, QBrush, QColor, QPalette, QTextCharFormat

from .api_client import api
from .database import local_db
from .outlook_search import search_inbox, open_email, OutlookUnavailableError


# ============================================================
#  WORKER THREADS
# ============================================================

class FollowUpLoadWorker(QThread):
    """Worker thread para carregar follow-ups sem bloquear UI."""
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, filter_type: str = "Todos"):
        super().__init__()
        self.filter_type = filter_type

    def run(self):
        try:
            results = api.get_followups(self.filter_type)
            self.finished.emit(results)
        except Exception as e:
            self.error.emit(str(e))


class OutlookSearchWorker(QThread):
    """Busca e-mails no Outlook sem bloquear a UI."""
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, query: str, max_results: int = 100, date_from: str = ""):
        super().__init__()
        self.query = query
        self.max_results = max_results
        self.date_from = date_from

    def run(self):
        try:
            results = search_inbox(self.query, max_results=self.max_results, date_from=self.date_from)
            self.finished.emit(results)
        except Exception as e:
            self.error.emit(str(e))


class FollowUpSaveWorker(QThread):
    """Worker thread para salvar tratativa sem bloquear UI."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, pc_number: str, status: str, observation: str,
                 promised_date: str = "", reminder_date: str = ""):
        super().__init__()
        self.pc_number = pc_number
        self.status = status
        self.observation = observation
        self.promised_date = promised_date
        self.reminder_date = reminder_date

    def run(self):
        try:
            result = api.add_followup(
                self.pc_number, self.status, self.observation,
                self.promised_date, self.reminder_date
            )
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class FollowUpHistoryWorker(QThread):
    """Worker thread para carregar histórico de um PC."""
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, pc_number: str):
        super().__init__()
        self.pc_number = pc_number

    def run(self):
        try:
            results = api.get_history(self.pc_number)
            self.finished.emit(results)
        except Exception as e:
            self.error.emit(str(e))


class SyncWorker(QThread):
    """Worker thread para sincronizar com SharePoint."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def run(self):
        try:
            result = api.sync()
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class FollowUpItemsWorker(QThread):
    """Worker thread para carregar itens de um PC sem bloquear UI."""
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, pc_number: str):
        super().__init__()
        self.pc_number = pc_number

    def run(self):
        try:
            items = api.get_followup_items(self.pc_number)
            self.finished.emit(items)
        except Exception as e:
            self.error.emit(str(e))


# ============================================================
#  UTILITÁRIOS
# ============================================================

STATUS_COLORS = {
    "EM ATRASO": "#DC3545",
    "EM ANDAMENTO": "#FFC107",
    "ENTREGA PARCIAL": "#17A2B8",
    "Pendente": "#6C757D",
    "Concluido": "#28A745",
    "Aguardando Fornecedor": "#FD7E14",
    "Cancelado": "#6F42C1",
    # Novos status de follow-up
    "Aguardando nota fiscal": "#0D6EFD",
    "Atualização de prazo": "#FFC107",
    "Antecipação de entrega": "#20C997",
    "Escalonamento": "#DC3545",
    "Encerramento": "#28A745",
    "E-mail Enviado": "#6F42C1",
    "Serviço": "#20C997",
    "Comentário": "#0D6EFD",
}

# Versões suavizadas do Status Excel para o tema escuro:
# (fundo, texto) — mais suaves que as originais, mas saturadas o
# bastante para se destacar sobre o fundo escuro.
STATUS_COLORS_DARK = {
    "EM ATRASO": ("#E35D6A", "#FFFFFF"),
    "EM ANDAMENTO": ("#FFCA2C", "#594300"),
    "ENTREGA PARCIAL": ("#3DD5F3", "#055160"),
}

FU_STATUS_OPTIONS = [
    "Pendente",
    "Serviço",
    "Aguardando nota fiscal",
    "Atualização de prazo",
    "Antecipação de entrega",
    "Escalonamento",
    "Encerramento",
    "E-mail Enviado",
    "Cancelado",
]


def format_date(date_str: str) -> str:
    """Formata data ISO para exibição BR."""
    if not date_str:
        return ""
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return dt.strftime("%d/%m/%Y")
    except Exception:
        return date_str


def days_until(date_str: str) -> Optional[int]:
    """Retorna dias até a data (negativo se passou)."""
    if not date_str:
        return None
    try:
        target = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
        return (target - datetime.now().date()).days
    except Exception:
        return None


def _escape_html(text: str) -> str:
    """Escapa caracteres especiais para uso seguro em HTML.

    Evita injecao de HTML/JS e quebra de layout quando o texto
    do usuário contem <, >, & etc.
    """
    return html.escape(str(text), quote=True)


# ============================================================
#  PALETAS DE CORES DOS CARDS DE HISTÓRICO (light / dark)
# ============================================================

_HISTORY_CARD_PALETTE = {
    "light": {
        "card_bg": "#FFFFFF",
        "card_border": "#DEE2E6",
        "meta_color": "#495057",
        "obs_color": "#495057",
        "date_user_color": "#6C757D",
        "body_bg": "#F8F9FA",
    },
    "dark": {
        "card_bg": "#2D2D2D",
        "card_border": "#495057",
        "meta_color": "#ADB5BD",
        "obs_color": "#CED4DA",
        "date_user_color": "#868E96",
        "body_bg": "#1E1E1E",
    },
}


def _make_meta_icons(color: str = "#6C757D") -> Dict[str, "QPixmap"]:
    """Desenha ícones vetoriais 14x14 para o card de tratativa.

    Retorna pixmaps de calendário (promessa) e relogio (lembrete) com
    fundo transparente — nitidos em qualquer Windows, sem depender de
    fontes de emoji.
    """
    from PyQt6.QtGui import QPixmap, QPainter, QPen

    size = 14
    pen = QPen(QColor(color))
    pen.setWidthF(1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    icons: Dict[str, QPixmap] = {}

    # Calendário: corpo + faixa do topo + dois "aneis"
    cal = QPixmap(size, size)
    cal.fill(Qt.GlobalColor.transparent)
    p = QPainter(cal)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(1, 3, 12, 10, 2, 2)   # corpo
    p.drawLine(1, 6, 13, 6)                  # faixa do topo
    p.drawLine(4, 1, 4, 4)                   # anel esquerdo
    p.drawLine(10, 1, 10, 4)                 # anel direito
    p.end()
    icons["promessa"] = cal

    # Relogio: círculo + ponteiros (horas e minutos)
    clock = QPixmap(size, size)
    clock.fill(Qt.GlobalColor.transparent)
    p = QPainter(clock)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(1, 1, 12, 12)              # mostrador
    p.drawLine(7, 7, 7, 3)                   # ponteiro das horas
    p.drawLine(7, 7, 10, 9)                  # ponteiro dos minutos
    p.end()
    icons["lembrete"] = clock

    return icons


def _history_button_label(entry: Dict[str, Any], index: int = 0) -> str:
    """Rótulo numerado da tratativa para a lista de botões.

    Formato: "N - dd/mm/aa - usuário" (ex.: "1 - 17/08/26 - jsouza").
    O número segue a ordem da lista (1 = mais recente).

    Args:
        entry: Entrada do followup_history.
        index: Posição zero-based na lista (0 vira "1 - ...").
    """
    raw_date = entry.get("created_at", "")
    user = entry.get("user_windows", "") or "?"
    try:
        dt = datetime.strptime(raw_date[:10], "%Y-%m-%d")
        date_str = dt.strftime("%d/%m/%y")
    except Exception:
        date_str = raw_date[:10] or "--/--/--"
    return f"{index + 1} - {date_str} - {user}"


def _build_history_html(
    history: List[Dict[str, Any]],
    theme: str = "light",
) -> str:
    """Constroi HTML completo dos cards de histórico de tratativas.

    Usa tabelas HTML para garantir compatibilidade com o renderizador
    Qt6 (subset HTML4/CSS2, sem suporte a flexbox).

    Args:
        history: Lista de entradas do followup_history.
        theme: "light" ou "dark".

    Returns:
        String HTML pronta para QTextEdit.setHtml().
    """
    palette = _HISTORY_CARD_PALETTE.get(theme, _HISTORY_CARD_PALETTE["light"])
    card_bg = palette["card_bg"]
    card_border = palette["card_border"]
    meta_color = palette["meta_color"]
    obs_color = palette["obs_color"]
    date_user_color = palette["date_user_color"]
    body_bg = palette["body_bg"]

    if not history:
        empty_msg = "Nenhuma tratativa registrada para este PC."
        return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body style="margin:0;padding:8px;background-color:{body_bg};font-family:'Segoe UI',sans-serif;">
  <div style="text-align:center;color:{date_user_color};padding:40px 20px;font-size:14px;">
    {empty_msg}
  </div>
</body></html>"""

    cards_html: List[str] = []
    for entry in history:
        is_comment = (entry.get("entry_type") or "tratativa") == "comentario"
        if is_comment:
            status = "Comentário"
            color = "#0D6EFD"
        else:
            status = _escape_html(entry.get("fu_status", ""))
            color = _escape_html(STATUS_COLORS.get(entry.get("fu_status", ""), "#6C757D"))
        user = _escape_html(entry.get("user_windows", ""))
        created = _escape_html(format_date(entry.get("created_at", "")))
        promised = format_date(entry.get("promised_date", ""))
        reminder = format_date(entry.get("reminder_date", ""))
        obs = _escape_html(entry.get("observation", ""))

        # Linha de metadados (promessa / lembrete) — condicional.
        # Ícones vetoriais embutidos via <img>; as imagens são
        # registradas no QTextDocument antes do setHtml.
        meta_cells: List[str] = []
        if promised:
            meta_cells.append(
                f'<td style="padding-right:16px;color:{meta_color};font-size:12px;">'
                f'<img src="icon://promessa" width="13" height="13" '
                f'style="vertical-align: middle;"> '
                f'<b>Promessa:</b> {_escape_html(promised)}</td>'
            )
        if reminder:
            meta_cells.append(
                f'<td style="color:{meta_color};font-size:12px;">'
                f'<img src="icon://lembrete" width="13" height="13" '
                f'style="vertical-align: middle;"> '
                f'<b>Lembrete:</b> {_escape_html(reminder)}</td>'
            )

        meta_table = ""
        if meta_cells:
            meta_table = (
                f'<table cellpadding="0" cellspacing="0" style="margin-top:6px;margin-bottom:8px;">'
                f'<tr>{"".join(meta_cells)}</tr></table>'
            )

        card = f"""<table width="100%" cellpadding="0" cellspacing="0" style="
            background-color:{card_bg};
            border:1px solid {card_border};
            border-radius:8px;
            margin-bottom:10px;
        ">
          <tr><td style="padding:12px 14px;">
            <table width="100%" cellpadding="0" cellspacing="0">
              <tr>
                <td style="font-weight:600;color:{color};font-size:14px;">
                  {status}
                </td>
                <td align="right" style="color:{date_user_color};font-size:12px;">
                  {created} &bull; {user}
                </td>
              </tr>
            </table>
            {meta_table}
            <table width="100%" cellpadding="0" cellspacing="0">
              <tr>
                <td style="
                    color:{obs_color};
                    font-style:italic;
                    border-left:3px solid {color};
                    padding-left:10px;
                    font-size:13px;
                ">
                  &ldquo;{obs}&rdquo;
                </td>
              </tr>
            </table>
          </td></tr>
        </table>"""
        cards_html.append(card)

    all_cards = "\n".join(cards_html)
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body style="margin:0;padding:8px;background-color:{body_bg};font-family:'Segoe UI',sans-serif;">
{all_cards}
</body></html>"""


# ============================================================
#  CALENDÁRIO CUSTOMIZADO
# ============================================================

# ============================================================
#  CALENDÁRIO CUSTOMIZADO (QPalette - funciona no Windows)
# ============================================================

_NAV_FG = QColor("#FFFFFF")
_DAY_FG = QColor("#FFFFFF")
_WHITE = QColor("#FFFFFF")


def _get_setting(key: str, default):
    """Lê uma configuração do settings.json com fallback seguro."""
    try:
        from .ui_config import load_settings
        return load_settings().get(key, default)
    except Exception:
        return default


def _lighten(hex_color: str, factor: float = 0.4) -> str:
    """Clareia uma cor hex misturando-a com branco (0.0 a 1.0)."""
    c = hex_color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    mix = lambda v: int(v + (255 - v) * factor)
    return f"#{mix(r):02X}{mix(g):02X}{mix(b):02X}"


def _resolve_theme(widget: Optional[QWidget]) -> str:
    """Descobre o tema ativo ("light"/"dark") a partir de um widget.

    Dialogs são filhos da aba Follow-up, que guarda a referência da
    janela principal em `parent_window` (dona do `current_theme`).
    """
    win = getattr(widget, "parent_window", widget)
    return getattr(win, "current_theme", "light")


def _create_styled_calendar(
    parent: Optional[QWidget] = None, theme: str = "light"
) -> QCalendarWidget:
    """Retorna QCalendarWidget estilizado (QSS + QPalette), por tema.

    A barra de navegação do QCalendarWidget é um widget interno com
    objectName "qt_calendar_navigationbar". O estilo nativo do Windows a
    pinta com a cor de acento do sistema (roxa), ignorando QPalette. A
    única forma confiavel de estiliza-la é QSS direcionado por
    objectName, que cria um QStyleSheetStyle só para o calendário e
    desvia a pintura do estilo nativo.

    A linha com os nomes dos dias (seg, ter, ...) NÃO é estilizavel
    via QSS — só via setHeaderTextFormat. Por isso ela é pintada aqui
    em azul (cor de destaque) com texto branco, junto com o formato dos dias de
    fim de semana (que por padrão ficam vermelhos).
    """
    dark = theme == "dark"
    grid_bg = "#2D2D2D" if dark else "#FFFFFF"
    day_fg = "#E0E0E0" if dark else "#000000"
    outside_fg = "#777777" if dark else "#AAAAAA"
    from .ui_config import get_accent, adjust_color
    accent = get_accent()
    day_bg = adjust_color(accent, 0.15)      # dias: tom levemente claro
    day_sel = adjust_color(accent, 0.45)     # seleção: mais claro
    accent_hover = adjust_color(accent, 0.30)
    accent_pressed = adjust_color(accent, -0.20)

    cal = QCalendarWidget(parent)
    # O estilo nativo do Windows ignora o QSS do cabeçalho (cores dos
    # dias da semana); o Fusion respeita o QSS em qualquer plataforma.
    _fusion = QStyleFactory.create("Fusion")
    if _fusion is not None:
        cal.setStyle(_fusion)
        cal.setProperty("sdc_base_style", "fusion")  # marca para testes/diagnóstico
    cal.setGridVisible(False)
    cal.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
    cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)

    p = QPalette()

    # Barra de navegação (azul escuro)
    p.setColor(QPalette.ColorRole.Window, QColor(accent))
    # Grid de dias
    p.setColor(QPalette.ColorRole.Base, QColor(grid_bg))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(grid_bg))

    # Dias do mês (cor de destaque, texto branco)
    p.setColor(QPalette.ColorRole.Button, QColor(day_bg))
    p.setColor(QPalette.ColorRole.ButtonText, _DAY_FG)

    # Seleção (tom claro do destaque, nunca roxo)
    p.setColor(QPalette.ColorRole.Highlight, QColor(day_sel))
    p.setColor(QPalette.ColorRole.HighlightedText, _WHITE)
    p.setColor(QPalette.ColorRole.Link, QColor(day_sel))
    p.setColor(QPalette.ColorRole.LinkVisited, QColor(day_sel))

    # Texto desabilitado (dias fora do mês)
    p.setColor(QPalette.ColorRole.Text, QColor(outside_fg))

    cal.setPalette(p)

    # Texto branco no seletor de ano (QSpinBox interno do calendário).
    for spin in cal.findChildren(QSpinBox):
        spin_palette = spin.palette()
        spin_palette.setColor(QPalette.ColorRole.Text, _NAV_FG)
        spin_palette.setColor(QPalette.ColorRole.ButtonText, _NAV_FG)
        spin.setPalette(spin_palette)

    # Linha dos nomes dos dias (seg, ter, ...): azul com texto branco.
    # Sem isso, o Windows pinta com a cor de acento do sistema (roxa).
    header_fmt = QTextCharFormat()
    header_fmt.setForeground(QColor("#FFFFFF"))
    header_fmt.setBackground(QColor(accent))
    header_fmt.setFontWeight(QFont.Weight.Bold)
    cal.setHeaderTextFormat(header_fmt)

    # Fins de semana IDÊNTICOS aos dias úteis: formato vazio herda
    # tudo do QSS/paleta (cabeçalho azul com texto branco E células
    # com o fundo/texto do grid). Qualquer cor definida aqui valeria
    # tanto para o rótulo do cabeçalho ("sáb/dom") quanto para as
    # células — o formato vazio desacopla os dois.
    for weekend_day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
        cal.setWeekdayTextFormat(weekend_day, QTextCharFormat())

    # QSS completo: a barra de navegação só muda de cor via seletores
    # por objectName — o estilo nativo do Windows ignora QPalette aqui.
    cal.setStyleSheet(f"""
        #qt_calendar_navigationbar {{
            background-color: {accent};
            border: none;
        }}
        QCalendarWidget QToolButton {{
            background-color: {accent};
            color: #FFFFFF;
            border: none;
            padding: 4px 8px;
            font-weight: bold;
        }}
        QCalendarWidget QToolButton:hover {{
            background-color: {accent_hover};
        }}
        QCalendarWidget QToolButton:pressed {{
            background-color: {accent_pressed};
        }}
        QCalendarWidget QToolButton::menu-indicator {{
            image: none;
            width: 0px;
        }}
        QCalendarWidget QSpinBox {{
            background-color: {accent};
            color: #FFFFFF;
            border: none;
            selection-background-color: {accent_hover};
            selection-color: #FFFFFF;
        }}
        QCalendarWidget QSpinBox::up-button,
        QCalendarWidget QSpinBox::down-button {{
            background-color: {accent};
            width: 16px;
        }}
        QCalendarWidget QTableView {{
            background-color: {grid_bg};
            color: {day_fg};
            selection-background-color: {day_sel};
            selection-color: #FFFFFF;
        }}
        QCalendarWidget QTableView::item:selected {{
            background-color: {day_sel};
            color: #FFFFFF;
        }}
        QCalendarWidget QHeaderView::section {{
            background-color: {accent};
            color: #FFFFFF;
            padding: 6px 8px;
            border: none;
            font-weight: bold;
        }}
    """)

    return cal


# ============================================================
#  DIALOG: RESULTADOS DA BUSCA NO OUTLOOK
# ============================================================

class OutlookResultsDialog(QDialog):
    """Lista os e-mails encontrados; duplo clique abre no Outlook.

    Dialog sem moldura com barra de título azul propria (arrastavel) —
    a barra nativa do Windows seguiria a cor de acento do sistema.
    """

    def __init__(self, pc_number: str, results: List[Dict[str, Any]], parent=None):
        super().__init__(parent)
        self.results = results
        self._drag_pos = None
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog
        )
        self.setMinimumSize(720, 400)
        self._pc_number = pc_number
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(8)

        # Barra de título azul customizada
        title_bar = QFrame()
        title_bar.setFixedHeight(34)
        title_bar.setStyleSheet(
            f"QFrame {{ background-color: {_get_setting('accent_color', '#002D71')}; }}"
            "QLabel { color: white; background: transparent; font-weight: bold; padding-left: 10px; }"
        )
        tb_layout = QHBoxLayout(title_bar)
        tb_layout.setContentsMargins(0, 0, 4, 0)
        tb_layout.addWidget(QLabel(f"E-mails encontrados — PC {self._pc_number}"))
        tb_layout.addStretch()
        btn_x = QPushButton("✕")
        btn_x.setFixedSize(30, 26)
        btn_x.setStyleSheet("""
            QPushButton { background: transparent; color: white; border: none; font-weight: bold; }
            QPushButton:hover { background-color: #DC3545; }
        """)
        btn_x.clicked.connect(self.reject)
        tb_layout.addWidget(btn_x)
        layout.addWidget(title_bar)

        # Arrastar a janela pela barra de título
        title_bar.mousePressEvent = self._tb_mouse_press
        title_bar.mouseMoveEvent = self._tb_mouse_move

        body = QVBoxLayout()
        body.setContentsMargins(10, 0, 10, 0)
        body.addWidget(QLabel(
            f"<b>{len(self.results)}</b> e-mail(s) na caixa de entrada. "
            "Duplo clique para abrir no Outlook."
        ))

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Data", "Remetente", "Assunto"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self._open_selected)
        body.addWidget(self.table, 1)

        self.table.setRowCount(len(self.results))
        for row, mail in enumerate(self.results):
            for col, key in enumerate(("received", "sender", "subject")):
                self.table.setItem(row, col, QTableWidgetItem(str(mail.get(key, ""))))

        btn_close = QPushButton("Fechar")
        btn_close.clicked.connect(self.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        body.addLayout(btn_row)

        layout.addLayout(body, 1)

    def _tb_mouse_press(self, event):
        """Início do arrasto pela barra de título."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def _tb_mouse_move(self, event):
        """Arrasto da janela sem moldura."""
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def _open_selected(self, index):
        """Abre o e-mail selecionado no Outlook."""
        row = index.row()
        if not (0 <= row < len(self.results)):
            return
        entry_id = self.results[row].get("entry_id", "")
        try:
            open_email(entry_id)
        except Exception as e:
            QMessageBox.warning(self, "Abrir e-mail", str(e))


# ============================================================
#  DIALOG: NOVA TRATATIVA
# ============================================================

class TratativaDialog(QDialog):
    """Dialog modal para registrar nova tratativa."""

    def __init__(self, pc_number: str, supplier: str = "", parent=None):
        super().__init__(parent)
        self.pc_number = pc_number
        self.supplier = supplier
        self._theme = _resolve_theme(parent)
        self.setWindowTitle(f"Nova Tratativa — PC {pc_number}")
        self.setMinimumWidth(500)
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)

        # Info do PC (cores de acordo com o tema ativo)
        info = QLabel(f"<b>PC:</b> {self.pc_number}  |  <b>Fornecedor:</b> {self.supplier}")
        if self._theme == "dark":
            info.setStyleSheet(
                "padding: 8px; background: #252526; color: #E0E0E0;"
                "border: 1px solid #555555; border-radius: 4px;"
            )
        else:
            info.setStyleSheet(
                "padding: 8px; background: #F0F0F0; border-radius: 4px;"
            )
        layout.addWidget(info)

        # Formulário
        form = QFormLayout()

        self.cmb_status = QComboBox()
        self.cmb_status.addItems(FU_STATUS_OPTIONS)
        self.cmb_status.setCurrentText("Pendente")
        form.addRow("Status:", self.cmb_status)

        self.txt_obs = QPlainTextEdit()
        self.txt_obs.setPlaceholderText("Descreva a tratativa realizada...")
        self.txt_obs.setMaximumBlockCount(20)
        self.txt_obs.setMinimumHeight(80)
        form.addRow("Observação:", self.txt_obs)

        # Data Promessa com checkbox
        promessa_layout = QHBoxLayout()
        self.chk_promessa = QCheckBox("Usar data de promessa")
        self.chk_promessa.setChecked(True)
        self.chk_promessa.stateChanged.connect(self._on_promessa_toggled)
        promessa_layout.addWidget(self.chk_promessa)
        promessa_layout.addStretch()
        form.addRow(promessa_layout)

        self.date_promessa = QDateEdit()
        self.date_promessa.setCalendarPopup(True)
        self.date_promessa.setCalendarWidget(_create_styled_calendar(self, self._theme))
        self.date_promessa.setDate(QDate.currentDate())
        self.date_promessa.setSpecialValueText("Nenhuma")
        self.date_promessa.setMinimumDate(QDate(2000, 1, 1))
        form.addRow("Data Promessa:", self.date_promessa)

        # Data Lembrete com checkbox
        lembrete_layout = QHBoxLayout()
        self.chk_lembrete = QCheckBox("Usar data de lembrete")
        self.chk_lembrete.setChecked(True)
        self.chk_lembrete.stateChanged.connect(self._on_lembrete_toggled)
        lembrete_layout.addWidget(self.chk_lembrete)
        lembrete_layout.addStretch()
        form.addRow(lembrete_layout)

        self.date_lembrete = QDateEdit()
        self.date_lembrete.setCalendarPopup(True)
        self.date_lembrete.setCalendarWidget(_create_styled_calendar(self, self._theme))
        # Lembrete padrão configurável (Configurações > Follow-up)
        reminder_days = int(_get_setting("followup_default_reminder_days", 3))
        self.date_lembrete.setDate(QDate.currentDate().addDays(reminder_days))
        self.date_lembrete.setSpecialValueText("Nenhum")
        form.addRow("Data Lembrete:", self.date_lembrete)

        layout.addLayout(form)

        # Botões
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate_and_accept(self):
        if not self.txt_obs.toPlainText().strip():
            QMessageBox.warning(self, "Validação", "Informe uma observação.")
            return
        self.accept()

    def _on_promessa_toggled(self, state: int):
        """Habilita/desabilita o campo de data de promessa."""
        self.date_promessa.setEnabled(state == Qt.CheckState.Checked.value)

    def _on_lembrete_toggled(self, state: int):
        """Habilita/desabilita o campo de data de lembrete."""
        self.date_lembrete.setEnabled(state == Qt.CheckState.Checked.value)

    def get_data(self) -> Dict[str, str]:
        """Retorna dados coletados do dialog."""
        if self.chk_promessa.isChecked():
            promessa = self.date_promessa.date().toString("yyyy-MM-dd")
            if promessa == QDate(2000, 1, 1).toString("yyyy-MM-dd"):
                promessa = ""
        else:
            promessa = ""

        if self.chk_lembrete.isChecked():
            lembrete = self.date_lembrete.date().toString("yyyy-MM-dd")
            if lembrete == QDate(2000, 1, 1).toString("yyyy-MM-dd"):
                lembrete = ""
        else:
            lembrete = ""

        return {
            "status": self.cmb_status.currentText(),
            "observation": self.txt_obs.toPlainText().strip(),
            "promised_date": promessa,
            "reminder_date": lembrete,
        }


# ============================================================
#  ABA FOLLOW-UP
# ============================================================

class FollowUpTab(QWidget):
    """Aba de follow-up de ordens de compra."""

    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.current_results: List[Dict[str, Any]] = []
        self.selected_pc = ""
        self._items_worker: Optional[FollowUpItemsWorker] = None
        self._is_saving: bool = False
        self._current_history: List[Dict[str, Any]] = []
        self._init_ui()
        self._start_auto_refresh()
        # Re-renderiza histórico quando o tema mudar
        if hasattr(parent_window, "theme_changed"):
            parent_window.theme_changed.connect(self._on_theme_changed)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(15, 15, 15, 15)

        # ========================================================
        #  BARRA DE FERRAMENTAS
        # ========================================================
        toolbar = QHBoxLayout()

        toolbar.addWidget(QLabel("<b>Filtro:</b>"))

        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(["Todos", "EM ANDAMENTO", "ENTREGA PARCIAL", "EM ATRASO"])
        # Filtro inicial configurável (Configurações > Follow-up)
        initial = str(_get_setting("followup_initial_filter", "Todos"))
        if initial in ["Todos", "EM ANDAMENTO", "ENTREGA PARCIAL", "EM ATRASO"]:
            self.cmb_filter.setCurrentText(initial)
        self.cmb_filter.setMinimumWidth(180)
        self.cmb_filter.currentTextChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.cmb_filter)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Buscar PC, fornecedor, setor...")
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setMinimumWidth(220)
        self.txt_search.setToolTip("Filtra os pedidos exibidos conforme você digita")
        self.txt_search.textChanged.connect(self._apply_text_filter)
        toolbar.addWidget(self.txt_search)

        self.btn_refresh = QPushButton("Atualizar")
        self.btn_refresh.setMinimumWidth(100)
        self.btn_refresh.clicked.connect(self._load_followups)
        toolbar.addWidget(self.btn_refresh)

        self.btn_sync = QPushButton("Sincronizar SharePoint")
        self.btn_sync.setMinimumWidth(150)
        self.btn_sync.setToolTip("Baixa planilha do SharePoint e atualiza follow-ups")
        self.btn_sync.clicked.connect(self._sync_sharepoint)
        toolbar.addWidget(self.btn_sync)

        toolbar.addStretch()

        self.lbl_count = QLabel("0 registros")
        toolbar.addWidget(self.lbl_count)

        layout.addLayout(toolbar)

        # ========================================================
        #  SPLITTER PRINCIPAL: ESQUERDA (histórico+detalhes) | DIREITA (grid)
        # ========================================================
        main_splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- PAINEL ESQUERDO: HISTÓRICO (topo) + DETALHES (baixo) ---
        left_splitter = QSplitter(Qt.Orientation.Vertical)

        # Histórico de tratativas
        history_group = QGroupBox("Histórico de Tratativas")
        history_layout = QVBoxLayout(history_group)
        history_layout.setContentsMargins(8, 12, 8, 8)

        # Lista de tratativas como "botões": cada item mostra
        # "dd/mm/aa - usuário"; clicar exibe a tratativa completa abaixo.
        self.lst_history = QListWidget()
        self.lst_history.setMaximumHeight(110)
        self.lst_history.currentRowChanged.connect(self._on_history_selected)
        history_layout.addWidget(self.lst_history)

        self.txt_history_detail = QTextEdit()
        self.txt_history_detail.setReadOnly(True)
        self.txt_history_detail.setPlaceholderText("Selecione uma tratativa acima...")
        # Altura limitada ao tamanho do card — evita faixa vazia
        # embaixo do conteúdo da tratativa.
        self.txt_history_detail.setMaximumHeight(150)
        history_layout.addWidget(self.txt_history_detail)
        left_splitter.addWidget(history_group)

        # Detalhes do PC + Itens + Botões
        details_group = QGroupBox("Detalhes do PC Selecionado")
        details_layout = QVBoxLayout(details_group)
        details_layout.setContentsMargins(8, 12, 8, 8)

        # Espaço elastico antes do conteúdo: com nenhum PC selecionado
        # (stretch 1 + 1 ao redor) centraliza a mensagem; com PC
        # selecionado os dois ficam em 0 e a lista de itens absorve
        # todo o espaço extra — sem vão embaixo dos botões.
        details_layout.addStretch(1)

        self.lbl_details = QLabel("Selecione um PC para ver detalhes.")
        self.lbl_details.setWordWrap(True)
        self.lbl_details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # Maximum vertical: o texto ocupa só o necessário; sem isso o
        # QLabel estica e empurra os itens do PC para o fundo do painel.
        self.lbl_details.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )
        details_layout.addWidget(self.lbl_details)

        self.lbl_items_header = QLabel("<b>Itens do PC:</b>")
        self.lbl_items_header.setVisible(False)
        details_layout.addWidget(self.lbl_items_header)

        self.lst_items = QListWidget()
        self.lst_items.setVisible(False)
        self.lst_items.setMinimumHeight(56)
        self.lst_items.setStyleSheet("""
            QListWidget {
                background-color: transparent;
                border: 1px solid #CCCCCC;
                border-radius: 4px;
                padding: 4px;
            }
            QListWidget::item {
                padding: 2px 4px;
            }
        """)
        details_layout.addWidget(self.lst_items)

        btn_row = QHBoxLayout()
        self.btn_add_tratativa = QPushButton("+ Nova Tratativa")
        self.btn_add_tratativa.setEnabled(False)
        self.btn_add_tratativa.clicked.connect(self._open_tratativa_dialog)
        btn_row.addWidget(self.btn_add_tratativa)

        self.btn_outlook = QPushButton("Buscar no Outlook")
        self.btn_outlook.setEnabled(False)
        # Cor segue o destaque configurado (regra accentBtn do QSS global)
        self.btn_outlook.setProperty("accentBtn", True)
        self.btn_outlook.clicked.connect(self._search_outlook)
        btn_row.addWidget(self.btn_outlook)
        btn_row.addStretch()
        details_layout.addLayout(btn_row)

        # Stretch final: par do stretch inicial para centralizar o
        # estado vazio. Os fatores são ajustados em _layout_details_state.
        details_layout.addStretch(1)
        self._details_layout = details_layout

        left_splitter.addWidget(details_group)
        # Histórico com espaço suficiente para o card completo ficar
        # visível (estatico, sem corte). Divisor travado: ao redimensionar
        # a janela, só o painel de detalhes cresce.
        left_splitter.setSizes([250, 350])
        left_splitter.setStretchFactor(0, 0)
        left_splitter.setStretchFactor(1, 1)
        left_splitter.setChildrenCollapsible(False)
        left_splitter.handle(1).setEnabled(False)
        main_splitter.addWidget(left_splitter)

        # --- GRID DE FOLLOW-UPS (DIREITA) ---
        self.grid = QTableWidget()
        self.grid.setColumnCount(6)
        self.grid.setHorizontalHeaderLabels([
            "PC", "Fornecedor", "Setor", "Data PC", "Status Excel",
            "Status FU",
        ])
        self.grid.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.grid.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.grid.setStyleSheet(self._grid_header_qss())
        self.grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.grid.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.verticalHeader().setVisible(False)
        self.grid.customContextMenuRequested.connect(self._show_context_menu)
        self.grid.itemSelectionChanged.connect(self._on_selection_changed)
        self.grid.doubleClicked.connect(self._on_double_click)
        self.grid.setSortingEnabled(True)
        main_splitter.addWidget(self.grid)

        main_splitter.setSizes([450, 750])
        # QSplitter herda sizePolicy Preferred de QFrame: sem Expanding
        # vertical ele fica com a altura do sizeHint (~330px) e a aba só
        # se realinhava após uma invalidacao de layout (ex.: selecionar
        # um PC). Com Expanding + stretch, preenche a página desde o show.
        main_splitter.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout.addWidget(main_splitter, 1)

        # ========================================================
        #  BARRA DE PROGRESSO E STATUS
        # ========================================================
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.lbl_status = QLabel("Pronto.")
        layout.addWidget(self.lbl_status)

        # Cores das caixas (histórico, detalhes, itens) conforme o tema
        self._apply_history_styles(
            getattr(self.parent_window, "current_theme", "light")
        )

        # Carregamento inicial
        self._load_followups()

    # ========================================================
    #  CARREGAMENTO DE DADOS
    # ========================================================

    def _start_auto_refresh(self):
        """Inicia timer de refresh automático a cada 60 segundos."""
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._load_followups)
        self.refresh_timer.start(60000)

    def _load_followups(self):
        """Carrega follow-ups do servidor em thread separada."""
        filter_type = self.cmb_filter.currentText()

        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.lbl_status.setText("Carregando follow-ups...")
        self.btn_refresh.setEnabled(False)
        self.btn_sync.setEnabled(False)

        # Geração de carregamento: evita que o resultado de uma thread
        # antiga sobrescreva dados mais novos (bug de estado ao reabrir
        # ou ao recarregar rápido). A geração viaja no proprio worker e
        # os slots identificam o emissor via sender() — assim a conexão
        # continua filada para a thread da UI e e desfeita
        # automaticamente se a aba for destruida. Mantemos referência
        # aos workers para não serem coletados pelo GC enquanto rodam.
        self._load_gen = getattr(self, "_load_gen", 0) + 1
        worker = FollowUpLoadWorker(filter_type)
        worker.generation = self._load_gen
        self.worker_load = worker
        if not hasattr(self, "_load_workers"):
            self._load_workers = []
        self._load_workers.append(worker)

        worker.finished.connect(self._on_load_finished)
        worker.error.connect(self._on_load_error)
        worker.start()

    def _is_stale_worker(self) -> bool:
        """True se o sinal veio de um carregamento obsoleto.

        Também remove o worker finalizado da lista de referencias.
        """
        worker = self.sender()
        if worker is not None and worker in getattr(self, "_load_workers", []):
            self._load_workers.remove(worker)
        gen = getattr(worker, "generation", None)
        return gen is not None and gen != getattr(self, "_load_gen", 0)

    def shutdown_workers(self):
        """Para o auto-refresh e aguarda workers pendentes terminarem.

        Chamado no fechamento da janela para que nenhuma thread grave
        estado depois do app fechado.
        """
        self._load_gen = getattr(self, "_load_gen", 0) + 1  # invalida resultados pendentes
        timer = getattr(self, "refresh_timer", None)
        if timer is not None:
            timer.stop()
        for worker in list(getattr(self, "_load_workers", [])):
            try:
                worker.wait(2000)
            except Exception:
                pass
        self._load_workers = []
        for attr in ("worker_sync", "worker_tratativa", "worker_outlook"):
            worker = getattr(self, attr, None)
            if worker is not None:
                try:
                    worker.wait(2000)
                except Exception:
                    pass

    def _on_load_finished(self, results: List[Dict[str, Any]]):
        if self._is_stale_worker():
            return  # resultado obsoleto: um carregamento mais novo assumiu
        self.progress.setVisible(False)
        self.btn_refresh.setEnabled(True)
        self.btn_sync.setEnabled(True)
        self.current_results = results

        # Desativa a ordenação durante o preenchimento: com sorting
        # ativo o Qt reordena as linhas a cada setItem e a ordem visual
        # diverge de current_results — a origem dos detalhes/tratativas
        # embaralhados após trocar o filtro.
        self.grid.setSortingEnabled(False)
        self.grid.setRowCount(len(results))
        for i, row in enumerate(results):
            self._fill_grid_row(i, row)
        self.grid.setSortingEnabled(True)

        self.lbl_count.setText(f"{len(results)} registros")
        self.lbl_status.setText(f"Carregado em {datetime.now().strftime('%H:%M:%S')}")
        self._notify_external_updates(results)

        # Reaplica busca textual ativa após recarregar os dados
        if hasattr(self, "txt_search") and self.txt_search.text():
            self._apply_text_filter(self.txt_search.text())

    def _on_load_error(self, error_msg: str):
        if self._is_stale_worker():
            return
        self.progress.setVisible(False)
        self.btn_refresh.setEnabled(True)
        self.btn_sync.setEnabled(True)
        self.lbl_status.setText(f"Erro: {error_msg}")
        QMessageBox.critical(self, "Erro", f"Falha ao carregar follow-ups:\n{error_msg}")

    def _fill_grid_row(self, row_idx: int, data: Dict[str, Any]):
        """Preenche uma linha do grid com dados formatados."""
        pc_number = data.get("pc_number", "")
        supplier = data.get("supplier", "")
        sector = data.get("requested_sector", "")
        pc_date = format_date(data.get("pc_date", ""))
        excel_status = data.get("excel_status", "")
        fu_status = data.get("fu_status", "Pendente")

        items = [
            pc_number, supplier, sector, pc_date, excel_status, fu_status
        ]

        for col, val in enumerate(items):
            item = QTableWidgetItem(str(val))
            item.setData(Qt.ItemDataRole.UserRole, data)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            # Coloração por status — tema claro: cores originais
            # saturadas com texto branco; tema escuro: tons pasteis
            # com texto escuro (contraste sobre fundo claro).
            if col == 4 and excel_status:
                if _resolve_theme(self) == "dark":
                    bg_color, fg_color = STATUS_COLORS_DARK.get(
                        excel_status, ("#E2E3E5", "#383D41")
                    )
                else:
                    bg_color = STATUS_COLORS.get(excel_status, "#6C757D")
                    fg_color = "#FFFFFF"
                item.setBackground(QBrush(QColor(bg_color)))
                item.setForeground(QBrush(QColor(fg_color)))
                item.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            elif col == 5 and fu_status:
                color = STATUS_COLORS.get(fu_status, "#000000")
                item.setForeground(QBrush(QColor(color)))

            self.grid.setItem(row_idx, col, item)

    def _notify_external_updates(self, results: List[Dict[str, Any]]) -> None:
        """Avisa na barra de status se outro usuário mudou um follow-up.

        Sem WebSocket no cliente, a detecção é feita comparando o
        campo last_update de cada PC entre recargas (auto-refresh).
        A primeira carga só monta o snapshot — não notifica.
        """
        if not _get_setting("followup_notify_updates", True):
            self._last_snapshot = {
                r.get("pc_number", ""): r.get("last_update", "") for r in results
            }
            return
        snapshot = {r.get("pc_number", ""): r.get("last_update", "") for r in results}
        previous = getattr(self, "_last_snapshot", {})
        my_user = os.environ.get("USERNAME", "").lower()
        if previous:
            changed = [
                r for r in results
                if r.get("pc_number") in previous
                and previous[r.get("pc_number")] != r.get("last_update", "")
                and (r.get("last_user", "") or "").lower() != my_user
            ]
            if changed:
                pcs = ", ".join(r.get("pc_number", "?") for r in changed[:3])
                extra = f" e mais {len(changed) - 3}" if len(changed) > 3 else ""
                win = getattr(self, "parent_window", None)
                bar = getattr(win, "status_bar", None)
                if bar is not None:
                    bar.showMessage(
                        f"Follow-up(s) atualizado(s) por outro usuário: {pcs}{extra}",
                        10000,
                    )
        self._last_snapshot = snapshot

    # ========================================================
    #  EVENTOS DO GRID
    # ========================================================

    def _on_filter_changed(self, text: str):
        """Disparado quando filtro muda."""
        self._load_followups()

    def _apply_text_filter(self, text: str = ""):
        """Esconde linhas do grid que não contem o texto digitado.

        Busca client-side: percorre todas as celulas da linha e exibe a
        linha se qualquer celula contiver o texto (case-insensitive).
        Linha vazia de filtro exibe tudo.
        """
        needle = text.strip().lower()
        visible = 0
        for row in range(self.grid.rowCount()):
            if not needle:
                match = True
            else:
                match = False
                for col in range(self.grid.columnCount()):
                    item = self.grid.item(row, col)
                    if item and needle in item.text().lower():
                        match = True
                        break
            self.grid.setRowHidden(row, not match)
            if match:
                visible += 1
        total = self.grid.rowCount()
        if needle:
            self.lbl_count.setText(f"{visible} de {total} registros")
        else:
            self.lbl_count.setText(f"{total} registros")

    def _layout_details_state(self, has_selection: bool) -> None:
        """Distribui o espaço do painel de detalhes conforme o estado.

        Sem seleção: stretches das pontas em 1 centralizam a mensagem.
        Com seleção: stretches em 0 e a lista de itens absorve todo o
        espaço extra, sem vão embaixo dos botões.
        """
        layout = self._details_layout
        n = layout.count()
        if has_selection:
            layout.setStretch(0, 0)
            layout.setStretch(n - 1, 0)
            layout.setStretchFactor(self.lst_items, 1)
        else:
            layout.setStretch(0, 1)
            layout.setStretch(n - 1, 1)
            layout.setStretchFactor(self.lst_items, 0)

    def _selected_row_data(self) -> Optional[Dict[str, Any]]:
        """Retorna o dict de dados da linha selecionada no grid.

        Lê da UserRole da primeira celula, nunca do índice da linha:
        com a ordenação ativa, a posição visual difere da posição em
        current_results (causa de detalhes/tratativas embaralhados).
        """
        selected = self.grid.selectedItems()
        if not selected:
            return None
        item = self.grid.item(selected[0].row(), 0)
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else None

    def _on_selection_changed(self):
        """Atualiza painel de detalhes quando linha e selecionada."""
        selected = self.grid.selectedItems()
        if not selected:
            self.selected_pc = ""
            self.lbl_details.setText("Selecione um PC para ver detalhes.")
            self.btn_add_tratativa.setEnabled(False)
            self.btn_outlook.setEnabled(False)
            self.lst_items.clear()
            self.lbl_items_header.setVisible(False)
            self.lst_items.setVisible(False)
            self.lst_history.clear()
            self.txt_history_detail.setPlainText("")
            self._layout_details_state(False)
            return

        data = self._selected_row_data()
        if data is None:
            return

        self.selected_pc = data.get("pc_number", "")
        self._render_details(data)
        self.btn_add_tratativa.setEnabled(True)
        self.btn_outlook.setEnabled(True)
        self._layout_details_state(True)

        # Carrega histórico e itens
        self._load_history(self.selected_pc)
        self._load_items(self.selected_pc)

    def _on_double_click(self, index):
        """Duplo clique abre dialog de tratativa."""
        self._open_tratativa_dialog()

    def _show_context_menu(self, position):
        """Menu de contexto no grid."""
        selected = self.grid.selectedItems()
        if not selected:
            return

        data = self._selected_row_data()
        pc_number = data.get("pc_number", "") if data else ""

        menu = QMenu(self)

        act_tratativa = menu.addAction("Nova Tratativa...")
        act_tratativa.triggered.connect(self._open_tratativa_dialog)

        act_copy = menu.addAction("Copiar PC")
        act_copy.triggered.connect(lambda: self._copy_to_clipboard(pc_number))

        act_refresh = menu.addAction("Atualizar Histórico")
        act_refresh.triggered.connect(lambda: self._load_history(pc_number))

        menu.exec(self.grid.viewport().mapToGlobal(position))

    def _copy_to_clipboard(self, text: str):
        """Cópia texto para clipboard."""
        from PyQt6.QtWidgets import QApplication
        clipboard = QApplication.clipboard()
        clipboard.setText(text)
        self.lbl_status.setText(f"Copiado: {text}")

    # ========================================================
    #  HISTÓRICO
    # ========================================================

    def _history_message_html(self, message: str, color: str = "#6C757D") -> str:
        """HTML simples para estados de carregamento/erro do histórico."""
        theme = getattr(self.parent_window, "current_theme", "light")
        body_bg = _HISTORY_CARD_PALETTE.get(theme, _HISTORY_CARD_PALETTE["light"])["body_bg"]
        return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body style="margin:0;padding:8px;background-color:{body_bg};font-family:'Segoe UI',sans-serif;">
  <div style="text-align:center;color:{color};padding:40px 20px;font-size:14px;">
    {message}
  </div>
</body></html>"""

    def _load_history(self, pc_number: str):
        """Carrega histórico de tratativas do PC."""
        self.lst_history.clear()
        self.txt_history_detail.setHtml(self._history_message_html("Carregando histórico..."))

        self.worker_history = FollowUpHistoryWorker(pc_number)
        self.worker_history.finished.connect(self._on_history_finished)
        self.worker_history.error.connect(self._on_history_error)
        self.worker_history.start()

    def _render_history_detail(self, entries: List[Dict[str, Any]], theme: str) -> None:
        """Renderiza o card de tratativa registrando os ícones no documento.

        QTextDocument resolve <img src="icon://..."> via recursos
        registrados — sem isso a imagem apareceria quebrada.
        """
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QTextDocument

        meta_color = _HISTORY_CARD_PALETTE.get(
            theme, _HISTORY_CARD_PALETTE["light"]
        )["meta_color"]
        doc = self.txt_history_detail.document()
        for name, pix in _make_meta_icons(meta_color).items():
            doc.addResource(
                QTextDocument.ResourceType.ImageResource,
                QUrl(f"icon://{name}"),
                pix,
            )
        self.txt_history_detail.setHtml(_build_history_html(entries, theme))

    def _on_history_finished(self, history: List[Dict[str, Any]]):
        """Preenche a lista de botões e exibe a tratativa mais recente."""
        self._current_history = history

        self.lst_history.clear()
        if not history:
            theme = getattr(self.parent_window, "current_theme", "light")
            self._render_history_detail([], theme)
            return

        for i, entry in enumerate(history):
            item = QListWidgetItem(_history_button_label(entry, i))
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.lst_history.addItem(item)

        # Selecionar a primeira dispara _on_history_selected e exibe o card
        self.lst_history.setCurrentRow(0)

    def _on_history_selected(self, row: int):
        """Exibe o card completo da tratativa clicada na lista."""
        if row < 0 or row >= len(self._current_history):
            return
        theme = getattr(self.parent_window, "current_theme", "light")
        self._render_history_detail([self._current_history[row]], theme)

    def _on_history_error(self, error_msg: str):
        self._current_history = []
        self.lst_history.clear()
        self.txt_history_detail.setHtml(
            self._history_message_html(
                f"<b>Erro ao carregar histórico:</b><br>{_escape_html(error_msg)}",
                color="#DC3545",
            )
        )

    @staticmethod
    def _grid_header_qss() -> str:
        """QSS do cabeçalho do grid com a cor de destaque configurada."""
        accent = _get_setting("accent_color", "#002D71")
        return f"""
            QHeaderView::section {{
                background-color: {accent};
                color: #FFFFFF;
                padding: 6px 8px;
                border: none;
                font-weight: bold;
            }}
        """

    def _apply_history_styles(self, theme_name: str) -> None:
        """Aplica cores das caixas de histórico conforme o tema."""
        if theme_name == "dark":
            list_bg, item_bg, item_fg, border = "#2D2D2D", "#3C3C3C", "#E0E0E0", "#555555"
        else:
            list_bg, item_bg, item_fg, border = "#F8F9FA", "#FFFFFF", "#212529", "#DEE2E6"
        accent = _get_setting("accent_color", "#002D71")
        self.lst_history.setStyleSheet(f"""
            QListWidget {{
                background-color: {list_bg};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 4px;
            }}
            QListWidget::item {{
                background-color: {item_bg};
                color: {item_fg};
                border: 1px solid {border};
                border-radius: 4px;
                padding: 4px 8px;
                margin: 2px 0px;
            }}
            QListWidget::item:selected {{
                background-color: {accent};
                color: #FFFFFF;
                border: 1px solid {accent};
            }}
        """)
        self.txt_history_detail.setStyleSheet(f"""
            QTextEdit {{
                background-color: {list_bg};
                color: {item_fg};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 8px;
            }}
        """)
        self.lst_items.setStyleSheet(f"""
            QListWidget {{
                background-color: transparent;
                color: {item_fg};
                border: 1px solid {border};
                border-radius: 4px;
                padding: 4px;
            }}
            QListWidget::item {{
                padding: 2px 4px;
            }}
        """)

    def _on_theme_changed(self, theme_name: str) -> None:
        """Re-renderiza o histórico quando o usuário troca o tema."""
        self._apply_history_styles(theme_name)
        # Cabeçalho do grid acompanha a cor de destaque configurada
        self.grid.setStyleSheet(self._grid_header_qss())
        # Repinta o grid (cores do Status Excel mudam com o tema)
        self._load_followups()
        row = self.lst_history.currentRow()
        if self._current_history and 0 <= row < len(self._current_history):
            self._render_history_detail([self._current_history[row]], theme_name)
        else:
            # Re-renderiza estado vazio para aplicar nova cor de fundo
            self._render_history_detail([], theme_name)

    # ========================================================
    #  ITENS DO PC (múltiplos itens)
    # ========================================================

    def _load_items(self, pc_number: str) -> None:
        """Inicia worker para carregar itens do PC sem bloquear UI."""
        self.lst_items.clear()
        self.lbl_items_header.setVisible(True)
        self.lst_items.setVisible(True)
        self.lst_items.addItem("Carregando itens...")

        self._items_worker = FollowUpItemsWorker(pc_number)
        self._items_worker.finished.connect(self._on_items_finished)
        self._items_worker.error.connect(self._on_items_error)
        self._items_worker.start()

    def _on_items_finished(self, items: List[str]) -> None:
        """Popula QListWidget com itens do PC."""
        self.lst_items.clear()
        if not items:
            self.lst_items.addItem("Nenhum item encontrado para este PC.")
            return
        for desc in items:
            self.lst_items.addItem(desc)

    def _on_items_error(self, error_msg: str) -> None:
        """Exibe erro no painel de itens."""
        self.lst_items.clear()
        self.lst_items.addItem(f"Erro ao carregar itens: {error_msg}")

    # ========================================================
    #  NOVA TRATATIVA
    # ========================================================

    def _open_tratativa_dialog(self):
        """Abre dialog para registrar nova tratativa."""
        if not self.selected_pc:
            QMessageBox.warning(self, "Aviso", "Selecione um PC primeiro.")
            return

        row_data = self._selected_row_data()
        supplier = row_data.get("supplier", "") if row_data else ""

        dialog = TratativaDialog(self.selected_pc, supplier, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        data = dialog.get_data()

        # Guarda localmente para atualização imediata do painel após salvar
        self._last_tratativa_status = data["status"]
        self._last_tratativa_promised = data["promised_date"]
        self._last_tratativa_reminder = data["reminder_date"]

        # Confirmação
        reply = QMessageBox.question(
            self, "Confirmar",
            f"Registrar tratativa para PC {self.selected_pc}?\n\n"
            f"Status: {data['status']}\n"
            f"Obs: {data['observation'][:100]}{'...' if len(data['observation']) > 100 else ''}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.lbl_status.setText("Salvando tratativa...")
        self.btn_add_tratativa.setEnabled(False)

        self.worker_save = FollowUpSaveWorker(
            self.selected_pc,
            data["status"],
            data["observation"],
            data["promised_date"],
            data["reminder_date"]
        )
        self.worker_save.finished.connect(self._on_save_finished)
        self.worker_save.error.connect(self._on_save_error)
        self.worker_save.start()

    def _on_save_finished(self, result: Dict[str, Any]):
        self.progress.setVisible(False)
        self.btn_add_tratativa.setEnabled(True)

        if result.get("success"):
            self.lbl_status.setText("Tratativa registrada com sucesso.")
            QMessageBox.information(self, "Sucesso", result.get("message", "Tratativa salva."))

            # Atualiza o painel de detalhes localmente com os dados da
            # tratativa recém-salva, sem depender do reload do servidor
            # (evita race condition: o servidor pode ainda não ter
            # persistido quando o worker de load retorna).
            self._refresh_details_from_last_tratativa()

            # Atualiza SOMENTE a linha selecionada no grid com os novos
            # dados — não recarrega o grid inteiro do servidor, o que
            # causaria race condition e sobrescreveria a mudança local.
            self._refresh_grid_row_from_last_tratativa()

            self._load_history(self.selected_pc)
        else:
            self.lbl_status.setText(f"Erro: {result.get('message', 'Erro desconhecido')}")
            QMessageBox.warning(self, "Aviso", result.get("message", "Não foi possível salvar no servidor. A tratativa foi armazenada localmente e sincronizara automaticamente."))

    def _refresh_grid_row_from_last_tratativa(self):
        """Atualiza apenas a linha selecionada do grid com os dados da
        última tratativa salva, sem recarregar tudo do servidor.
        """
        if not self.selected_pc:
            return

        # Encontra a linha do PC selecionado
        for row in range(self.grid.rowCount()):
            item = self.grid.item(row, 0)
            if item and item.text() == self.selected_pc:
                # Atualiza o UserRole data com os novos valores
                data = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(data, dict):
                    last_status = getattr(self, "_last_tratativa_status", "")
                    last_promised = getattr(self, "_last_tratativa_promised", "")
                    last_reminder = getattr(self, "_last_tratativa_reminder", "")

                    if last_status:
                        data["fu_status"] = last_status
                    if last_promised is not None:
                        data["promised_date"] = last_promised
                    if last_reminder is not None:
                        data["reminder_date"] = last_reminder

                    # Re-preenche a linha do grid
                    self._fill_grid_row(row, data)
                break

    def _refresh_details_from_last_tratativa(self):
        """Atualiza o painel de detalhes com os dados da última tratativa salva.

        Chamado em _on_save_finished para refletir imediatamente a mudança
        sem aguardar o round-trip ao servidor.
        """
        row_data = self._selected_row_data()
        if row_data is None:
            return

        # Sobrescreve os campos que a tratativa acabou de mudar
        last_status = getattr(self, "_last_tratativa_status", "")
        last_promised = getattr(self, "_last_tratativa_promised", "")
        last_reminder = getattr(self, "_last_tratativa_reminder", "")

        if last_status:
            row_data["fu_status"] = last_status
        if last_promised is not None:
            row_data["promised_date"] = last_promised
        if last_reminder is not None:
            row_data["reminder_date"] = last_reminder

        # Re-renderiza o painel
        self._render_details(row_data)

    def _render_details(self, data: Dict[str, Any]):
        """Renderiza o painel de detalhes a partir de um dict de dados."""
        pc_number = data.get("pc_number", "")
        supplier = data.get("supplier", "")
        sector = data.get("requested_sector", "")
        pc_date = format_date(data.get("pc_date", ""))
        fu_status = data.get("fu_status", "")

        self.lbl_details.setText(
            f"<b>PC:</b> {pc_number}<br>"
            f"<b>Fornecedor:</b> {supplier}<br>"
            f"<b>Setor:</b> {sector}<br>"
            f"<b>Data PC:</b> {pc_date}<br>"
            f"<b>Status FU:</b> <span style='color:{STATUS_COLORS.get(fu_status, '#000')}'>{fu_status}</span>"
        )

    def _on_save_error(self, error_msg: str):
        self.progress.setVisible(False)
        self.btn_add_tratativa.setEnabled(True)
        self.lbl_status.setText(f"Erro: {error_msg}")
        QMessageBox.critical(self, "Erro", f"Falha ao salvar tratativa:\n{error_msg}")

    def _search_outlook(self):
        """Busca e-mails do PC selecionado no Outlook do usuário.

        Varre a caixa de entrada e itens enviados (assunto e corpo) via
        COM, em thread separada. Quando a Data PC é conhecida, aplica
        filtro de data MAPI para reduzir o escopo da busca.
        """
        if not self.selected_pc:
            return

        # Usa a Data PC como ponto de corte: não faz sentido buscar
        # e-mails antes do pedido existir. Subtrai 15 dias de margem
        # para pegar e-mails trocados logo antes da emissão.
        row_data = self._selected_row_data()
        pc_date = row_data.get("pc_date", "") if row_data else ""
        date_from = ""
        if pc_date:
            try:
                from datetime import datetime, timedelta
                dt = datetime.strptime(pc_date[:10], "%Y-%m-%d") - timedelta(days=15)
                date_from = dt.strftime("%Y-%m-%d")
            except Exception:
                date_from = ""

        self.lbl_status.setText(f"Buscando '{self.selected_pc}' no Outlook...")
        self.btn_outlook.setEnabled(False)

        max_results = int(_get_setting("outlook_max_results", 100))
        self._outlook_worker = OutlookSearchWorker(self.selected_pc, max_results, date_from)
        self._outlook_worker.finished.connect(self._on_outlook_results)
        self._outlook_worker.error.connect(self._on_outlook_error)
        self._outlook_worker.start()

    def _on_outlook_results(self, results: List[Dict[str, Any]]):
        """Exibe dialog com os e-mails encontrados."""
        self.btn_outlook.setEnabled(True)
        self.lbl_status.setText(f"Outlook: {len(results)} e-mail(s) encontrado(s).")

        if not results:
            QMessageBox.information(
                self, "Busca no Outlook",
                f"Nenhum e-mail encontrado para o PC {self.selected_pc}."
            )
            return

        dialog = OutlookResultsDialog(self.selected_pc, results, self)
        dialog.exec()

    def _on_outlook_error(self, error_msg: str):
        """Falha de acesso ao Outlook (não instalado, pywin32 ausente)."""
        self.btn_outlook.setEnabled(True)
        self.lbl_status.setText("Falha na busca do Outlook.")
        QMessageBox.warning(self, "Busca no Outlook", error_msg)

    # ========================================================
    #  SINCRONIZAÇÃO SHAREPOINT
    # ========================================================

    def _sync_sharepoint(self):
        """Sincroniza follow-ups com planilha do SharePoint."""
        reply = QMessageBox.question(
            self, "Sincronizar",
            "Deseja sincronizar os follow-ups com a planilha do SharePoint?\n"
            "Isso pode levar alguns minutos.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.lbl_status.setText("Sincronizando com SharePoint...")
        self.btn_sync.setEnabled(False)
        self.btn_refresh.setEnabled(False)

        self.worker_sync = SyncWorker()
        self.worker_sync.finished.connect(self._on_sync_finished)
        self.worker_sync.error.connect(self._on_sync_error)
        self.worker_sync.start()

    def _on_sync_finished(self, result: Dict[str, Any]):
        self.progress.setVisible(False)
        self.btn_sync.setEnabled(True)
        self.btn_refresh.setEnabled(True)

        if result.get("success"):
            count = result.get("processed_count", 0)
            self.lbl_status.setText(f"Sync OK: {count} registros processados.")
            QMessageBox.information(self, "Sync Concluido",
                f"Sincronização concluida.\n"
                f"Registros processados: {count}\n"
                f"Planilha: {result.get('sheet_used', 'N/A')}")
            self._load_followups()
        else:
            self.lbl_status.setText(f"Sync falhou: {result.get('message', '')}")
            QMessageBox.critical(self, "Sync Falhou", result.get("message", "Erro desconhecido."))

    def _on_sync_error(self, error_msg: str):
        self.progress.setVisible(False)
        self.btn_sync.setEnabled(True)
        self.btn_refresh.setEnabled(True)
        self.lbl_status.setText(f"Erro sync: {error_msg}")
        QMessageBox.critical(self, "Erro", f"Falha na sincronização:\n{error_msg}")