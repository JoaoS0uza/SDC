# ============================================================
#  client/ui_consulta.py
#  Aba Consulta de Pedidos — PyQt6
#  Layout idêntico à versão original v0.04
# ============================================================

import os
import re
import shutil
import subprocess
from datetime import datetime
from typing import List, Dict, Any

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QComboBox, QMessageBox,
    QGroupBox, QProgressBar, QFrame, QCheckBox, QApplication
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QThread
from PyQt6.QtGui import QFont

from .api_client import api


# Pasta padrão de destino para cópias
DEFAULT_DEST_DIR = r"Z:\PURCHASES\001 - PURCHASE ORDERS\App - Consulta de PCs recentes\Resultado"

# Identificador do pedido no início do nome da pasta.
# Ex.: "PC 0261-2025", "PO 2025-0261 RM"
_PEDIDO_RE = re.compile(
    r"^\s*((?:PC|PO)\s*\d{3,}\s*-\s*\d{4}(?:\s*RM)?)",
    re.IGNORECASE,
)


_CHECK_PATH: str = ""


def _checkmark_path() -> str:
    """Gera (uma vez) um PNG de "check" escuro para o QSS do checkbox.

    Ao estilizar QCheckBox::indicator via QSS, o Qt deixa de desenhar
    o tique nativo — e preciso informar uma imagem explicitamente.
    """
    global _CHECK_PATH
    if _CHECK_PATH and os.path.exists(_CHECK_PATH):
        return _CHECK_PATH
    import tempfile
    from PyQt6.QtGui import QPixmap, QPainter, QPen, QColor
    from PyQt6.QtCore import QPointF

    path = os.path.join(tempfile.gettempdir(), "sdc_check.png")
    pix = QPixmap(12, 12)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    pen = QPen(QColor("#333333"), 2.2, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.drawPolyline([QPointF(2.5, 6.5), QPointF(5.0, 9.5), QPointF(9.5, 2.5)])
    painter.end()
    pix.save(path, "PNG")
    _CHECK_PATH = path
    return _CHECK_PATH


def extract_pedido(folder_name: str) -> str:
    """Extrai o identificador do pedido do nome da pasta.

    Tolera separadores "colados" (ex.: "PC 0261-2025- MATERIAL"),
    nos quais um simples split(" - ") falharia.
    """
    if not folder_name:
        return ""
    m = _PEDIDO_RE.match(folder_name)
    if m:
        # Normaliza espaços internos: "PC  0261 - 2025" -> "PC 0261-2025"
        return re.sub(r"\s*-\s*", "-", m.group(1)).strip()
    # Fallback: primeiro segmento antes de um traço separador
    parts = re.split(r"\s+-\s+|\s+-|-\s+", folder_name, maxsplit=1)
    return parts[0].strip() if parts else folder_name.strip()


class SearchWorker(QThread):
    """Worker thread para busca não bloquear UI."""
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, query: str, search_type: str, limit: int = 500):
        super().__init__()
        self.query = query
        self.search_type = search_type
        self.limit = limit

    def run(self):
        try:
            results = api.search(self.query, self.search_type, self.limit)
            self.finished.emit(results)
        except Exception as e:
            self.error.emit(str(e))


def _to_extended_path(path: str) -> str:
    """Prefixo \\\\?\\ para suportar caminhos > 260 chars (MAX_PATH).

    PCs com nomes longos de fornecedor/item estouram o limite do
    Windows na cópia (WinError 3 "caminho não encontrado", mesmo o
    arquivo existindo). No Linux/fora do Windows, retorna o caminho
    original sem alteração.
    """
    if os.name != "nt":
        return path
    if path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        # UNC de rede: \\servidor\share -> \\?\UNC\servidor\share
        return "\\\\?\\UNC\\" + path.lstrip("\\")
    # Os caminhos do app já são absolutos (Z:\..., C:\...)
    return "\\\\?\\" + path


