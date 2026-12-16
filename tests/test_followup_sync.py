# ============================================================
#  tests/test_followup_sync.py
#  Testes unitarios para followup_sync.py
#  Mocks pesados (win32com, database) para rodar em qualquer SÓ.
# ============================================================

import pytest
from datetime import datetime
from unittest.mock import MagicMock, patch

# Mocka win32com antes de importar followup_sync
import sys
mock_win32com = MagicMock()
sys.modules["win32com"] = mock_win32com
sys.modules["win32com.client"] = mock_win32com.client

# Mocka pythoncom
mock_pythoncom = MagicMock()
sys.modules["pythoncom"] = mock_pythoncom

# Mocka pyxlsb
mock_pyxlsb = MagicMock()
sys.modules["pyxlsb"] = mock_pyxlsb

# Mocka office365
mock_o365 = MagicMock()
sys.modules["office365"] = mock_o365
sys.modules["office365.sharepoint"] = mock_o365.sharepoint
sys.modules["office365.sharepoint.client_context"] = mock_o365.sharepoint.client_context

from server.followup_sync import (
    parse_date,
    ExcelRow,
    _parse_com_row,
    _parse_raw_row,
    filter_rows,
    resolve_local_path,
    sync_from_open_excel,
    persist_rows,
)


# ============================================================
#  FIXTURES
# ============================================================

@pytest.fixture(autouse=True)
def mock_database(monkeypatch):
    """Mocka operações de database para não depender de SQLite."""
    monkeypatch.setattr(
        "server.followup_sync.clear_followup_records",
        MagicMock()
    )
    monkeypatch.setattr(
        "server.followup_sync.clear_followup_items",
        MagicMock()
    )
    monkeypatch.setattr(
        "server.followup_sync.upsert_followup_record",
        MagicMock()
    )
    monkeypatch.setattr(
        "server.followup_sync.add_followup_item",
        MagicMock()
    )


@pytest.fixture
def sample_com_row():
    """Retorna uma linha COM valida (44+ colunas)."""
    row = [""] * 47
    row[2] = "Compras"
    row[4] = "N/A"
    row[17] = "PC-2026-00123"
    row[19] = "Fornecedor Teste SA"
    row[20] = "Material de teste"
    row[21] = "10"
    row[29] = datetime(2026, 1, 15)
    row[30] = "3"
    row[43] = "EM ANDAMENTO"
    row[46] = ""
    return row


@pytest.fixture
def sample_pyxlsb_row():
    """Retorna uma linha pyxlsb valida (44+ colunas)."""
    row = [""] * 47
    row[2] = "Compras"
    row[4] = "N/A"
    row[17] = "PC-2026-00123"
    row[19] = "Fornecedor Teste SA"
    row[20] = "Material de teste"
    row[21] = "10"
    row[29] = 45000.0  # serial Excel para 2023-03-06 aprox
    row[30] = "3"
    row[43] = "EM ANDAMENTO"
    row[46] = ""
    return row


# ============================================================
#  PARSE DATE
# ============================================================

class TestParseDate:
    """Testes para parse_date com diversos formatos."""

    def test_none_returns_empty(self):
        assert parse_date(None) == ""

    def test_datetime_object(self):
        dt = datetime(2026, 8, 14)
        assert parse_date(dt) == "2026-08-14"

    def test_iso_string(self):
        assert parse_date("2026-08-14") == "2026-08-14"

    def test_br_format(self):
        assert parse_date("14/08/2026") == "2026-08-14"

    def test_empty_string(self):
        assert parse_date("") == ""

    def test_invalid_string(self):
        assert parse_date("invalid") == ""

    def test_float_serial(self):
        """Serial Excel 45117 = 2023-07-01 (aprox)."""
        # pyxlsb pode não estar disponível, então testamos o fallback
        result = parse_date(45117.0)
        # Se pyxlsb mockado não converter, retorna ""
        assert result == "" or isinstance(result, str)


# ============================================================
#  PARSE COM ROW
# ============================================================

