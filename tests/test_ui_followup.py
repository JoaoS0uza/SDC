# ============================================================
#  tests/test_ui_followup.py
#  Testes de UI da aba Follow-up (PyQt6 em modo offscreen).
#
#  Cobrem regressoes reais:
#   1. Crash ao abrir o calendário — CalendarProxyStyle.drawControl
#      referenciava ControlElement.CE_LineEdit, enum inexistente no
#      Qt6, causando AttributeError durante o paint.
#   2. Aba desalinhada até selecionar um PC — o QSplitter principal
#      herdava sizePolicy Preferred de QFrame e ficava com a altura
#      do sizeHint em vez de preencher a página.
#   3. "Could not parse stylesheet of object MainWindow" — bloco
#      QLabel duplicado/malformado no QSS_TEMPLATE de ui_main.
#
#  Os testes são pulados automaticamente onde PyQt6 não esta
#  instalado (ex.: ambiente só com dependências do servidor).
# ============================================================

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PyQt6", reason="PyQt6 não instalado (testes de UI do cliente)")

from PyQt6.QtCore import Qt, QEvent, qInstallMessageHandler
from PyQt6.QtGui import QPainter, QPixmap, QTextFormat
from PyQt6.QtWidgets import (
    QApplication, QLabel, QMainWindow, QSplitter, QTabWidget, QWidget,
)


@pytest.fixture(scope="module")
def qapp():
    """Fornece uma QApplication única para o módulo (exigencia do Qt)."""
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def followup_tab(qapp, monkeypatch):
    """Instância a FollowUpTab sem rede e sem timers.

    Substitui _load_followups (worker HTTP) e _start_auto_refresh
    (QTimer) por no-ops, mantendo toda a construção de layout real.
    """
    import client.ui_followup as fu

    monkeypatch.setattr(fu.FollowUpTab, "_start_auto_refresh", lambda self: None)
    monkeypatch.setattr(fu.FollowUpTab, "_load_followups", lambda self: None)
    tab = fu.FollowUpTab(None)
    yield tab
    # Se um teste reparentou a tab numa janela (ex.: teste de geometria),
    # a deleção já aconteceu via parent — deleteLater seria dupla deleção.
    try:
        if tab.parent() is None:
            tab.deleteLater()
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()
    except RuntimeError:
        pass  # C++ subjacente já destruido pelo parent


# ============================================================
#  1. REGRESSÃO: calendário — barra roxa e crash de paint
# ============================================================

class TestStyledCalendar:
    """O calendário usa QSS puro (sem proxy style). A barra de navegação
    só deixa de ser roxa se houver regras QSS para os widgets internos
    identificados por objectName — o estilo nativo do Windows ignora
    QPalette para eles."""

    @pytest.fixture
    def calendar(self, qapp):
        from client.ui_followup import _create_styled_calendar

        cal = _create_styled_calendar()
        yield cal
        cal.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

    def test_nao_usa_proxy_style(self, calendar):
        """O CalendarProxyStyle foi removido: o paint customizado era a
        origem do crash (CE_LineEdit inexistente no Qt6)."""
        from PyQt6.QtWidgets import QProxyStyle

        assert not isinstance(calendar.style(), QProxyStyle)

    def test_qss_cobre_barra_de_navegacao(self, calendar):
        """Sem regra para #qt_calendar_navigationbar o Windows pinta a
        barra com a cor de acento do sistema (roxa)."""
        qss = calendar.styleSheet()
        assert "#qt_calendar_navigationbar" in qss
        assert "QCalendarWidget QToolButton" in qss
        assert "QCalendarWidget QSpinBox" in qss
        assert "#002D71" in qss

    def test_qss_do_calendario_parseia_sem_warning(self, qapp, calendar):
        """O QSS completo não pode gerar warning de parse no Qt."""
        warnings: list = []

        def _handler(mode, context, message):
            warnings.append(message)

        qInstallMessageHandler(_handler)
        try:
            calendar.ensurePolished()
            calendar.show()
            qapp.processEvents()
        finally:
            qInstallMessageHandler(None)
            calendar.hide()

        parse_errors = [m for m in warnings if "Could not parse" in m]
        assert not parse_errors, f"QSS do calendário falhou no parse: {parse_errors}"

    def test_paint_nao_levanta_excecao(self, calendar):
        """Renderiza o calendário inteiro num pixmap — caminho exato do
        paint que derrubava o app."""
        calendar.resize(400, 300)
        pix = QPixmap(400, 300)
        pix.fill()
        painter = QPainter(pix)
        try:
            calendar.render(painter)
        finally:
            painter.end()

    def test_spinbox_ano_com_texto_branco(self, calendar):
        """O seletor de ano deve ter paleta com texto claro sobre o
        fundo azul escuro da barra de navegação."""
        from PyQt6.QtGui import QPalette
        from PyQt6.QtWidgets import QSpinBox

        spins = calendar.findChildren(QSpinBox)
        assert spins, "QCalendarWidget deveria ter um QSpinBox interno de ano"
        for spin in spins:
            color = spin.palette().color(QPalette.ColorRole.Text)
            assert color.lightness() > 128, (
                f"Texto do spinbox deveria ser claro sobre fundo azul, "
                f"mas é {color.name()}"
            )


