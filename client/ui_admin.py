# ============================================================
#  client/ui_admin.py
#  Aba Administração — Usuários, reindexação, status do servidor
# ============================================================

import os
from datetime import datetime
from typing import List, Dict, Any

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QMessageBox, QGroupBox, QFormLayout, QComboBox, QProgressBar,
    QPlainTextEdit, QSplitter, QListWidget, QListWidgetItem, QStackedWidget, QScrollArea
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QThread
from PyQt6.QtGui import QFont, QColor, QBrush

from .api_client import api


# ============================================================
#  WORKER THREADS
# ============================================================

class UsersLoadWorker(QThread):
    """Carrega lista de usuários."""
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def run(self):
        try:
            results = api.get_users()
            self.finished.emit(results)
        except Exception as e:
            self.error.emit(str(e))


class AddAdminWorker(QThread):
    """Promove usuário a admin."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, windows_user: str):
        super().__init__()
        self.windows_user = windows_user

    def run(self):
        try:
            result = api.add_admin(self.windows_user)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class ReindexWorker(QThread):
    """Solicita reindexação (completa ou por ano)."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, years: List[str] = None):
        super().__init__()
        self.years = years

    def run(self):
        try:
            result = api.reindex(years=self.years)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class PortalUsersLoadWorker(QThread):
    """Carrega acessos ao portal + setores disponiveis (admin)."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def run(self):
        try:
            users = api.portal_users_list().get("users", [])
            sectors = api.portal_sectors().get("sectors", [])
            self.finished.emit({"users": users, "sectors": sectors})
        except Exception as e:
            self.error.emit(str(e))


class PortalUsersSaveWorker(QThread):
    """Cadastra/atualiza acesso ao portal (admin)."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, username: str, role: str, sectors: str):
        super().__init__()
        self.username = username
        self.role = role
        self.sectors = sectors

    def run(self):
        try:
            self.finished.emit(api.portal_users_upsert(
                self.username, self.role, self.sectors))
        except Exception as e:
            self.error.emit(str(e))


class PortalUsersRemoveWorker(QThread):
    """Remove acesso ao portal (admin)."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, username: str):
        super().__init__()
        self.username = username

    def run(self):
        try:
            self.finished.emit(api.portal_users_remove(self.username))
        except Exception as e:
            self.error.emit(str(e))


class PasswordStatusWorker(QThread):
    """Verifica se a senha de admin já foi definida."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def run(self):
        try:
            self.finished.emit(api.admin_password_status())
        except Exception as e:
            self.error.emit(str(e))


class SetPasswordWorker(QThread):
    """Define ou troca a senha de admin."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, current_password: str, new_password: str):
        super().__init__()
        self.current_password = current_password
        self.new_password = new_password

    def run(self):
        try:
            self.finished.emit(
                api.set_admin_password(self.current_password, self.new_password)
            )
        except Exception as e:
            self.error.emit(str(e))


class DeleteFollowupsWorker(QThread):
    """Apaga follow-ups (um PC ou todos) com senha de admin."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, password: str, pc_number: str = ""):
        super().__init__()
        self.password = password
        self.pc_number = pc_number

    def run(self):
        try:
            self.finished.emit(api.delete_followups(self.password, self.pc_number))
        except Exception as e:
            self.error.emit(str(e))


class HealthCheckWorker(QThread):
    """Verifica status do servidor."""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def run(self):
        try:
            result = api._make_request("/api/health", timeout=5)
            self.finished.emit(result or {})
        except Exception as e:
            self.error.emit(str(e))


# ============================================================
#  ABA ADMIN
# ============================================================