class CopyWorker(QThread):
    """Worker para copiar pastas em background."""
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, src_paths: List[str], dest_dir: str):
        super().__init__()
        self.src_paths = src_paths
        self.dest_dir = dest_dir
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            # Caminho estendido: nomes longos de fornecedor/item
            # estouram o limite de 260 chars do Windows (WinError 3)
            dest_dir = _to_extended_path(self.dest_dir)

            # Limpa o diretório de destino antes de copiar
            if os.path.exists(dest_dir):
                for item in os.listdir(dest_dir):
                    item_path = os.path.join(dest_dir, item)
                    if os.path.isdir(item_path):
                        shutil.rmtree(item_path)
                    else:
                        os.remove(item_path)
            else:
                os.makedirs(dest_dir, exist_ok=True)

            for src in self.src_paths:
                if self._cancelled:
                    self.error.emit("Operação cancelada pelo usuário.")
                    return
                ext_src = _to_extended_path(src)
                if os.path.exists(ext_src):
                    folder_name = os.path.basename(src)
                    dest = os.path.join(dest_dir, folder_name)
                    shutil.copytree(ext_src, dest, dirs_exist_ok=True)

            self.finished.emit(self.dest_dir)
        except Exception as e:
            self.error.emit(str(e))


class ConsultaTab(QWidget):
    """Aba de consulta de pedidos — layout original v0.04."""

    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.current_results: List[Dict[str, Any]] = []
        self._copy_worker = None
        self._all_selected = False
        self._dest_dir = self._load_dest_dir()
        self._theme = getattr(parent_window, "current_theme", "light")
        self._init_ui()
        # Cores dependentes de tema (claro/escuro)
        if hasattr(parent_window, "theme_changed"):
            parent_window.theme_changed.connect(self._on_theme_changed)
        self._apply_theme_styles()

    def _load_dest_dir(self) -> str:
        """Carrega pasta de destino das configurações ou usa padrão."""
        try:
            from .ui_config import load_settings
            saved = load_settings().get("copy_dest_dir", "")
            if saved and os.path.exists(saved):
                return saved
        except Exception:
            pass
        return DEFAULT_DEST_DIR

    @staticmethod
    def _get_setting(key: str, default):
        """Lê uma configuração do settings.json com fallback."""
        try:
            from .ui_config import load_settings
            return load_settings().get(key, default)
        except Exception:
            return default

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(15, 15, 15, 15)

        # ============================================================
        #  BUSCAR PEDIDOS
        # ============================================================
        busca_frame = QFrame()
        busca_layout = QHBoxLayout(busca_frame)
        busca_layout.setSpacing(8)
        busca_layout.setContentsMargins(0, 0, 0, 0)

        busca_layout.addWidget(QLabel("<b>Buscar por:</b>"), alignment=Qt.AlignmentFlag.AlignTop)

        self.cmb_tipo = QComboBox()
        self.cmb_tipo.addItems(["Fornecedor", "Material", "Pedido (PC)"])
        self.cmb_tipo.setMinimumWidth(120)
        self.cmb_tipo.currentIndexChanged.connect(self._on_tipo_changed)
        busca_layout.addWidget(self.cmb_tipo, alignment=Qt.AlignmentFlag.AlignTop)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Digite o termo de busca...")
        self.txt_search.returnPressed.connect(self._do_search)
        busca_layout.addWidget(self.txt_search, stretch=1, alignment=Qt.AlignmentFlag.AlignTop)

        # Coluna de botões a direita: "Buscar | Limpar" em cima e
        # "Selecionar Todos" embaixo, alinhados em grade para que o
        # botão de baixo ocupe exatamente a largura dos dois de cima.
        btns_container = QFrame()
        btns_grid = QGridLayout(btns_container)
        btns_grid.setSpacing(8)
        btns_grid.setHorizontalSpacing(8)
        btns_grid.setVerticalSpacing(6)
        btns_grid.setContentsMargins(0, 0, 0, 0)

        self.btn_buscar = QPushButton("Buscar")
        self.btn_buscar.setMinimumWidth(80)
        self.btn_buscar.clicked.connect(self._do_search)
        btns_grid.addWidget(self.btn_buscar, 0, 0)

        self.btn_limpar = QPushButton("Limpar")
        self.btn_limpar.setMinimumWidth(80)
        self.btn_limpar.clicked.connect(self._clear_search)
        btns_grid.addWidget(self.btn_limpar, 0, 1)

        self.btn_toggle_select = QPushButton("Selecionar Todos")
        self.btn_toggle_select.clicked.connect(self._toggle_select_all)
        btns_grid.addWidget(self.btn_toggle_select, 1, 0, 1, 2)

        busca_layout.addWidget(btns_container, alignment=Qt.AlignmentFlag.AlignTop)

        layout.addWidget(busca_frame)

        # ============================================================
        #  LABEL RESULTADOS + BOTÕES AUXILIARES
        # ============================================================
        result_row = QHBoxLayout()

        self.lbl_results = QLabel("Pedidos Encontrados (Selecione quais deseja copiar):")
        result_row.addWidget(self.lbl_results)

        result_row.addStretch()

        layout.addLayout(result_row)

        # ============================================================
        #  TABELA DE RESULTADOS
        # ============================================================
        self.grid = QTableWidget()
        self.grid.setColumnCount(5)
        self.grid.setHorizontalHeaderLabels(["Fornecedor", "Pedido", "Material", "Ano", "Selecionar"])
        # Larguras: Material absorve o espaço extra (Stretch);
        # Ano e Selecionar fixos e compactos; Fornecedor/Pedido
        # com largura inicial confortável e redimensionaveis.
        header = self.grid.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, 260)
        header.resizeSection(1, 240)
        header.resizeSection(3, 60)
        header.resizeSection(4, 130)
        self.grid.setStyleSheet(self._grid_header_qss())
        self.grid.verticalHeader().setVisible(False)  # REMOVE coluna de numeracao
        self.grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.grid.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.grid.setAlternatingRowColors(False)  # REMOVE cores alternadas estranhas
        self.grid.setShowGrid(True)
        layout.addWidget(self.grid, stretch=1)

        # ============================================================
        #  PAINEL INFERIOR: STATUS + BOTÕES DE AÇÃO
        # ============================================================
        self.bottom_panel = QFrame()
        bottom_layout = QHBoxLayout(self.bottom_panel)
        bottom_layout.setSpacing(10)
        bottom_layout.setContentsMargins(10, 10, 10, 10)

        # Status à esquerda
        status_col = QVBoxLayout()
        self.lbl_status = QLabel("Pronto para buscar.")
        # Cor segue o destaque configurado (regra accentText do QSS global)
        self.lbl_status.setProperty("accentText", True)
        status_col.addWidget(self.lbl_status)

        self.lbl_selected = QLabel("Selecionados: 0 de 0")
        status_col.addWidget(self.lbl_selected)

        bottom_layout.addLayout(status_col)
        bottom_layout.addStretch()

        # Botões à direita
        self.btn_abrir = QPushButton("Abrir Destino")
        self.btn_abrir.setMinimumWidth(100)
        self.btn_abrir.clicked.connect(self._abrir_destino)
        bottom_layout.addWidget(self.btn_abrir)

        self.btn_copiar = QPushButton("Copiar Selecionados")
        self.btn_copiar.setMinimumWidth(130)
        # Cor segue o destaque configurado (regra accentBtn do QSS global)
        self.btn_copiar.setProperty("accentBtn", True)
        self.btn_copiar.clicked.connect(self._copy_selected)
        bottom_layout.addWidget(self.btn_copiar)

        self.btn_cancelar = QPushButton("Cancelar Cópias")
        self.btn_cancelar.setMinimumWidth(110)
        self.btn_cancelar.setEnabled(False)
        self.btn_cancelar.setStyleSheet("""
            QPushButton {
                background-color: #C82333; color: white;
                border: none; padding: 6px 12px;
            }
            QPushButton:hover { background-color: #A71D2A; }
        """)
        self.btn_cancelar.clicked.connect(self._cancel_copy)
        bottom_layout.addWidget(self.btn_cancelar)

        layout.addWidget(self.bottom_panel)

        # ============================================================
        #  BARRA DE PROGRESSO
        # ============================================================
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(True)
        layout.addWidget(self.progress)

    # ============================================================
    #  TIPO DE BUSCA
    # ============================================================
    def _on_tipo_changed(self):
        tipo = self.cmb_tipo.currentText()
        if tipo == "Fornecedor":
            self.txt_search.setPlaceholderText("Digite o nome do fornecedor...")
        elif tipo == "Material":
            self.txt_search.setPlaceholderText("Digite o material...")
        else:
            self.txt_search.setPlaceholderText("Digite o número do PC...")

    # ============================================================
    #  BUSCA
    # ============================================================
    def _do_search(self):
        query = self.txt_search.text().strip()
        if not query:
            QMessageBox.warning(self, "Busca", "Digite um termo para buscar.")
            return

        tipo_texto = self.cmb_tipo.currentText()
        if tipo_texto == "Fornecedor":
            search_type = "supplier"
        elif tipo_texto == "Material":
            search_type = "material"
        else:
            search_type = "order"

        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.lbl_status.setText("Buscando...")
        self.grid.setRowCount(0)
        self.current_results = []

        limit = int(self._get_setting("consulta_search_limit", 500))
        self.worker = SearchWorker(query, search_type, limit=limit)
        self.worker.finished.connect(self._on_search_finished)
        self.worker.error.connect(self._on_search_error)
        self.worker.start()

    def _on_search_finished(self, results: List[Dict[str, Any]]):
        self.progress.setVisible(False)
        self.current_results = results
        self.grid.setRowCount(len(results))

        for i, row in enumerate(results):
            folder = row.get("folder_name", "")
            # Nome da pasta: "PC 0024-2026 - MATERIAL - FORNECEDOR"
            # A coluna Pedido mostra só o identificador, com tratamento
            # para separadores "colados" (ex.: "PC 0261-2025- MATERIAL").
            pedido = extract_pedido(folder)

            for col, text in enumerate([
                row.get("supplier", ""), pedido,
                row.get("material", ""), row.get("year", ""),
            ]):
                item = QTableWidgetItem(text)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                )
                self.grid.setItem(i, col, item)

            # Checkbox maior e centralizado; ao marcar, a linha inteira
            # fica destacada (ver _highlight_row).
            chk_widget = QWidget()
            chk_layout = QHBoxLayout(chk_widget)
            chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            checkbox = QCheckBox()
            # Borda cinza neutra: a borda padrão do Windows e quase
            # branca e some sobre fundo claro. Como o QSS desativa o
            # tique nativo, o estado marcado usa um PNG gerado em
            # runtime (ver _checkmark_path).
            check_img = _checkmark_path().replace("\\", "/")
            from .ui_config import get_accent
            # O caminho do PNG vai entre aspas: sem elas, um nome de
            # usuário do Windows com espaço/acento (ex.: "C:\Users\José
            # Silva\...") quebra o parse do QSS e o checkbox inteiro
            # volta ao estilo nativo — borda quase invisível no claro.
            checkbox.setStyleSheet(
                "QCheckBox::indicator {"
                "  width: 18px; height: 18px;"
                "  border: 1px solid #5A5A5A; border-radius: 3px;"
                "  background-color: #FFFFFF;"
                "}"
                "QCheckBox::indicator:checked {"
                f'  image: url("{check_img}");'
                "}"
                f"QCheckBox::indicator:hover {{ border-color: {get_accent()}; }}"
            )
            checkbox.stateChanged.connect(
                lambda _state, r=i: self._on_checkbox_changed(r)
            )
            chk_layout.addWidget(checkbox)
            self.grid.setCellWidget(i, 4, chk_widget)

        self.lbl_results.setText(f"Pedidos Encontrados (Selecione quais deseja copiar): <b>{len(results)}</b>")
        self.lbl_status.setText(f"Encontrados {len(results)} resultados.")
        self._all_selected = False
        self.btn_toggle_select.setText("Selecionar Todos")
        self._update_selected_count()

    def _on_search_error(self, error_msg: str):
        self.progress.setVisible(False)
        self.lbl_status.setText(f"Erro: {error_msg}")
        QMessageBox.critical(self, "Erro na Busca", error_msg)

    # ============================================================
    #  SELECIONAR / DESELECIONAR TODOS (alterna)
    # ============================================================
    def _toggle_select_all(self):
        if self._all_selected:
            # Desselecionar todos
            for i in range(self.grid.rowCount()):
                widget = self.grid.cellWidget(i, 4)
                if widget:
                    checkbox = widget.findChild(QCheckBox)
                    if checkbox:
                        checkbox.setChecked(False)
            self._all_selected = False
            self.btn_toggle_select.setText("Selecionar Todos")
            self.lbl_status.setText("Todos os itens desselecionados.")
        else:
            # Selecionar todos
            for i in range(self.grid.rowCount()):
                widget = self.grid.cellWidget(i, 4)
                if widget:
                    checkbox = widget.findChild(QCheckBox)
                    if checkbox:
                        checkbox.setChecked(True)
            self._all_selected = True
            self.btn_toggle_select.setText("Desselecionar Todos")
            self.lbl_status.setText("Todos os itens selecionados.")
        self._update_selected_count()

    # ============================================================
    #  CONTADOR DE SELECIONADOS + ESTADO DO BOTÃO
    # ============================================================
    def _on_checkbox_changed(self, row: int = -1):
        """Atualiza contadores e destaca visualmente a linha marcada."""
        if row >= 0:
            widget = self.grid.cellWidget(row, 4)
            checkbox = widget.findChild(QCheckBox) if widget else None
            if checkbox:
                self._highlight_row(row, checkbox.isChecked())
        self._update_selected_count()
        self._update_toggle_button_state()

    # ============================================================
    #  TEMA (claro/escuro)
    # ============================================================

    # Cores de destaque de linha por tema: (fundo, texto)
    _HIGHLIGHT_COLORS = {
        "light": ("#CCE5FF", "#000000"),
        "dark": ("#0F4C81", "#FFFFFF"),
    }

    def _on_theme_changed(self, theme_name: str) -> None:
        """Reaplica cores e redestaca linhas selecionadas."""
        self._theme = theme_name
        self._apply_theme_styles()
        for row in range(self.grid.rowCount()):
            widget = self.grid.cellWidget(row, self.grid.columnCount() - 1)
            checkbox = widget.findChild(QCheckBox) if widget else None
            if checkbox and checkbox.isChecked():
                self._highlight_row(row, True)

    @staticmethod
    def _grid_header_qss() -> str:
        """QSS do cabeçalho do grid com a cor de destaque configurada."""
        from .ui_config import get_accent
        accent = get_accent()
        return f"""
            QHeaderView::section {{
                background-color: {accent};
                color: #FFFFFF;
                padding: 6px 8px;
                border: none;
                font-weight: bold;
            }}
        """

    def _apply_theme_styles(self) -> None:
        """Aplica cores de acordo com o tema ativo."""
        self.grid.setStyleSheet(self._grid_header_qss())
        if self._theme == "dark":
            self.lbl_results.setStyleSheet("font-weight: bold; color: #E0E0E0;")
            self.lbl_selected.setStyleSheet("color: #AAAAAA;")
            self.bottom_panel.setStyleSheet(
                "QFrame { background-color: #252526; border: 1px solid #555555; }"
            )
        else:
            self.lbl_results.setStyleSheet("font-weight: bold; color: #333;")
            self.lbl_selected.setStyleSheet("color: #666;")
            self.bottom_panel.setStyleSheet(
                "QFrame { background-color: #F0F0F0; border: 1px solid #CCCCCC; }"
            )

    def _highlight_row(self, row: int, selected: bool):
        """Pinta a linha inteira quando o checkbox esta marcado.

        Fundo azul + texto em negrito, com cores compativeis com o
        tema ativo — seleção visível de longe, sem depender só do
        checkbox minusculo.
        """
        from PyQt6.QtGui import QBrush, QColor

        hl_bg, hl_fg = self._HIGHLIGHT_COLORS.get(
            self._theme, self._HIGHLIGHT_COLORS["light"]
        )
        bg = QBrush(QColor(hl_bg)) if selected else QBrush()
        fg = QBrush(QColor(hl_fg)) if selected else QBrush()
        for col in range(self.grid.columnCount() - 1):
            item = self.grid.item(row, col)
            if item is None:
                continue
            item.setBackground(bg)
            item.setForeground(fg)
            font = item.font()
            font.setBold(selected)
            item.setFont(font)

        widget = self.grid.cellWidget(row, self.grid.columnCount() - 1)
        if widget is not None:
            widget.setAutoFillBackground(selected)
            widget.setStyleSheet(
                f"background-color: {hl_bg};" if selected else ""
            )

    def _update_selected_count(self):
        total = self.grid.rowCount()
        selected = 0
        for i in range(total):
            widget = self.grid.cellWidget(i, 4)
            if widget:
                checkbox = widget.findChild(QCheckBox)
                if checkbox and checkbox.isChecked():
                    selected += 1
        self.lbl_selected.setText(f"Selecionados: {selected} de {total}")

    def _update_toggle_button_state(self):
        total = self.grid.rowCount()
        selected = 0
        for i in range(total):
            widget = self.grid.cellWidget(i, 4)
            if widget:
                checkbox = widget.findChild(QCheckBox)
                if checkbox and checkbox.isChecked():
                    selected += 1
        if selected > 0:
            self.btn_toggle_select.setText("Desselecionar Todos")
            self._all_selected = True
        else:
            self.btn_toggle_select.setText("Selecionar Todos")
            self._all_selected = False

    # ============================================================
    #  LIMPAR
    # ============================================================
    def _clear_search(self):
        self.txt_search.clear()
        self.grid.setRowCount(0)
        self.current_results = []
        self.lbl_results.setText("Pedidos Encontrados (Selecione quais deseja copiar):")
        self.lbl_status.setText("Pronto para buscar.")
        self.lbl_selected.setText("Selecionados: 0 de 0")
        self._all_selected = False
        self.btn_toggle_select.setText("Selecionar Todos")

    # ============================================================
    #  COPIAR SELECIONADOS
    # ============================================================
    def _get_selected_paths(self) -> List[str]:
        """Retorna lista de caminhos das linhas com checkbox marcado."""
        paths = []
        for i in range(self.grid.rowCount()):
            widget = self.grid.cellWidget(i, 4)
            if widget:
                checkbox = widget.findChild(QCheckBox)
                if checkbox and checkbox.isChecked():
                    if i < len(self.current_results):
                        path = self.current_results[i].get("full_path", "")
                        if path:
                            paths.append(path)
        return paths

    def _copy_selected(self):
        paths = self._get_selected_paths()
        if not paths:
            QMessageBox.warning(self, "Copiar", "Selecione pelo menos um pedido na tabela.")
            return

        # Confirmação antes de copiar (desativavel nas Configurações)
        if self._get_setting("consulta_confirm_before_copy", True):
            count = len(paths)
            item_text = "pedido" if count == 1 else "pedidos"
            reply = QMessageBox.question(
                self,
                "Confirmar Cópia",
                f"Deseja copiar {count} {item_text} para:\n{self._dest_dir}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        # Garante que a pasta de destino existe
        if not os.path.exists(self._dest_dir):
            try:
                os.makedirs(self._dest_dir, exist_ok=True)
            except Exception as e:
                QMessageBox.critical(self, "Erro", f"Não foi possível criar pasta de destino:\n{self._dest_dir}\n\n{e}")
                return

        self.btn_cancelar.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.lbl_status.setText(f"Copiando {len(paths)} pasta(s)...")

        self._copy_worker = CopyWorker(paths, self._dest_dir)
        self._copy_worker.finished.connect(self._on_copy_finished)
        self._copy_worker.error.connect(self._on_copy_error)
        self._copy_worker.start()

    def _on_copy_finished(self, dest_path: str):
        self.progress.setVisible(False)
        self.btn_cancelar.setEnabled(False)
        count = len(self._get_selected_paths())
        item_text = "Pedido copiado" if count == 1 else "Pedidos copiados"
        self.lbl_status.setText(f"{item_text} para: {dest_path}")
        QMessageBox.information(self, "Sucesso", f"{item_text} para:\n{dest_path}")
        if self._get_setting("consulta_copy_sound", False):
            QApplication.beep()
        if self._get_setting("consulta_open_dest_after_copy", False):
            self._abrir_destino()

    def _on_copy_error(self, error_msg: str):
        self.progress.setVisible(False)
        self.btn_cancelar.setEnabled(False)
        self.lbl_status.setText(f"Erro na cópia: {error_msg}")
        QMessageBox.critical(self, "Erro", error_msg)

    def _cancel_copy(self):
        if self._copy_worker and self._copy_worker.isRunning():
            self._copy_worker.cancel()
            self.lbl_status.setText("Cancelando cópia...")
        self.btn_cancelar.setEnabled(False)

    def _abrir_destino(self):
        """Abre a pasta de destino no Explorer."""
        try:
            if not os.path.exists(self._dest_dir):
                os.makedirs(self._dest_dir, exist_ok=True)
            subprocess.Popen(f'explorer "{self._dest_dir}"')
            self.lbl_status.setText("Abrindo pasta de destino...")
        except Exception as e:
            QMessageBox.critical(self, "Erro", str(e))

    def set_dest_dir(self, path: str):
        """Permite alterar a pasta de destino (chamado pela aba Config)."""
        self._dest_dir = path