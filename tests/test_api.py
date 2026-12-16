# ============================================================
#  tests/test_api.py
#  Testes de integração para endpoints FastAPI.
#  Mocks pesados (watchdog, pywin32, SQLite) para rodar em qualquer SÓ.
# ============================================================

import pytest
from unittest.mock import MagicMock, patch

# Precisamos mockar as dependências pesadas ANTES de importar o app
@pytest.fixture(scope="module", autouse=True)
def mock_heavy_deps():
    """Mocka watchdog, pywin32 e indexer antes de importar server.main."""
    # Mocka módulos que podem não estar disponíveis
    mock_watchdog = MagicMock()
    mock_watchdog.observers = MagicMock()
    mock_watchdog.events = MagicMock()

    mock_pywin32 = MagicMock()

    # Injeta os mocks no sys.modules
    import sys
    sys.modules["watchdog"] = mock_watchdog
    sys.modules["watchdog.observers"] = mock_watchdog.observers
    sys.modules["watchdog.events"] = mock_watchdog.events
    sys.modules["win32com"] = mock_pywin32
    sys.modules["win32com.client"] = mock_pywin32

    # Mocka o indexer para não tentar acessar pastas Z:
    mock_indexer = MagicMock()
    mock_indexer.index_manager = MagicMock()
    mock_indexer.index_manager.start = MagicMock()
    mock_indexer.index_manager.stop = MagicMock()
    mock_indexer.full_reindex = MagicMock(return_value={"indexed_count": 42})
    sys.modules["server.indexer"] = mock_indexer

    # Mocka followup_sync
    mock_sync = MagicMock()
    mock_sync.sync_from_excel = MagicMock(return_value={
        "success": True,
        "processed_count": 10,
        "message": "Sync OK",
        "sheet_used": "test.xlsb"
    })
    sys.modules["server.followup_sync"] = mock_sync

    yield

    # Cleanup
    for mod in ["watchdog", "watchdog.observers", "watchdog.events",
                "win32com", "win32com.client", "server.indexer", "server.followup_sync"]:
        sys.modules.pop(mod, None)


@pytest.fixture
def mock_db_functions(monkeypatch):
    """Mocka funções do database do servidor."""
    def mock_get_db():
        return MagicMock()

    def mock_search_orders_fts(q, stype, limit):
        return [
            {
                "supplier": "Forn Teste",
                "folder_name": "PC-2026-001 - Forn Teste",
                "pc_number": "001",
                "year": "2026",
                "full_path": r"Z:\test\001",
                "material": "Aco"
            }
        ]

    def mock_get_order_count():
        return 1234

    def mock_get_followup_list(filter_type):
        return [
            {
                "pc_number": "PC-001",
                "supplier": "Forn A",
                "fu_status": "Pendente",
                "promised_date": "2026-02-01",
            }
        ]

    def mock_add_followup_tratativa(**kwargs):
        return True

    def mock_get_followup_history(pc_number):
        return [
            {
                "pc_number": pc_number,
                "user_windows": "testuser",
                "fu_status": "Pendente",
                "observation": "Teste",
                "created_at": "2026-01-01T00:00:00"
            }
        ]

    def mock_check_user_access(username):
        if username in ("testuser", "adminuser"):
            return {"success": True, "windows_user": username, "role": "user" if username == "testuser" else "admin"}
        return {"success": False}

    def mock_user_exists(username):
        return username in ("testuser", "adminuser")

    def mock_add_admin_user(username):
        return {"success": True, "message": f"{username} promovido a admin"}

    def mock_get_all_users():
        return [
            {"windows_user": "testuser", "role": "user", "created_at": "2026-01-01"},
            {"windows_user": "adminuser", "role": "admin", "created_at": "2026-01-01"},
        ]

    def mock_get_config():
        return {}

    def mock_set_config(**kwargs):
        pass

    monkeypatch.setattr("server.database.get_db", mock_get_db)
    monkeypatch.setattr("server.database.search_orders_fts", mock_search_orders_fts)
    monkeypatch.setattr("server.database.get_order_count", mock_get_order_count)
    monkeypatch.setattr("server.database.get_followup_list", mock_get_followup_list)
    monkeypatch.setattr("server.database.add_followup_tratativa", mock_add_followup_tratativa)
    monkeypatch.setattr("server.database.get_followup_history", mock_get_followup_history)
    monkeypatch.setattr("server.database.check_user_access", mock_check_user_access)
    monkeypatch.setattr("server.database.user_exists", mock_user_exists)
    monkeypatch.setattr("server.database.add_admin_user", mock_add_admin_user)
    monkeypatch.setattr("server.database.get_all_users", mock_get_all_users)
    monkeypatch.setattr("server.database.get_config", mock_get_config)
    monkeypatch.setattr("server.database.set_config", mock_set_config)