# ============================================================
#  2. REGRESSÃO: splitter da aba não preenchia a página
# ============================================================

class TestFollowUpTabLayout:
    """O splitter principal deve expandir verticalmente desde o show,
    sem depender de uma invalidacao de layout (ex.: selecionar um PC)."""

    @staticmethod
    def _main_splitter(tab) -> QSplitter:
        """Localiza o splitter horizontal principal da aba."""
        for splitter in tab.findChildren(QSplitter):
            if splitter.orientation() == Qt.Orientation.Horizontal:
                return splitter
        raise AssertionError("Splitter horizontal principal não encontrado")

    def test_splitter_com_politica_expanding(self, followup_tab):
        from PyQt6.QtWidgets import QSizePolicy

        splitter = self._main_splitter(followup_tab)
        policy = splitter.sizePolicy()
        assert policy.verticalPolicy() == QSizePolicy.Policy.Expanding, (
            "QSplitter herda Preferred de QFrame; sem Expanding vertical "
            "ele fica com a altura do sizeHint e a aba nasce desalinhada"
        )
        assert policy.horizontalPolicy() == QSizePolicy.Policy.Expanding

    def test_splitter_preenche_altura_da_pagina_ao_exibir(self, qapp, followup_tab):
        """Caso de borda funcional: janela 1600x950 recem-exibida, grid
        ainda vazio — o splitter já deve ocupar a maior parte da página."""
        window = QMainWindow()
        window.resize(1600, 950)
        tabs = QTabWidget()
        window.setCentralWidget(tabs)
        tabs.addTab(followup_tab, "Follow-up")
        window.show()
        qapp.processEvents()
        try:
            splitter = self._main_splitter(followup_tab)
            page_height = followup_tab.geometry().height()
            splitter_height = splitter.geometry().height()
            assert splitter_height > page_height * 0.7, (
                f"Splitter com {splitter_height}px numa página de "
                f"{page_height}px — deveria preencher a area util"
            )
        finally:
            # Devolve a tab para a fixture: removeTab não deleta a página,
            # mas ela continua filha da stack interna — setParent(None)
            # evita dupla deleção quando a janela for destruida.
            tabs.removeTab(tabs.indexOf(followup_tab))
            followup_tab.setParent(None)
            window.close()
            window.deleteLater()
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()


# ============================================================
#  3. REGRESSÃO: stylesheet da MainWindow com bloco malformado
# ============================================================

