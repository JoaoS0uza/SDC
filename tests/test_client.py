# ============================================================
#  tests/test_client.py
#  Testes para client: database local SQLite, api_client logica.
# ============================================================

import os
import sys
import json
import tempfile
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

# ============================================================
#  DATABASE LOCAL (SQLite puro — funciona em qualquer SÓ)
# ============================================================

from client.database import LocalDatabase


class TestLocalDatabase:
    """Testes para o banco local SQLite do cliente."""

    @pytest.fixture
    def db(self, temp_dir, monkeypatch):
        """Cria uma instância de LocalDatabase com caminhos temporarios."""
        # Mocka LOCAL_APP_DIR para usar temp_dir
        import client.database as db_module
        monkeypatch.setattr(db_module, "DB_DIR", str(temp_dir / "db"))
        monkeypatch.setattr(db_module, "QUEUE_DB", str(temp_dir / "db" / "queue.db"))
        monkeypatch.setattr(db_module, "INDEX_DB", str(temp_dir / "db" / "index.db"))

        # Cria nova instância com caminhos mockados
        instance = LocalDatabase()
        yield instance
        instance.close()

    # --- Fila Persistente ---

    def test_enqueue_and_get_pending(self, db):
        db.enqueue("/api/followup", {"pc_number": "PC-001", "status": "Pendente"})
        pending = db.get_pending(limit=10)
        assert len(pending) == 1
        assert pending[0]["payload"]["pc_number"] == "PC-001"

    def test_get_pending_count(self, db):
        assert db.get_pending_count() == 0
        db.enqueue("/api/test", {"key": "value"})
        assert db.get_pending_count() == 1

    def test_mark_synced(self, db):
        db.enqueue("/api/test", {"key": "value"})
        pending = db.get_pending(limit=10)
        db.mark_synced(pending[0]["id"])
        assert db.get_pending_count() == 0

    def test_mark_failed(self, db):
        db.enqueue("/api/test", {"key": "value"})
        pending = db.get_pending(limit=10)
        db.mark_failed(pending[0]["id"])
        # Ainda deve estar na fila (retry_count incrementado)
        assert db.get_pending_count() == 1
        item = db.get_pending(limit=10)[0]
        assert item["retry_count"] == 1

    def test_pending_limit(self, db):
        for i in range(5):
            db.enqueue("/api/test", {"n": i})
        pending = db.get_pending(limit=3)
        assert len(pending) == 3

    def test_pending_retry_exhausted(self, db):
        db.enqueue("/api/test", {"key": "value"})
        pending = db.get_pending(limit=10)
        item_id = pending[0]["id"]
        for _ in range(10):
            db.mark_failed(item_id)
        # Depois de 10 retries, não deve mais aparecer em get_pending
        assert db.get_pending_count() == 0

    # --- Índice Local ---

    def test_upsert_local_order(self, db):
        db.upsert_local_order(
            pc_number="PC-001",
            year="2026",
            supplier="Forn A",
            folder_name="PC-2026-001 - Forn A",
            full_path=r"Z:\test\PC-2026-001",
        )
        assert db.get_local_count() == 1

    def test_search_local_supplier(self, db):
        db.upsert_local_order(
            pc_number="PC-001",
            year="2026",
            supplier="Fornecedor Alpha",
            folder_name="PC-2026-001 - Fornecedor Alpha",
            full_path=r"Z:\test\001",
        )
        db.upsert_local_order(
            pc_number="PC-002",
            year="2026",
            supplier="Fornecedor Beta",
            folder_name="PC-2026-002 - Fornecedor Beta",
            full_path=r"Z:\test\002",
        )
        results = db.search_local("Alpha", search_type="supplier", limit=10)
        assert len(results) == 1
        assert results[0]["supplier"] == "Fornecedor Alpha"

    def test_search_local_order(self, db):
        db.upsert_local_order(
            pc_number="PC-999",
            year="2025",
            supplier="Forn X",
            folder_name="PC-2025-999 - Forn X",
            full_path=r"Z:\test\999",
        )
        results = db.search_local("999", search_type="order", limit=10)
        assert len(results) == 1
        assert results[0]["pc_number"] == "PC-999"

    def test_search_local_material(self, db):
        # Material search usa FTS5 — precisa de pdf_content
        db.upsert_local_order(
            pc_number="PC-003",
            year="2026",
            supplier="Forn C",
            folder_name="PC-2026-003 - Forn C",
            full_path=r"Z:\test\003",
            pdf_content="Aco inox 304 laminado",
        )
        results = db.search_local("inox", search_type="material", limit=10)
        assert len(results) >= 1

    def test_clear_local_index(self, db):
        db.upsert_local_order(
            pc_number="PC-001",
            year="2026",
            supplier="Forn A",
            folder_name="PC-2026-001",
            full_path=r"Z:\test",
        )
        assert db.get_local_count() == 1
        db.clear_local_index()
        assert db.get_local_count() == 0

    def test_upsert_conflict(self, db):
        # Insere e depois atualiza o mesmo folder_name
        db.upsert_local_order(
            pc_number="PC-001",
            year="2026",
            supplier="Forn A",
            folder_name="PC-2026-001 - Forn A",
            full_path=r"Z:\test\001",
        )
        db.upsert_local_order(
            pc_number="PC-001-REV",
            year="2026",
            supplier="Forn A Rev",
            folder_name="PC-2026-001 - Forn A",
            full_path=r"Z:\test\001-rev",
        )
        results = db.search_local("001", search_type="order", limit=10)
        assert len(results) == 1
        assert results[0]["pc_number"] == "PC-001-REV"