@pytest.fixture
def client(mock_db_functions):
    """Cria TestClient do FastAPI com todas as dependências mockadas."""
    from fastapi.testclient import TestClient
    from server.main import app
    return TestClient(app)


# ============================================================
#  ENDPOINTS PUBLICOS
# ============================================================

class TestPublicEndpoints:
    """Testes para endpoints que não requerem autenticação."""

    def test_health_check(self, client):
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "version" in data
        assert "indexed_orders" in data

    def test_version(self, client):
        response = client.get("/api/version")
        assert response.status_code == 200
        data = response.json()
        assert "version" in data
        assert "build" in data

    def test_config(self, client):
        response = client.get("/api/config")
        assert response.status_code == 200
        data = response.json()
        assert "server_ip" in data
        assert "port" in data


# ============================================================
#  ENDPOINTS PROTEGIDOS (AUTH)
# ============================================================

class TestAuthEndpoints:
    """Testes para endpoints que requerem header X-Windows-User."""

    def test_search_missing_header(self, client):
        response = client.get("/api/search?q=test")
        assert response.status_code == 401

    def test_search_valid(self, client):
        response = client.get(
            "/api/search?q=fornecedor&type=supplier&limit=10",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["supplier"] == "Forn Teste"

    def test_search_empty_query(self, client):
        response = client.get(
            "/api/search?q=",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 400

    def test_followup_list(self, client):
        response = client.get(
            "/api/followup?filter_type=Todos",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_followup_add(self, client):
        response = client.post(
            "/api/followup",
            json={
                "pc_number": "PC-001",
                "user_windows": "testuser",
                "status": "Concluido",
                "observation": "Entregue",
            },
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    def test_followup_history(self, client):
        response = client.get(
            "/api/followup/PC-001/history",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert data[0]["pc_number"] == "PC-001"

    def test_user_me(self, client):
        response = client.get(
            "/api/user/me",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["windows_user"] == "testuser"
        assert data["role"] == "user"


# ============================================================
#  ENDPOINTS ADMIN
# ============================================================

class TestAdminEndpoints:
    """Testes para endpoints restritos a admin."""

    def test_admin_users_as_user(self, client):
        response = client.get(
            "/api/admin/users",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 403

    def test_admin_users_as_admin(self, client):
        response = client.get(
            "/api/admin/users",
            headers={"X-Windows-User": "adminuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 2

    def test_admin_add_user_as_admin(self, client):
        response = client.post(
            "/api/admin/user?windows_user=testuser",
            headers={"X-Windows-User": "adminuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    def test_admin_add_user_nonexistent(self, client):
        response = client.post(
            "/api/admin/user?windows_user=ghostuser",
            headers={"X-Windows-User": "adminuser"}
        )
        assert response.status_code == 400

    def test_admin_reindex_as_admin(self, client):
        response = client.post(
            "/api/admin/reindex",
            headers={"X-Windows-User": "adminuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["started"] is True
        assert data["scope"] == "todos os anos"
        assert "message" in data

    def test_admin_reindex_por_ano(self, client):
        response = client.post(
            "/api/admin/reindex",
            json={"years": ["2021"]},
            headers={"X-Windows-User": "adminuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["scope"] == "2021"

    def test_admin_reindex_ano_invalido_rejeitado(self, client):
        response = client.post(
            "/api/admin/reindex",
            json={"years": ["1997"]},
            headers={"X-Windows-User": "adminuser"}
        )
        assert response.status_code == 400


# ============================================================
#  SYNC
# ============================================================

class TestSyncEndpoint:
    """Testes para endpoint de sincronização."""

    def test_sync_as_user(self, client):
        response = client.post(
            "/api/sync",
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["processed_count"] == 10


# ============================================================
#  VALIDAÇÃO
# ============================================================

class TestValidation:
    """Testes para erros de validação do Pydantic."""

    def test_followup_add_missing_field(self, client):
        response = client.post(
            "/api/followup",
            json={"pc_number": "PC-001"},  # faltam campos obrigatórios
            headers={"X-Windows-User": "testuser"}
        )
        assert response.status_code == 422
        data = response.json()
        assert "detail" in data