class TestMainWindowStylesheet:
    """O QSS_TEMPLATE renderizado não pode gerar warning de parse no Qt
    (o bloco QLabel duplicado quebrava o parse da folha inteira)."""

    def test_qss_sem_border_bottom_em_qframe(self):
        """Regra QFrame com border-bottom vaza para TODO QLabel
        (QLabel herda QFrame) e desenhava uma barra fina embaixo de
        cada rótulo do app. Regressão: o seletor não pode ter
        border-bottom."""
        from client.ui_main import QSS_TEMPLATE

        import re
        match = re.search(r"QFrame\s*\{\{(.*?)\}\}", QSS_TEMPLATE, re.DOTALL)
        assert match, "Bloco QFrame não encontrado no template"
        assert "border-bottom" not in match.group(1)

    @pytest.mark.parametrize("theme_name", ["light", "dark"])
    def test_qss_template_parseia_sem_warning(self, qapp, theme_name):
        from client.ui_main import QSS_TEMPLATE, THEMES

        warnings: list = []

        def _handler(mode, context, message):
            warnings.append(message)

        widget = QWidget()
        qInstallMessageHandler(_handler)
        try:
            t = dict(THEMES[theme_name])
            # Placeholders injetados por _apply_theme
            t.setdefault("cell_pad", "4px")
            t.setdefault("header_pad", "6px")
            t.setdefault("accent", "#002D71")
            t.setdefault("accent_hover", "#002557")
            t.setdefault("accent_pressed", "#001B44")
            t.setdefault("accent_disabled", "#8091BC")
            from client.ui_main import _radio_indicator_paths
            t["radio_unchecked"], t["radio_checked"] = _radio_indicator_paths(
                theme_name == "dark"
            )
            widget.setStyleSheet(QSS_TEMPLATE.format(**t))
            widget.ensurePolished()
            widget.show()
            qapp.processEvents()
        finally:
            qInstallMessageHandler(None)
            widget.close()
            widget.deleteLater()
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()

        parse_errors = [m for m in warnings if "Could not parse" in m]
        assert not parse_errors, (
            f"Stylesheet do tema '{theme_name}' falhou no parse: {parse_errors}"
        )


# ============================================================
#  4. STATUS DE FOLLOW-UP
# ============================================================

class TestFollowUpStatusOptions:
    """Nova lista de status do follow-up definida pelo usuário."""

    def test_lista_de_status_na_ordem_definida(self):
        from client.ui_followup import FU_STATUS_OPTIONS

        assert FU_STATUS_OPTIONS == [
            "Pendente",
            "Aguardando nota fiscal",
            "Atualização de prazo",
            "Antecipação de entrega",
            "Escalonamento",
            "Encerramento",
            "Cancelado",
        ]

    def test_pendente_eh_o_primeiro(self):
        """Pendente é o default para pedidos sem tratativa."""
        from client.ui_followup import FU_STATUS_OPTIONS

        assert FU_STATUS_OPTIONS[0] == "Pendente"

    def test_todos_os_status_tem_cor(self):
        from client.ui_followup import FU_STATUS_OPTIONS, STATUS_COLORS

        for status in FU_STATUS_OPTIONS:
            assert status in STATUS_COLORS, f"Status sem cor: {status}"


# ============================================================
#  5. PAINEL DE DETALHES ENXUTO
# ============================================================

class TestDetailsPanel:
    """O painel 'Detalhes do PC' mostra apenas os campos essenciais;
    os demais já aparecem no grid."""

    _ROW = {
        "pc_number": "4500012345",
        "supplier": "FORNECEDOR X",
        "item_description": "FLOPAM AN 934",
        "requested_sector": "Producao",
        "pc_date": "2026-08-01",
        "excel_status": "EM ANDAMENTO",
        "fu_status": "Aguardando nota fiscal",
        "promised_date": "2026-09-01",
        "reminder_date": "2026-08-25",
        "last_user": "joao",
        "last_update": "2026-08-10",
        "last_obs": "obs qualquer",
    }

    def _select_first_row(self, followup_tab):
        followup_tab._on_load_finished([self._ROW])
        followup_tab.grid.selectRow(0)

    def test_campos_essenciais_presentes(self, followup_tab):
        self._select_first_row(followup_tab)
        text = followup_tab.lbl_details.text()
        for field in ("PC:", "Fornecedor:", "Setor:", "Data PC:",
                      "Status FU:", "Promessa:", "Lembrete:"):
            assert field in text, f"Campo essencial ausente: {field}"

    def test_campos_removidos_ausentes(self, followup_tab):
        self._select_first_row(followup_tab)
        text = followup_tab.lbl_details.text()
        for field in ("Item:", "Ult. User:", "Ult. Atualização:",
                      "Ult. Observação:", "Status Excel:"):
            assert field not in text, f"Campo removido ainda presente: {field}"


# ============================================================
#  6. BUSCA TEXTUAL NO GRID
# ============================================================