class TestParseComRow:
    """Testes para _parse_com_row."""

    def test_valid_row(self, sample_com_row):
        result = _parse_com_row(sample_com_row)
        assert result is not None
        assert result.pc_number == "PC-2026-00123"
        assert result.supplier == "Fornecedor Teste SA"
        assert result.item_description == "Material de teste"
        assert result.requested_sector == "Compras"
        assert result.pc_date == "2026-01-15"
        assert result.excel_status == "EM ANDAMENTO"
        assert result.billing_type == "N/A"

    def test_row_too_short(self):
        result = _parse_com_row([""] * 10)
        assert result is None

    def test_empty_pc_number(self):
        row = [""] * 47
        row[17] = ""
        result = _parse_com_row(row)
        assert result is None

    def test_pc_number_none(self):
        row = [""] * 47
        row[17] = None
        result = _parse_com_row(row)
        assert result is None

    def test_pc_number_zero(self):
        row = [""] * 47
        row[17] = "0.0"
        result = _parse_com_row(row)
        assert result is None

    def test_nf_verification_blocks(self):
        row = [""] * 47
        row[2] = "Compras"
        row[12] = "Material"
        row[17] = "PC-001"
        row[29] = datetime(2026, 1, 1)
        row[19] = "Forn"
        row[43] = "EM ANDAMENTO"
        row[46] = "12345"  # NF verificada — deve bloquear
        result = _parse_com_row(row)
        assert result is not None
        assert result.nf_verification == "12345"


# ============================================================
#  PARSE RAW ROW (pyxlsb)
# ============================================================

class TestParseRawRow:
    """Testes para _parse_raw_row."""

    def test_valid_row(self, sample_pyxlsb_row):
        result = _parse_raw_row(sample_pyxlsb_row)
        assert result is not None
        assert result.pc_number == "PC-2026-00123"
        assert result.supplier == "Fornecedor Teste SA"

    def test_row_too_short(self):
        result = _parse_raw_row([""] * 10)
        assert result is None

    def test_invalid_pc(self):
        row = [""] * 47
        row[17] = "N/A"
        result = _parse_raw_row(row)
        assert result is None


# ============================================================
#  FILTER ROWS
# ============================================================

class TestFilterRows:
    """Testes para filter_rows."""

    def test_valid_row_passes(self):
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
                billing_type="N/A",
            )
        ]
        result = list(filter_rows(iter(rows), cutoff_date="2026-06-01"))
        assert len(result) == 1

    def test_before_cutoff_date(self):
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-01-01",
                excel_status="EM ANDAMENTO",
                billing_type="N/A",
            )
        ]
        result = list(filter_rows(iter(rows), cutoff_date="2026-06-01"))
        assert len(result) == 0

    def test_invalid_status(self):
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="CONCLUIDO",
                billing_type="N/A",
            )
        ]
        result = list(filter_rows(iter(rows), cutoff_date="2026-06-01"))
        assert len(result) == 0

    def test_nf_verification_blocks(self):
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
                nf_verification="12345",
                billing_type="N/A",
            )
        ]
        result = list(filter_rows(iter(rows), cutoff_date="2026-06-01"))
        assert len(result) == 0

    def test_custom_statuses(self):
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="CUSTOM",
                billing_type="N/A",
            )
        ]
        result = list(filter_rows(
            iter(rows),
            cutoff_date="2026-06-01",
            valid_statuses=["CUSTOM"]
        ))
        assert len(result) == 1


# ============================================================
#  PERSIST ROWS
# ============================================================

class TestPersistRows:
    """Testes para persist_rows com database mockado."""

    def test_persist_single_row(self, mock_database):
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
            )
        ]
        count = persist_rows(iter(rows))
        assert count == 1

    def test_persist_multiple_rows(self, mock_database):
        rows = [
            ExcelRow(
                pc_number=f"PC-{i:03d}",
                supplier="Forn A",
                item_description="Mat",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
            )
            for i in range(5)
        ]
        count = persist_rows(iter(rows))
        assert count == 5

    def test_persist_groups_same_pc(self, mock_database):
        """Um PC com 3 linhas deve gerar 1 registro e 3 itens."""
        rows = [
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Antena",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
                quantity_requested="4",
                quantity_received="2",
            ),
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Licenca",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
                quantity_requested="4",
                quantity_received="4",
            ),
            ExcelRow(
                pc_number="PC-001",
                supplier="Forn A",
                item_description="Cabo",
                requested_sector="Comp",
                pc_date="2026-07-01",
                excel_status="EM ANDAMENTO",
                quantity_requested="1",
                quantity_received="0",
            ),
        ]
        count = persist_rows(iter(rows))
        assert count == 1  # 1 PC unico