class AdminTab(QWidget):
    """Aba de administração — restrita a usuários admin."""

    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.is_admin = False
        self._init_ui()
        self._check_admin_access()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(15, 15, 15, 15)

        # Banner de acesso
        self.lbl_access = QLabel("Verificando permissões...")
        self.lbl_access.setStyleSheet("padding: 10px; border-radius: 4px; font-weight: bold;")
        layout.addWidget(self.lbl_access)

        # Navegação estilo "Opções do Excel": lista de categorias a
        # esquerda + painel de conteúdo a direita (QStackedWidget).
        self.body_widget = QWidget()
        body = QHBoxLayout(self.body_widget)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)

        self.nav_list = QListWidget()
        self.nav_list.setFixedWidth(200)
        # Seleção e cores vem do QSS global (regra accentNav), que segue
        # a cor de destaque configurada e o tema claro/escuro.
        self.nav_list.setProperty("accentNav", True)

        self.pages = QStackedWidget()

        # --- PÁGINA USUÁRIOS ---
        self.tab_users = QWidget()
        self._init_users_tab()

        # --- PÁGINA SERVIDOR ---
        self.tab_server = QWidget()
        self._init_server_tab()

        # --- PÁGINA SEGURANÇA (senha de admin) ---
        self.tab_security = QWidget()
        self._init_security_tab()

        # --- PÁGINA MANUTENÇÃO (reindex, cache, exclusão) ---
        self.tab_maintenance = QWidget()
        self._init_maintenance_tab()

        # --- PÁGINA LOGS ---
        self.tab_logs = QWidget()
        self._init_logs_tab()

        # --- PÁGINA PORTAL (acessos por setor) ---
        self.tab_portal = QWidget()
        self._init_portal_tab()

        for titulo, widget in (
            ("Usuários", self.tab_users),
            ("Portal", self.tab_portal),
            ("Servidor", self.tab_server),
            ("Segurança", self.tab_security),
            ("Manutenção", self.tab_maintenance),
            ("Logs", self.tab_logs),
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
        layout.addWidget(self.body_widget, 1)

        self.body_widget.setEnabled(False)

        # Status
        self.lbl_status = QLabel("Pronto.")
        layout.addWidget(self.lbl_status)

    # ========================================================
    #  VERIFICAÇÃO DE ACESSO
    # ========================================================

    def _check_admin_access(self, load_data: bool = True):
        """Verifica se usuário logado tem role admin."""
        try:
            me = api._make_request("/api/user/me", timeout=5)
            if me and me.get("role") == "admin":
                self.is_admin = True
                self.lbl_access.setText("Acesso Administrativo: CONCEDIDO")
                self.lbl_access.setStyleSheet(
                    "padding: 10px; border-radius: 4px; font-weight: bold; "
                    "background-color: #D4EDDA; color: #155724;"
                )
                self.body_widget.setEnabled(True)
                if load_data:
                    self._load_users()
                self._refresh_server_status()
                self._refresh_password_status()
                self._refresh_cache_info()
            else:
                self.is_admin = False
                role = me.get("role", "user") if me else "desconhecido"
                self.lbl_access.setText(
                    f"Acesso Administrativo: NEGADO  (Role atual: {role})"
                )
                self.lbl_access.setStyleSheet(
                    "padding: 10px; border-radius: 4px; font-weight: bold; "
                    "background-color: #F8D7DA; color: #721C24;"
                )
                self.body_widget.setEnabled(False)
        except Exception as e:
            self.is_admin = False
            self.lbl_access.setText(f"Erro ao verificar permissões: {str(e)}")
            self.lbl_access.setStyleSheet(
                "padding: 10px; border-radius: 4px; font-weight: bold; "
                "background-color: #FFF3CD; color: #856404;"
            )
            self.body_widget.setEnabled(False)

    # ========================================================
    #  ABA USUÁRIOS
    # ========================================================

    def _init_users_tab(self):
        layout = QVBoxLayout(self.tab_users)
        layout.setContentsMargins(15, 15, 15, 15)

        # Grid de usuários
        self.grid_users = QTableWidget()
        self.grid_users.setColumnCount(4)
        self.grid_users.setHorizontalHeaderLabels(["Usuário Windows", "Role", "Criado em", "Ações"])
        self.grid_users.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.grid_users.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.grid_users.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.grid_users.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.grid_users.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.grid_users)

        # Adicionar usuário
        add_group = QGroupBox("Adicionar / Promover Usuário")
        add_layout = QHBoxLayout(add_group)

        add_layout.addWidget(QLabel("Usuário Windows:"))
        self.txt_new_user = QLineEdit()
        self.txt_new_user.setPlaceholderText("ex: tmoreira")
        self.txt_new_user.setMinimumWidth(200)
        add_layout.addWidget(self.txt_new_user)

        self.cmb_new_role = QComboBox()
        self.cmb_new_role.addItems(["admin", "user"])
        add_layout.addWidget(self.cmb_new_role)

        self.btn_add_user = QPushButton("Adicionar / Promover")
        self.btn_add_user.clicked.connect(self._add_user)
        add_layout.addWidget(self.btn_add_user)

        add_layout.addStretch()
        layout.addWidget(add_group)

        # Botão refresh
        btn_refresh = QPushButton("Atualizar Lista")
        btn_refresh.clicked.connect(self._refresh_admin)
        layout.addWidget(btn_refresh)

    def _refresh_admin(self):
        """Reverifica acesso admin e recarrega lista de usuários."""
        self._check_admin_access(load_data=False)
        if self.is_admin:
            self._load_users()

    def _load_users(self):
        """Carrega lista de usuários do servidor."""
        self.lbl_status.setText("Carregando usuários...")
        self.grid_users.setRowCount(0)

        self.worker_users = UsersLoadWorker()
        self.worker_users.finished.connect(self._on_users_loaded)
        self.worker_users.error.connect(self._on_users_error)
        self.worker_users.start()

    def _on_users_loaded(self, users: List[Dict[str, Any]]):
        self.grid_users.setRowCount(len(users))
        for i, user in enumerate(users):
            self.grid_users.setItem(i, 0, QTableWidgetItem(user.get("windows_user", "")))
            role_item = QTableWidgetItem(user.get("role", "user"))
            if user.get("role") == "admin":
                role_item.setForeground(QBrush(QColor("#DC3545")))
                role_item.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            self.grid_users.setItem(i, 1, role_item)
            self.grid_users.setItem(i, 2, QTableWidgetItem((user.get("created_at") or "")[:10]))
            self.grid_users.setItem(i, 3, QTableWidgetItem("—"))
        self.lbl_status.setText(f"{len(users)} usuários carregados.")

    def _on_users_error(self, error_msg: str):
        self.lbl_status.setText(f"Erro: {error_msg}")
        QMessageBox.critical(self, "Erro", f"Falha ao carregar usuários:\n{error_msg}")

    def _add_user(self):
        """Adiciona ou promove usuário."""
        username = self.txt_new_user.text().strip().lower()
        if not username:
            QMessageBox.warning(self, "Validação", "Informe o nome de usuário Windows.")
            return

        role = self.cmb_new_role.currentText()
        action = "promover a admin" if role == "admin" else "cadastrar como user"

        reply = QMessageBox.question(
            self, "Confirmar",
            f"Deseja {action} o usuário '{username}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.lbl_status.setText(f"Processando usuário {username}...")
        self.btn_add_user.setEnabled(False)

        self.worker_add = AddAdminWorker(username)
        self.worker_add.finished.connect(self._on_add_user_finished)
        self.worker_add.error.connect(self._on_add_user_error)
        self.worker_add.start()

    def _on_add_user_finished(self, result: Dict[str, Any]):
        self.btn_add_user.setEnabled(True)
        if result.get("success"):
            self.lbl_status.setText(result.get("message", "OK"))
            QMessageBox.information(self, "Sucesso", result.get("message", "Usuário atualizado."))
            self.txt_new_user.clear()
            self._load_users()
        else:
            self.lbl_status.setText(f"Erro: {result.get('message', '')}")
            QMessageBox.critical(self, "Erro", result.get("message", "Falha desconhecida."))

    def _on_add_user_error(self, error_msg: str):
        self.btn_add_user.setEnabled(True)
        self.lbl_status.setText(f"Erro: {error_msg}")
        QMessageBox.critical(self, "Erro", f"Falha ao adicionar usuário:\n{error_msg}")

    # ========================================================
    #  ABA SERVIDOR
    # ========================================================

    def _init_portal_tab(self):
        """Portal de tratativas — acessos por setor (Etapa 4)."""
        layout = QVBoxLayout(self.tab_portal)
        layout.setContentsMargins(15, 15, 15, 15)

        lbl = QLabel(
            "Usuários que acessam o portal web por setor. O setor "
            "'compras' enxerga todos os pedidos; os demais veem apenas "
            "os pedidos do(s) setor(es) cadastrado(s).")
        lbl.setWordWrap(True)
        layout.addWidget(lbl)

        self.grid_portal = QTableWidget()
        self.grid_portal.setColumnCount(3)
        self.grid_portal.setHorizontalHeaderLabels(
            ["Usuário Windows", "Papel", "Setores"])
        self.grid_portal.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch)
        self.grid_portal.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch)
        self.grid_portal.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.grid_portal)

        form = QHBoxLayout()
        form.addWidget(QLabel("Usuário:"))
        self.txt_portal_user = QLineEdit()
        self.txt_portal_user.setPlaceholderText("ex: jsouza")
        self.txt_portal_user.setMinimumWidth(150)
        form.addWidget(self.txt_portal_user)

        form.addWidget(QLabel("Papel:"))
        self.cmb_portal_role = QComboBox()
        self.cmb_portal_role.addItems(["usuario", "almoxarifado", "admin"])
        form.addWidget(self.cmb_portal_role)

        form.addWidget(QLabel("Setor:"))
        self.cmb_portal_setores = QComboBox()
        self.cmb_portal_setores.setFixedWidth(190)
        self.cmb_portal_setores.setToolTip(
            "Setores vindos do follow-up — 'compras' enxerga todos os pedidos")
        form.addWidget(self.cmb_portal_setores)

        self.btn_portal_save = QPushButton("Salvar acesso")
        self.btn_portal_save.clicked.connect(self._portal_save_access)
        form.addWidget(self.btn_portal_save)

        self.btn_portal_remove = QPushButton("Remover selecionado")
        self.btn_portal_remove.clicked.connect(self._portal_remove_access)
        form.addWidget(self.btn_portal_remove)

        self.btn_portal_reload = QPushButton("Atualizar lista")
        self.btn_portal_reload.clicked.connect(self._load_portal_users)
        form.addWidget(self.btn_portal_reload)

        layout.addLayout(form)

        # carrega acessos + setores ao abrir a aba
        self._load_portal_users()

        # clicar num usuario da grade preenche o formulario
        self.grid_portal.currentCellChanged.connect(
            self._portal_preencher_form)

    def _load_portal_users(self):
        """Carrega a lista de acessos do portal (worker + sinais)."""
        self.btn_portal_reload.setEnabled(False)
        self.worker_portal = PortalUsersLoadWorker()
        self.worker_portal.finished.connect(self._on_portal_users_loaded)
        self.worker_portal.error.connect(self._on_portal_users_error)
        self.worker_portal.start()

    def _on_portal_users_loaded(self, dados: Dict[str, Any]):
        self.btn_portal_reload.setEnabled(True)
        users = dados.get("users", [])
        self.grid_portal.setRowCount(len(users))
        for row, u in enumerate(users):
            self.grid_portal.setItem(
                row, 0, QTableWidgetItem(u["username"]))
            self.grid_portal.setItem(
                row, 1, QTableWidgetItem(u["role"]))
            self.grid_portal.setItem(
                row, 2, QTableWidgetItem(", ".join(u["sectors"])))
        self._portal_users_cache = {u["username"]: u for u in users}
        # repopula o dropdown de setores (sempre fresca do servidor)
        self.cmb_portal_setores.clear()
        self.cmb_portal_setores.addItems(dados.get("sectors", []))

    @staticmethod
    def _norm_setor(nome: str) -> str:
        import unicodedata
        n = unicodedata.normalize("NFKD", nome or "")
        n = "".join(c for c in n if not unicodedata.combining(c))
        return " ".join(n.split()).strip().lower()

    def _portal_preencher_form(self, row: int, _col: int):
        """Clicar num usuario da grade preenche formulario e checks."""
        if row < 0 or not hasattr(self, "_portal_users_cache"):
            return
        username = self.grid_portal.item(row, 0).text()
        u = self._portal_users_cache.get(username)
        if u is None:
            return
        self.txt_portal_user.setText(u["username"])
        idx = self.cmb_portal_role.findText(u["role"])
        if idx >= 0:
            self.cmb_portal_role.setCurrentIndex(idx)
        # combo nao editavel: seleciona o primeiro setor cadastrado
        # que exista na lista (cadastros antigos com varios setores
        # mostram o primeiro)
        self.cmb_portal_setores.setCurrentIndex(-1)
        for s in u["sectors"]:
            idx = self.cmb_portal_setores.findText(s)
            if idx >= 0:
                self.cmb_portal_setores.setCurrentIndex(idx)
                break

    def _portal_setores_marcados(self) -> str:
        return self.cmb_portal_setores.currentText().strip()

    def _on_portal_users_error(self, msg: str):
        self.btn_portal_reload.setEnabled(True)
        QMessageBox.warning(
            self, "Portal", f"Erro ao carregar acessos: {msg}")

    def _portal_save_access(self):
        username = self.txt_portal_user.text().strip()
        sectors = self._portal_setores_marcados()
        if not username or not sectors:
            QMessageBox.warning(
                self, "Portal",
                "Informe o usuário e marque ao menos um setor.")
            return
        role = self.cmb_portal_role.currentText()
        self.btn_portal_save.setEnabled(False)
        self.worker_portal_save = PortalUsersSaveWorker(
            username, role, sectors)
        self.worker_portal_save.finished.connect(self._on_portal_saved)
        self.worker_portal_save.error.connect(self._on_portal_save_error)
        self.worker_portal_save.start()

    def _on_portal_saved(self, result: Dict[str, Any]):
        self.btn_portal_save.setEnabled(True)
        if result.get("success"):
            QMessageBox.information(
                self, "Portal", result.get("message", "Salvo."))
            self._load_portal_users()
        else:
            QMessageBox.warning(
                self, "Portal", result.get("message", "Erro."))

    def _on_portal_save_error(self, msg: str):
        self.btn_portal_save.setEnabled(True)
        QMessageBox.warning(self, "Portal", f"Erro: {msg}")

    def _portal_remove_access(self):
        row = self.grid_portal.currentRow()
        if row < 0:
            QMessageBox.information(
                self, "Portal", "Selecione um usuário na lista.")
            return
        username = self.grid_portal.item(row, 0).text()
        reply = QMessageBox.question(
            self, "Portal", f"Remover o acesso de '{username}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.worker_portal_del = PortalUsersRemoveWorker(username)
        self.worker_portal_del.finished.connect(self._on_portal_saved)
        self.worker_portal_del.error.connect(self._on_portal_save_error)
        self.worker_portal_del.start()

    def _init_server_tab(self):
        layout = QVBoxLayout(self.tab_server)
        layout.setContentsMargins(15, 15, 15, 15)

        # Status
        status_group = QGroupBox("Status do Servidor")
        status_layout = QFormLayout(status_group)

        self.lbl_srv_status = QLabel("—")
        status_layout.addRow("Status:", self.lbl_srv_status)

        self.lbl_srv_version = QLabel("—")
        status_layout.addRow("Versão:", self.lbl_srv_version)

        self.lbl_srv_db = QLabel("—")
        status_layout.addRow("Banco:", self.lbl_srv_db)

        self.lbl_srv_orders = QLabel("—")
        status_layout.addRow("Pedidos Indexados:", self.lbl_srv_orders)

        self.lbl_srv_time = QLabel("—")
        status_layout.addRow("Hora do Servidor:", self.lbl_srv_time)

        layout.addWidget(status_group)

        # Ações
        actions_group = QGroupBox("Ações")
        actions_layout = QVBoxLayout(actions_group)

        self.btn_refresh_status = QPushButton("Atualizar Status")
        self.btn_refresh_status.clicked.connect(self._refresh_server_status)
        actions_layout.addWidget(self.btn_refresh_status)

        layout.addWidget(actions_group)

        # Progresso
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        layout.addStretch()

    def _refresh_server_status(self):
        """Atualiza status do servidor."""
        self.lbl_srv_status.setText("Verificando...")
        self.worker_health = HealthCheckWorker()
        self.worker_health.finished.connect(self._on_health_finished)
        self.worker_health.error.connect(self._on_health_error)
        self.worker_health.start()

    def _on_health_finished(self, health: Dict[str, Any]):
        if health.get("status") == "ok":
            self.lbl_srv_status.setText("Online")
            self.lbl_srv_status.setStyleSheet("color: #28A745; font-weight: bold;")
            self.lbl_srv_version.setText(health.get("version", "?"))
            self.lbl_srv_db.setText(health.get("database", "?"))
            self.lbl_srv_orders.setText(str(health.get("indexed_orders", 0)))
            self.lbl_srv_time.setText(health.get("server_time", "")[:19])
            self._populate_reindex_scope(health.get("years") or [])
        else:
            self.lbl_srv_status.setText("Offline ou indisponível")
            self.lbl_srv_status.setStyleSheet("color: #DC3545; font-weight: bold;")

    def _on_health_error(self, error_msg: str):
        self.lbl_srv_status.setText(f"Erro: {error_msg}")
        self.lbl_srv_status.setStyleSheet("color: #DC3545;")

    def _populate_reindex_scope(self, years: List[str]) -> None:
        """Repopula o seletor de escopo com os anos ativos no servidor.

        Anos novos (ex.: PURCHASE ORDER 2027) aparecem automaticamente —
        a lista vem do health check, que reflete a descoberta dinâmica
        de pastas do servidor. Preserva a seleção atual quando possível.
        """
        combo = getattr(self, "combo_reindex_scope", None)
        if combo is None or not years:
            return
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Todos os anos (completa)", None)
        for ano in sorted(years, reverse=True):
            combo.addItem(f"Apenas {ano}", [ano])
        idx = combo.findData(current)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    def _force_reindex(self):
        """Solicita reindexação (completa ou por ano) com confirmação."""
        combo = getattr(self, "combo_reindex_scope", None)
        scope_data = combo.currentData() if combo is not None else None
        if scope_data:
            escopo = f"ano {scope_data[0]}"
            texto = (
                f"Reindexar apenas o ano {scope_data[0]}?\n\n"
                "Varre somente as pastas desse ano na rede (Z:) "
                "e leva poucos minutos."
            )
        else:
            escopo = "todos os anos"
            texto = (
                "Deseja forçar uma reindexação completa?\n\n"
                "Isso varre TODAS as pastas de ordens de compra na rede (Z:) "
                "e pode levar vários minutos dependendo do volume.\n\n"
                "Recomendado apenas se houver suspeita de dados inconsistentes."
            )
        reply = QMessageBox.question(
            self, "Reindexar", texto,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.lbl_status.setText(
            f"Reindexação de {escopo} iniciada em background..."
        )
        self.btn_reindex.setEnabled(False)

        self.worker_reindex = ReindexWorker(years=scope_data)
        self.worker_reindex.finished.connect(self._on_reindex_finished)
        self.worker_reindex.error.connect(self._on_reindex_error)
        self.worker_reindex.start()

    def _on_reindex_finished(self, result: Dict[str, Any]):
        self.progress.setVisible(False)
        self.btn_reindex.setEnabled(True)

        if result.get("success"):
            scope = result.get("scope", "todos os anos")
            self.lbl_status.setText(
                f"Reindexação de {scope} em andamento (background)."
            )
            QMessageBox.information(
                self, "Reindexação",
                f"Reindexação de {scope} INICIADA em background.\n\n"
                "Ela continua rodando no servidor. Acompanhe o progresso:\n"
                "  - Aba Servidor → botão 'Atualizar Status' (Pedidos Indexados)\n"
                "  - Arquivo logs\\server.log no servidor"
            )
            self._refresh_server_status()
        else:
            self.lbl_status.setText(f"Erro: {result.get('message', '')}")
            QMessageBox.critical(self, "Erro", result.get("message", "Falha na reindexação."))

    def _on_reindex_error(self, error_msg: str):
        self.progress.setVisible(False)
        self.btn_reindex.setEnabled(True)
        self.lbl_status.setText(f"Erro: {error_msg}")
        QMessageBox.critical(self, "Erro", f"Falha na reindexação:\n{error_msg}")

    # ========================================================
    #  ABA LOGS
    # ========================================================

    # ========================================================
    #  PÁGINA SEGURANÇA — senha de admin
    # ========================================================

    def _init_security_tab(self):
        layout = QVBoxLayout(self.tab_security)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)

        # --- SENHA DE ADMINISTRADOR ---
        pwd_group = QGroupBox("Senha de Administrador (ações destrutivas)")
        pwd_layout = QFormLayout(pwd_group)

        self.lbl_pwd_status = QLabel("Verificando...")
        pwd_layout.addRow("Status:", self.lbl_pwd_status)

        self.txt_pwd_current = QLineEdit()
        self.txt_pwd_current.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_pwd_current.setPlaceholderText("Obrigatória apenas para trocar")
        pwd_layout.addRow("Senha atual:", self.txt_pwd_current)

        self.txt_pwd_new = QLineEdit()
        self.txt_pwd_new.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_pwd_new.setPlaceholderText("Mínimo 4 caracteres")
        pwd_layout.addRow("Nova senha:", self.txt_pwd_new)

        self.btn_set_pwd = QPushButton("Salvar Senha")
        self.btn_set_pwd.clicked.connect(self._save_admin_password)
        pwd_layout.addRow("", self.btn_set_pwd)

        layout.addWidget(pwd_group)
        layout.addStretch()

    # ========================================================
    #  PÁGINA MANUTENÇÃO — reindex, cache local, exclusão
    # ========================================================

    def _init_maintenance_tab(self):
        layout = QVBoxLayout(self.tab_maintenance)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)

        # --- ÍNDICE DO SERVIDOR ---
        idx_group = QGroupBox("Índice do Servidor")
        idx_layout = QVBoxLayout(idx_group)

        self.combo_reindex_scope = QComboBox()
        self.combo_reindex_scope.addItem("Todos os anos (completa)", None)
        for ano in ("2026", "2025", "2024", "2023",
                    "2022", "2021", "2020", "2019"):
            self.combo_reindex_scope.addItem(f"Apenas {ano}", [ano])
        idx_layout.addWidget(self.combo_reindex_scope)

        self.btn_reindex = QPushButton("Reindexar Pedidos")
        self.btn_reindex.setToolTip("Varre todas as pastas Z: e reconstroi o índice. Pode demorar minutos.")
        self.btn_reindex.clicked.connect(self._force_reindex)
        idx_layout.addWidget(self.btn_reindex)

        layout.addWidget(idx_group)

        # --- CACHE LOCAL ---
        cache_group = QGroupBox("Cache Local (este computador)")
        cache_layout = QFormLayout(cache_group)

        self.lbl_cache_count = QLabel("—")
        cache_layout.addRow("Pedidos em cache:", self.lbl_cache_count)

        self.lbl_queue_count = QLabel("—")
        cache_layout.addRow("Itens pendentes de sync:", self.lbl_queue_count)

        cache_btns = QHBoxLayout()
        self.btn_cache_refresh = QPushButton("Atualizar Contagem")
        self.btn_cache_refresh.clicked.connect(self._refresh_cache_info)
        cache_btns.addWidget(self.btn_cache_refresh)

        self.btn_cache_clear = QPushButton("Limpar Cache Local")
        self.btn_cache_clear.setToolTip(
            "Apaga o índice local deste computador. Os dados do servidor "
            "não são afetados; o cache será reconstruido nas próximas buscas."
        )
        self.btn_cache_clear.clicked.connect(self._clear_local_cache)
        cache_btns.addWidget(self.btn_cache_clear)
        cache_btns.addStretch()
        cache_layout.addRow(cache_btns)

        layout.addWidget(cache_group)

        # --- EXCLUSÃO DE FOLLOW-UPS ---
        del_group = QGroupBox("Apagar Follow-ups")
        del_layout = QFormLayout(del_group)

        self.txt_del_pc = QLineEdit()
        self.txt_del_pc.setPlaceholderText("Ex.: 0905-2026 — vazio apaga TODOS")
        del_layout.addRow("PC (opcional):", self.txt_del_pc)

        self.txt_del_pwd = QLineEdit()
        self.txt_del_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        del_layout.addRow("Senha de admin:", self.txt_del_pwd)

        self.btn_delete_fu = QPushButton("Apagar Follow-ups")
        self.btn_delete_fu.setStyleSheet("""
            QPushButton {
                background-color: #DC3545; color: white;
                border: none; border-radius: 4px; padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #A71D2A; }
        """)
        self.btn_delete_fu.clicked.connect(self._delete_followups)
        del_layout.addRow("", self.btn_delete_fu)

        layout.addWidget(del_group)
        layout.addStretch()

    def _refresh_cache_info(self):
        """Atualiza contadores do cache local e da fila de sync."""
        try:
            from .database import local_db
            self.lbl_cache_count.setText(str(local_db.get_local_count()))
        except Exception:
            self.lbl_cache_count.setText("indisponível")
        try:
            self.lbl_queue_count.setText(str(api.get_pending_count()))
        except Exception:
            self.lbl_queue_count.setText("indisponível")

    def _clear_local_cache(self):
        """Limpa o índice local deste computador (não toca no servidor)."""
        reply = QMessageBox.question(
            self, "Limpar Cache",
            "Limpar o cache local deste computador?\n\n"
            "Os dados do servidor NÃO são afetados. O cache será "
            "reconstruido automaticamente nas próximas buscas.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            from .database import local_db
            local_db.clear_local_index()
            self.lbl_status.setText("Cache local limpo.")
            self._refresh_cache_info()
            QMessageBox.information(self, "Cache", "Cache local limpo com sucesso.")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao limpar cache:\n{e}")

    def _refresh_password_status(self):
        """Consulta no servidor se a senha de admin já existe."""
        self.worker_pwd_status = PasswordStatusWorker()
        self.worker_pwd_status.finished.connect(self._on_password_status)
        self.worker_pwd_status.error.connect(
            lambda msg: self.lbl_pwd_status.setText(f"Erro: {msg}")
        )
        self.worker_pwd_status.start()

    def _on_password_status(self, result: Dict[str, Any]):
        if result.get("password_set"):
            self.lbl_pwd_status.setText("Senha definida")
            self.lbl_pwd_status.setStyleSheet("color: #28A745; font-weight: bold;")
            self.btn_set_pwd.setText("Trocar Senha")
        else:
            self.lbl_pwd_status.setText("Nenhuma senha definida")
            self.lbl_pwd_status.setStyleSheet("color: #DC3545; font-weight: bold;")
            self.btn_set_pwd.setText("Definir Senha")

    def _save_admin_password(self):
        """Define ou troca a senha de admin."""
        new_pwd = self.txt_pwd_new.text()
        if len(new_pwd) < 4:
            QMessageBox.warning(self, "Aviso", "A nova senha deve ter pelo menos 4 caracteres.")
            return
        self.btn_set_pwd.setEnabled(False)
        self.worker_set_pwd = SetPasswordWorker(self.txt_pwd_current.text(), new_pwd)
        self.worker_set_pwd.finished.connect(self._on_set_pwd_finished)
        self.worker_set_pwd.error.connect(self._on_set_pwd_error)
        self.worker_set_pwd.start()

    def _on_set_pwd_finished(self, result: Dict[str, Any]):
        self.btn_set_pwd.setEnabled(True)
        if result.get("success"):
            QMessageBox.information(self, "Sucesso", result.get("message", "Senha atualizada."))
            self.txt_pwd_current.clear()
            self.txt_pwd_new.clear()
            self._refresh_password_status()
        else:
            QMessageBox.warning(self, "Erro", result.get("message", "Falha ao salvar senha."))

    def _on_set_pwd_error(self, error_msg: str):
        self.btn_set_pwd.setEnabled(True)
        QMessageBox.critical(self, "Erro", f"Falha ao salvar senha:\n{error_msg}")

    def _delete_followups(self):
        """Apaga follow-ups de um PC ou de todos, com senha de admin."""
        password = self.txt_del_pwd.text()
        if not password:
            QMessageBox.warning(self, "Aviso", "Informe a senha de administrador.")
            return

        pc = self.txt_del_pc.text().strip()
        if pc:
            msg = f"Apagar TODOS os dados de follow-up do PC {pc}?"
        else:
            msg = ("Apagar TODOS os follow-ups de TODOS os PCs?\n\n"
                   "Essa ação não pode ser desfeita.")
        reply = QMessageBox.question(
            self, "Confirmar Exclusão", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.btn_delete_fu.setEnabled(False)
        self.worker_del_fu = DeleteFollowupsWorker(password, pc)
        self.worker_del_fu.finished.connect(self._on_delete_fu_finished)
        self.worker_del_fu.error.connect(self._on_delete_fu_error)
        self.worker_del_fu.start()

    def _on_delete_fu_finished(self, result: Dict[str, Any]):
        self.btn_delete_fu.setEnabled(True)
        if result.get("success"):
            QMessageBox.information(self, "Sucesso", result.get("message", "Follow-ups apagados."))
            self.txt_del_pc.clear()
            self.txt_del_pwd.clear()
        else:
            QMessageBox.warning(self, "Erro", result.get("message", "Falha ao apagar."))

    def _on_delete_fu_error(self, error_msg: str):
        self.btn_delete_fu.setEnabled(True)
        QMessageBox.critical(self, "Erro", f"Falha ao apagar follow-ups:\n{error_msg}")

    def _init_logs_tab(self):
        layout = QVBoxLayout(self.tab_logs)
        layout.setContentsMargins(15, 15, 15, 15)

        self.txt_logs = QPlainTextEdit()
        self.txt_logs.setReadOnly(True)
        self.txt_logs.setPlaceholderText("Logs do aplicativo aparecerão aqui...")
        layout.addWidget(self.txt_logs)

        log_btns = QHBoxLayout()
        btn_refresh_logs = QPushButton("Atualizar Logs")
        btn_refresh_logs.clicked.connect(self._refresh_logs)
        log_btns.addWidget(btn_refresh_logs)

        btn_open_logs = QPushButton("Abrir Pasta de Logs")
        btn_open_logs.clicked.connect(self._open_logs_folder)
        log_btns.addWidget(btn_open_logs)
        log_btns.addStretch()
        layout.addLayout(log_btns)

    def _open_logs_folder(self):
        """Abre a pasta de logs no explorador de arquivos."""
        log_dir = os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
            "SNF_ConsultaPCs", "Client", "logs"
        )
        os.makedirs(log_dir, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(log_dir)  # type: ignore[attr-defined]
            else:
                import subprocess
                subprocess.Popen(["xdg-open", log_dir])
        except Exception as e:
            QMessageBox.warning(self, "Erro", f"Não foi possível abrir a pasta:\n{e}")

    def _refresh_logs(self):
        """Carrega logs do arquivo."""
        log_path = os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
            "SNF_ConsultaPCs", "Client", "logs", "app.log"
        )
        try:
            if os.path.exists(log_path):
                with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                    # Pega as ultimas 500 linhas
                    lines = f.readlines()
                    self.txt_logs.setPlainText(''.join(lines[-500:]))
                self.lbl_status.setText("Logs carregados.")
            else:
                self.txt_logs.setPlainText("Arquivo de log não encontrado.")
        except Exception as e:
            self.txt_logs.setPlainText(f"Erro ao carregar logs: {str(e)}")