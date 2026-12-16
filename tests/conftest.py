# ============================================================
#  tests/conftest.py
#  Fixtures e configurações compartilhadas entre os testes.
# ============================================================

import os
import sys
import tempfile
import pytest
from pathlib import Path

# Garante que o projeto esta no path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def temp_dir():
    """Cria um diretório temporário e o remove após o teste."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture
def mock_env_user(monkeypatch):
    """Define um usuário Windows mockado para testes."""
    monkeypatch.setenv("USERNAME", "testuser")
    monkeypatch.setenv("LOCALAPPDATA", str(tempfile.gettempdir()))


@pytest.fixture
def sample_order_data():
    """Retorna dados de exemplo de uma ordem de compra."""
    return {
        "pc_number": "PC-2026-00123",
        "year": "2026",
        "supplier": "Fornecedor Teste SA",
        "folder_name": "PC-2026-00123 - Fornecedor Teste SA",
        "full_path": r"Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2026\PC-2026-00123 - Fornecedor Teste SA",
        "requested_sector": "Compras",
        "pc_date": "2026-01-15",
        "item_description": "Material de teste",
        "excel_status": "EM ANDAMENTO",
        "fu_status": "Pendente",
        "promised_date": "2026-02-01",
        "reminder_date": "2026-01-25",
        "last_user": "testuser",
        "last_update": "2026-01-20T10:00:00",
        "last_obs": "Observação de teste",
    }