# ============================================================
#  API CLIENT (logica pura, sem rede)
# ============================================================

class TestApiClientLogic:
    """Testes de logica do ApiClient sem depender de rede ou PyQt6."""

    @pytest.fixture
    def client(self, monkeypatch, temp_dir):
        """Cria instância de ApiClient com mocks."""
        monkeypatch.setenv("USERNAME", "testuser")
        monkeypatch.setenv("LOCALAPPDATA", str(temp_dir))

        # Mocka SERVER_CONFIG_PATH para não existir
        import client.api_client as api_module
        monkeypatch.setattr(api_module, "SERVER_CONFIG_PATH", str(temp_dir / "no_server_config.json"))

        from client.api_client import ApiClient
        return ApiClient(timeout=2)

    def test_discover_server_fallback(self, client):
        """Sem server_config.json, deve usar DEFAULT_SERVER_URL."""
        assert client.server_url == "http://localhost:8000"

    def test_windows_user_from_env(self, client):
        assert client.windows_user == "testuser"

    def test_is_online_false_when_no_client(self, client):
        # Sem httpx instalado ou client None, deve retornar False
        if client._client is None:
            assert client.is_online(force_check=True) is False

    def test_api_error_dataclass(self):
        from client.api_client import ApiError
        err = ApiError(message="Timeout", category="timeout")
        assert err.message == "Timeout"
        assert err.category == "timeout"
        assert str(err) == "Timeout"  # herda de Exception


# ============================================================
#  CONFIG
# ============================================================

class TestClientConfig:
    """Testes para client/config.py."""

    def test_default_dest_dir(self):
        from client.config import DEFAULT_DEST_DIR
        assert "PURCHASES" in DEFAULT_DEST_DIR
        assert "Resultado" in DEFAULT_DEST_DIR

    def test_local_app_dir(self):
        from client.config import LOCAL_APP_DIR
        assert "SNF_ConsultaPCs" in LOCAL_APP_DIR

    def test_server_config_path(self):
        from client.config import SERVER_CONFIG_PATH
        assert "server_config.json" in SERVER_CONFIG_PATH

    def test_default_server_url(self):
        from client.config import DEFAULT_SERVER_URL
        assert DEFAULT_SERVER_URL == "http://localhost:8000"