class TestTextSearch:
    """A caixa de busca esconde linhas que não contem o texto digitado,
    em qualquer coluna, sem nova requisição."""

    _ROWS = [
        {"pc_number": "4500000001", "supplier": "ACME", "requested_sector": "Producao"},
        {"pc_number": "4500000002", "supplier": "BRASKEM", "requested_sector": "Manutenção"},
    ]

    def test_caixa_de_busca_existe_na_toolbar(self, followup_tab):
        assert hasattr(followup_tab, "txt_search")
        assert followup_tab.txt_search.placeholderText()

    def test_filtra_linhas_conforme_digita(self, followup_tab):
        followup_tab._on_load_finished(self._ROWS)
        followup_tab.txt_search.setText("braskem")
        assert followup_tab.grid.isRowHidden(0)
        assert not followup_tab.grid.isRowHidden(1)

    def test_limpar_busca_reexibe_tudo(self, followup_tab):
        followup_tab._on_load_finished(self._ROWS)
        followup_tab.txt_search.setText("braskem")
        followup_tab.txt_search.clear()
        for row in range(followup_tab.grid.rowCount()):
            assert not followup_tab.grid.isRowHidden(row)

    def test_busca_case_insensitive_em_qualquer_coluna(self, followup_tab):
        followup_tab._on_load_finished(self._ROWS)
        followup_tab.txt_search.setText("MANUTENÇÃO")
        assert followup_tab.grid.isRowHidden(0)
        assert not followup_tab.grid.isRowHidden(1)

    def test_busca_sobrevive_ao_recarregamento(self, followup_tab):
        """Filtro ativo deve ser reaplicado quando os dados voltam."""
        followup_tab._on_load_finished(self._ROWS)
        followup_tab.txt_search.setText("acme")
        followup_tab._on_load_finished(self._ROWS)
        assert not followup_tab.grid.isRowHidden(0)
        assert followup_tab.grid.isRowHidden(1)

    def test_contador_reflete_linhas_visiveis(self, followup_tab):
        followup_tab._on_load_finished(self._ROWS)
        followup_tab.txt_search.setText("acme")
        assert followup_tab.lbl_count.text() == "1 de 2 registros"


# ============================================================
#  7. GRID ENXUTO + CABEÇALHO AZUL
# ============================================================

class TestGridColumnsAndHeader:
    """O grid de follow-up tem apenas 7 colunas (sem Lembrete, Dias,
    Ult. User e Ações) e cabeçalho na cor de destaque #002D71; o grid de consultas
    tem o mesmo cabeçalho."""

    def test_followup_grid_com_7_colunas(self, followup_tab):
        assert followup_tab.grid.columnCount() == 7
        headers = [
            followup_tab.grid.horizontalHeaderItem(i).text()
            for i in range(7)
        ]
        assert headers == [
            "PC", "Fornecedor", "Setor", "Data PC",
            "Status Excel", "Status FU", "Promessa",
        ]

    def test_followup_grid_cabecalho_azul(self, followup_tab):
        qss = followup_tab.grid.styleSheet()
        assert "QHeaderView::section" in qss
        assert "#002D71" in qss

    def test_consulta_grid_cabecalho_azul(self, qapp, monkeypatch):
        import client.ui_consulta as uc

        # Evita rede/timers na construção da aba
        for name in dir(uc):
            attr = getattr(uc, name)
            if isinstance(attr, type) and name.endswith("Tab"):
                for method in ("_start_auto_refresh", "_load_data", "_load_initial"):
                    if hasattr(attr, method):
                        monkeypatch.setattr(attr, method, lambda self: None)
        tab_cls = next(
            getattr(uc, n) for n in dir(uc)
            if isinstance(getattr(uc, n), type) and n.endswith("Tab")
        )
        try:
            tab = tab_cls()
        except TypeError:
            tab = tab_cls(None)
        try:
            qss = tab.grid.styleSheet()
            assert "QHeaderView::section" in qss
            assert "#002D71" in qss
        finally:
            tab.deleteLater()
            qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()


# ============================================================
#  8. TRATATIVAS COMO BOTÕES
# ============================================================