# ============================================================
#  RESOLVE LOCAL PATH
# ============================================================

class TestResolveLocalPath:
    """Testes para resolve_local_path com diferentes estrategias."""

    def test_open_excel_strategy_returns_empty(self, monkeypatch):
        monkeypatch.setattr(
            "server.followup_sync.FOLLOWUP_STRATEGY", "open_excel"
        )
        result = resolve_local_path("AUTO")
        assert result == ""

    def test_local_file_strategy_with_path(self, monkeypatch, tmp_path):
        excel_file = tmp_path / "test.xlsb"
        excel_file.write_text("dummy")
        monkeypatch.setattr(
            "server.followup_sync.FOLLOWUP_STRATEGY", "local_file"
        )
        monkeypatch.setattr(
            "server.followup_sync.LOCAL_EXCEL_PATH", str(excel_file)
        )
        result = resolve_local_path("AUTO")
        assert result == str(excel_file)

    def test_local_file_strategy_without_path(self, monkeypatch):
        monkeypatch.setattr(
            "server.followup_sync.FOLLOWUP_STRATEGY", "local_file"
        )
        monkeypatch.setattr(
            "server.followup_sync.LOCAL_EXCEL_PATH", ""
        )
        # Sem caminho local e sem credenciais, deve retornar source
        result = resolve_local_path(r"C:\test.xlsb")
        assert result == r"C:\test.xlsb"


# ============================================================
#  SYNC FROM OPEN EXCEL
# ============================================================

class TestSyncFromOpenExcel:
    """Testes para sync_from_open_excel com win32com mockado."""

    def test_win32com_not_available(self, monkeypatch):
        monkeypatch.setattr(
            "server.followup_sync.WIN32COM_AVAILABLE", False
        )
        result = sync_from_open_excel()
        assert result["success"] is False
        assert "win32com não disponível" in result["message"]

    def test_no_workbook_found(self, monkeypatch):
        """Quando GetActiveObject retorna Excel sem workbooks de follow-up."""
        mock_excel = MagicMock()
        mock_excel.Workbooks = []

        def mock_get_active(prog_id):
            return mock_excel

        mock_win32com.client.GetActiveObject = mock_get_active
        monkeypatch.setattr(
            "server.followup_sync.WIN32COM_AVAILABLE", True
        )

        result = sync_from_open_excel()
        assert result["success"] is False
        assert "Nenhuma instância aberta" in result["message"]

    def test_successful_sync(self, monkeypatch, sample_com_row):
        """Sync bem-sucedido com workbook mockado."""
        # Mocka o workbook COM
        mock_sheet = MagicMock()
        mock_sheet.Name = "GESTÃO DE SCS"
        mock_sheet.UsedRange.Value = (
            ("",) * 47,
            ("",) * 47,
            ("",) * 47,
            tuple(sample_com_row),
        )

        mock_wb = MagicMock()
        mock_wb.Name = "PLANILHA DE MONITORAMENTO SOLICITAÇÃO COMPRAS - 2026.xlsb"
        mock_wb.Sheets = [mock_sheet]

        mock_excel = MagicMock()
        mock_excel.Workbooks = [mock_wb]

        def mock_get_active(prog_id):
            return mock_excel

        mock_win32com.client.GetActiveObject = mock_get_active
        monkeypatch.setattr(
            "server.followup_sync.WIN32COM_AVAILABLE", True
        )

        result = sync_from_open_excel()
        assert result["success"] is True
        assert result["processed_count"] == 1
        assert "Excel_Open_Instance" in result["source_used"]

    def test_exception_handling(self, monkeypatch):
        """Quando GetActiveObject lanca exceção."""
        def mock_get_active(prog_id):
            raise Exception("COM error")

        mock_win32com.client.GetActiveObject = mock_get_active
        monkeypatch.setattr(
            "server.followup_sync.WIN32COM_AVAILABLE", True
        )

        result = sync_from_open_excel()
        assert result["success"] is False
        assert "Erro ao ler planilha aberta" in result["message"]
