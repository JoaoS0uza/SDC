"""Testes do ciclo de vida COM na sincronização do Excel aberto.

Regressão do bug: _find_open_workbook chamava CoUninitialize no
finally, matando o apartamento COM antes do workbook ser usado
(erro "<unknown>.Sheets" na primeira sincronização).

Simula win32com/pythoncom com dublês — roda em Linux.
"""
import sys
import types

import pytest

from server import followup_sync


class FakePythoncom(types.ModuleType):
    """Conta chamadas de CoInitialize/CoUninitialize."""

    def __init__(self):
        super().__init__("pythoncom")
        self.init_count = 0
        self.uninit_count = 0

    def CoInitialize(self):
        self.init_count += 1

    def CoUninitialize(self):
        self.uninit_count += 1


class FakeSheet:
    def __init__(self, name):
        self.Name = name


class FakeUsedRange:
    Value = None  # sem linhas — só queremos chegar até a leitura


class FakeWorkbook:
    def __init__(self, name, sheets):
        self.Name = name
        self.Sheets = list(sheets)


class FakeExcel:
    def __init__(self, workbooks):
        self.Workbooks = workbooks


class FakeWin32comClient:
    def __init__(self, excel):
        self._excel = excel

    def GetActiveObject(self, prog_id):
        assert prog_id == "Excel.Application"
        return self._excel


@pytest.fixture()
def fake_com(monkeypatch):
    """Instala dublês de pythoncom e win32com no módulo de sync."""
    fake_pythoncom = FakePythoncom()
    wb = FakeWorkbook(
        "MONITORAMENTO DE SOLICITAÇÃO.xlsb",
        [FakeSheet("GESTÃO DE SCS")],
    )
    excel = FakeExcel([wb])
    fake_client = FakeWin32comClient(excel)

    fake_win32com = types.SimpleNamespace(client=fake_client)

    monkeypatch.setitem(sys.modules, "pythoncom", fake_pythoncom)
    monkeypatch.setattr(followup_sync, "WIN32COM_AVAILABLE", True)
    monkeypatch.setattr(followup_sync, "win32com", fake_win32com, raising=False)
    return fake_pythoncom, wb


class TestComApartmentLifetime:
    def test_workbook_sobrevive_apos_find(self, fake_com):
        """Regressão: o workbook precisa continuar utilizável depois
        de _find_open_workbook retornar (sem CoUninitialize no meio)."""
        fake_pythoncom, wb = fake_com
        import pythoncom
        pythoncom.CoInitialize()  # o caller é dono do apartamento
        found = followup_sync._find_open_workbook()
        assert found is wb
        # O apartamento NÃO pode ter sido encerrado pelo helper
        assert pythoncom.uninit_count == 0
        # E o objeto ainda responde (Sheets acessível)
        assert found.Sheets[0].Name == "GESTÃO DE SCS"

    def test_apartamento_balanceado_no_sync(self, fake_com, monkeypatch):
        """sync_from_open_excel abre e fecha o apartamento exatamente
        uma vez (quem inicializa é quem finaliza)."""
        fake_pythoncom, _ = fake_com
        # Evita escrita real no banco durante o teste
        monkeypatch.setattr(followup_sync, "persist_rows", lambda rows: 0)
        followup_sync.sync_from_open_excel()
        assert fake_pythoncom.init_count == fake_pythoncom.uninit_count
        assert fake_pythoncom.init_count >= 1

    def test_workbook_encontrado_por_aba(self, monkeypatch):
        fake_pythoncom = FakePythoncom()
        wb = FakeWorkbook("QualquerNome.xlsb", [FakeSheet("GESTÃO DE SCS")])
        excel = FakeExcel([wb])
        fake_win32com = types.SimpleNamespace(client=FakeWin32comClient(excel))
        monkeypatch.setitem(sys.modules, "pythoncom", fake_pythoncom)
        monkeypatch.setattr(followup_sync, "WIN32COM_AVAILABLE", True)
        monkeypatch.setattr(followup_sync, "win32com", fake_win32com, raising=False)
        import pythoncom
        pythoncom.CoInitialize()
        assert followup_sync._find_open_workbook() is wb
        assert pythoncom.uninit_count == 0