class TestHistoryButtons:
    """Cada tratativa vira um item clicavel "dd/mm/aa - usuário" na
    lista; clicar exibe o card completo dela no painel de detalhe."""

    _HISTORY = [
        {
            "fu_status": "Aguardando nota fiscal",
            "user_windows": "jsouza",
            "created_at": "2026-08-17 10:30:00",
            "observation": "Cobrado envio da NF.",
            "promised_date": "2026-09-01",
            "reminder_date": "",
        },
        {
            "fu_status": "Pendente",
            "user_windows": "msilva",
            "created_at": "2026-08-10 09:00:00",
            "observation": "Primeiro contato com fornecedor.",
            "promised_date": "",
            "reminder_date": "",
        },
    ]

    def test_rotulo_dos_botoes(self):
        from client.ui_followup import _history_button_label

        assert _history_button_label(self._HISTORY[0], 0) == "1 - 17/08/26 - jsouza"
        assert _history_button_label(self._HISTORY[0], 1) == "2 - 17/08/26 - jsouza"
        assert _history_button_label(self._HISTORY[1], 1) == "2 - 10/08/26 - msilva"

    def test_rotulo_sem_data_nao_quebra(self):
        from client.ui_followup import _history_button_label

        assert _history_button_label({"user_windows": "jsouza"}) == "1 - --/--/-- - jsouza"
        assert _history_button_label({}) == "1 - --/--/-- - ?"

    def test_lista_populada_e_primeira_selecionada(self, followup_tab):
        followup_tab._on_history_finished(self._HISTORY)
        assert followup_tab.lst_history.count() == 2
        assert followup_tab.lst_history.item(0).text() == "1 - 17/08/26 - jsouza"
        assert followup_tab.lst_history.currentRow() == 0
        detail = followup_tab.txt_history_detail.toHtml()
        assert "Cobrado envio da NF." in detail

    def test_clicar_no_botao_troca_o_detalhe(self, followup_tab):
        followup_tab._on_history_finished(self._HISTORY)
        followup_tab.lst_history.setCurrentRow(1)
        detail = followup_tab.txt_history_detail.toHtml()
        assert "Primeiro contato com fornecedor." in detail

    def test_historico_vazio_mostra_mensagem(self, followup_tab):
        followup_tab._on_history_finished([])
        assert followup_tab.lst_history.count() == 0
        assert "Nenhuma tratativa" in followup_tab.txt_history_detail.toHtml()


# ============================================================
#  9. REGRESSÃO: ordenação do grid embaralhava detalhes
# ============================================================

class TestSortedGridSelection:
    """Com setSortingEnabled(True), a ordem visual das linhas difere de
    current_results após ordenar ou recarregar pelo filtro. A seleção
    deve ler os dados da UserRole da celula — nunca do índice da linha."""

    _ROWS = [
        {"pc_number": "9000-2026", "supplier": "ZULU", "requested_sector": "A"},
        {"pc_number": "1000-2026", "supplier": "ALFA", "requested_sector": "B"},
    ]

    def test_detalhes_correspondem_a_linha_clicada_apos_ordenar(self, qapp, followup_tab):
        followup_tab._on_load_finished(self._ROWS)
        # Ordena pela coluna PC (crescente): "1000-2026" sobe para a linha 0
        followup_tab.grid.sortItems(0, Qt.SortOrder.AscendingOrder)
        qapp.processEvents()

        followup_tab.grid.selectRow(0)
        qapp.processEvents()

        pc_exibido = followup_tab.grid.item(0, 0).text()
        assert pc_exibido == "1000-2026"
        assert followup_tab.selected_pc == pc_exibido
        assert f"PC:</b> {pc_exibido}" in followup_tab.lbl_details.text()


class TestHistoryCardIcons:
    """O card usa <img> com ícones vetoriais registrados no documento —
    nada de entidades de emoji (&#128...) que renderizam inconsistente
    no Windows."""

    def test_card_usa_icones_vetoriais_sem_emoji(self, followup_tab):
        followup_tab._on_history_finished([TestHistoryButtons._HISTORY[0]])
        html = followup_tab.txt_history_detail.toHtml()
        assert "&#128197;" not in html and "&#128276;" not in html
        assert "icon://" in html


class TestHistoryThemeStyles:
    """Caixas de histórico legiveis em ambos os temas."""

    def test_estilo_escuro(self, followup_tab):
        followup_tab._apply_history_styles("dark")
        ss = followup_tab.lst_history.styleSheet()
        assert "#2D2D2D" in ss and "#3C3C3C" in ss
        assert "#E0E0E0" in followup_tab.txt_history_detail.styleSheet()

    def test_estilo_claro(self, followup_tab):
        followup_tab._apply_history_styles("light")
        ss = followup_tab.lst_history.styleSheet()
        assert "#F8F9FA" in ss and "#FFFFFF" in ss


class TestCalendarTheme:
    """Calendário: cabeçalho dos dias azul e grid compativel com tema."""

    def test_header_dias_azul(self, qapp):
        from client.ui_followup import _create_styled_calendar
        cal = _create_styled_calendar(None, "light")
        fmt = cal.headerTextFormat()
        assert fmt.background().color().name() == "#002d71"
        assert fmt.foreground().color().name() == "#ffffff"

    def test_fim_de_semana_sem_vermelho(self, qapp):
        """Formato de fim de semana vazio: herda da paleta, nunca o
        vermelho padrão do Qt (vermelho seria ForegroundBrush definido)."""
        from client.ui_followup import _create_styled_calendar
        cal = _create_styled_calendar(None, "dark")
        fmt = cal.weekdayTextFormat(Qt.DayOfWeek.Saturday)
        assert not fmt.hasProperty(QTextFormat.Property.ForegroundBrush)

    def test_grid_escuro(self, qapp):
        from client.ui_followup import _create_styled_calendar
        cal = _create_styled_calendar(None, "dark")
        assert "#2D2D2D" in cal.styleSheet()


class TestTratativaDialogTheme:
    def test_info_label_escura(self, qapp):
        from client.ui_followup import TratativaDialog
        fake_parent = QWidget()
        fake_parent.parent_window = type("W", (), {"current_theme": "dark"})()
        dlg = TratativaDialog("PC 0001-2026", "FORNECEDOR", fake_parent)
        info = dlg.findChildren(QLabel)[0]
        assert "#252526" in info.styleSheet()
        dlg.deleteLater()
        fake_parent.deleteLater()


class TestStatusExcelTheme:
    """Status Excel: cores originais no claro, pasteis no escuro."""

    def _row_data(self):
        return {
            "pc_number": "0964-2026", "supplier": "LOGISCAL",
            "requested_sector": "PRODUCAO", "pc_date": "2026-08-14",
            "excel_status": "EM ANDAMENTO", "fu_status": "Pendente",
            "promised_date": "",
        }

    def test_tema_claro_cores_originais(self, followup_tab):
        followup_tab.grid.setRowCount(1)
        followup_tab._fill_grid_row(0, self._row_data())
        item = followup_tab.grid.item(0, 4)
        assert item.background().color().name() == "#ffc107"
        assert item.foreground().color().name() == "#ffffff"

    def test_tema_escuro_cores_pasteis(self, followup_tab):
        followup_tab.parent_window = type("W", (), {"current_theme": "dark"})()
        followup_tab.grid.setRowCount(1)
        followup_tab._fill_grid_row(0, self._row_data())
        item = followup_tab.grid.item(0, 4)
        assert item.background().color().name() == "#ffca2c"
        assert item.foreground().color().name() == "#594300"

    def test_fim_de_semana_identico_aos_dias_uteis(self, qapp):
        """Fim de semana idêntico aos dias úteis: formato vazio herda
        QSS/paleta (cabeçalho azul/texto branco E células do grid).
        Se alguém definir cor aqui, o rótulo 'sáb/dom' do cabeçalho
        e as células ficam com a mesma cor — bug visual."""
        from client.ui_followup import _create_styled_calendar
        for theme in ("light", "dark"):
            cal = _create_styled_calendar(None, theme)
            for dia in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
                fmt = cal.weekdayTextFormat(dia)
                assert not fmt.hasProperty(QTextFormat.Property.ForegroundBrush)
                assert not fmt.hasProperty(QTextFormat.Property.BackgroundBrush)


# ============================================================
#  REGRESSÃO: calendário com estilo nativo do Windows ignorava
#  o QSS do cabeçalho (letras escuras no tema claro). O fix
#  forca o estilo Fusion no QCalendarWidget.
# ============================================================

class TestCalendarFusionStyle:
    def test_calendario_usa_estilo_fusion(self, qapp):
        from client.ui_followup import _create_styled_calendar
        cal = _create_styled_calendar(None, "light")
        assert cal.property("sdc_base_style") == "fusion"
        cal.deleteLater()

    def test_calendario_usa_estilo_fusion_escuro(self, qapp):
        from client.ui_followup import _create_styled_calendar
        cal = _create_styled_calendar(None, "dark")
        assert cal.property("sdc_base_style") == "fusion"
        cal.deleteLater()


# ============================================================
#  REGRESSÃO: estado de follow-up "bugado" ao fechar/reabrir.
#  Carregamentos concorrentes não tinham controle de geração —
#  um resultado antigo podia sobrescrever dados mais novos.
# ============================================================

class _FakeWorker:
    """Simula um FollowUpLoadWorker para testes de geração."""

    def __init__(self, generation):
        self.generation = generation


import client.ui_followup as _fu_mod

# Implementacao real capturada antes do fixture substituir por no-op
_ORIG_LOAD_FOLLOWUPS = _fu_mod.FollowUpTab._load_followups


class TestLoadGenerationGuard:
    def test_worker_recebe_geracao_atual(self, followup_tab, monkeypatch):
        # Restaura a implementacao real (o fixture a substitui por no-op)
        monkeypatch.setattr(
            _fu_mod.FollowUpTab, "_load_followups", _ORIG_LOAD_FOLLOWUPS
        )
        criados = []

        class _Worker:
            def __init__(self, filter_type):
                from PyQt6.QtCore import pyqtSignal, QObject
                self.filter_type = filter_type
                criados.append(self)

            def start(self):
                pass

        # finished/error são sinais Qt — substituimos por dummies
        class _DummySignal:
            def connect(self, slot):
                pass

        worker_holder = {}

        class FakeLoadWorker(_Worker):
            @property
            def finished(self):
                return _DummySignal()

            @property
            def error(self):
                return _DummySignal()

        monkeypatch.setattr(
            "client.ui_followup.FollowUpLoadWorker", FakeLoadWorker
        )
        followup_tab._load_followups()
        assert followup_tab._load_gen == 1
        assert criados[0].generation == 1
        followup_tab._load_followups()
        assert criados[1].generation == 2
        assert followup_tab._load_gen == 2

    def test_resultado_antigo_eh_descartado(self, followup_tab, monkeypatch):
        followup_tab._load_gen = 5
        followup_tab._load_workers = []
        velho = _FakeWorker(generation=3)
        monkeypatch.setattr(followup_tab, "sender", lambda: velho)
        assert followup_tab._is_stale_worker() is True

    def test_resultado_atual_eh_aceito(self, followup_tab, monkeypatch):
        followup_tab._load_gen = 5
        atual = _FakeWorker(generation=5)
        followup_tab._load_workers = [atual]
        monkeypatch.setattr(followup_tab, "sender", lambda: atual)
        assert followup_tab._is_stale_worker() is False
        # Worker finalizado sai da lista de referencias
        assert atual not in followup_tab._load_workers

    def test_shutdown_invalida_resultados_pendentes(self, followup_tab):
        followup_tab._load_gen = 7
        followup_tab._load_workers = []
        followup_tab.refresh_timer = None
        followup_tab.shutdown_workers()
        assert followup_tab._load_gen == 8


# ============================================================
#  Cor de destaque configurável: botões e labels marcados com
#  propriedades seguem o QSS global (sem azul fixo inline).
# ============================================================

class TestAccentProperties:
    def test_botao_outlook_segue_destaque(self, followup_tab):
        assert followup_tab.btn_outlook.property("accentBtn") is True
        # Sem stylesheet inline com azul fixo
        assert "#0078D4" not in (followup_tab.btn_outlook.styleSheet() or "")

    def test_radio_images_geradas_nos_dois_temas(self, qapp):
        from client.ui_main import _radio_indicator_paths
        import os
        for dark in (False, True):
            unchecked, checked = _radio_indicator_paths(dark)
            assert os.path.exists(unchecked)
            assert os.path.exists(checked)
            assert unchecked != checked
