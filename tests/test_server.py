# ============================================================
#  tests/test_server.py
#  Testes para server: models, folder_parsers, auth.
# ============================================================

import pytest
from datetime import datetime

# --- folder_parsers (puro, sem deps externas) ---
from server.folder_parsers import (
    parse_folder_name,
    ParsedFolder,
    PcFolderParser,
    PoFolderParser,
    PoAltFolderParser,
    FallbackFolderParser,
)

# --- models (pydantic, puro) ---
from server.models import (
    SearchRequest,
    SearchResult,
    FollowUpRecord,
    FollowUpHistoryEntry,
    FollowUpAddRequest,
    SyncResult,
    UserPermission,
    HealthCheck,
    ServerConfig,
)


# ============================================================
#  FOLDER PARSERS
# ============================================================

class TestPcFolderParser:
    """Testes para parser de formato 'PC XXXX-YYYY - ... - Fornecedor'."""

    @pytest.fixture
    def parser(self):
        return PcFolderParser()

    def test_parse_standard_format(self, parser):
        result = parser.parse("PC 1234-2026 - Material - Fornecedor Teste SA")
        assert result == ParsedFolder("1234", "2026", "Fornecedor Teste SA")

    def test_parse_no_spaces(self, parser):
        result = parser.parse("PC1234-2026-Fornecedor Teste SA")
        assert result == ParsedFolder("1234", "2026", "Fornecedor Teste SA")

    def test_parse_multiple_dashes(self, parser):
        result = parser.parse("PC 00123-2025 - Item A - Item B - Fornecedor X")
        assert result == ParsedFolder("00123", "2025", "Fornecedor X")

    def test_parse_no_match(self, parser):
        result = parser.parse("Random Folder Name")
        assert result is None

    def test_parse_empty_string(self, parser):
        result = parser.parse("")
        assert result is None


class TestPoFolderParser:
    """Testes para parser de formato 'PO YYYY - XXXX - ... - Fornecedor'."""

    @pytest.fixture
    def parser(self):
        return PoFolderParser()

    def test_parse_standard(self, parser):
        result = parser.parse("PO 2026 - 1234 - Material - Fornecedor Y")
        assert result == ParsedFolder("1234", "2026", "Fornecedor Y")

    def test_parse_no_supplier(self, parser):
        result = parser.parse("PO 2026 - 1234")
        assert result == ParsedFolder("1234", "2026", "1234")

    def test_parse_no_match(self, parser):
        result = parser.parse("PC 1234-2026 - Fornecedor")
        assert result is None


class TestPoAltFolderParser:
    """Testes para parser de formato alternativo 'PO XXX-YYYY-ZZZ ...'."""

    @pytest.fixture
    def parser(self):
        return PoAltFolderParser()

    def test_parse_alt_format(self, parser):
        result = parser.parse("PO ABC-2026-1234 - Material - Fornecedor Z")
        assert result == ParsedFolder("1234", "2026", "Fornecedor Z")

    def test_parse_no_match(self, parser):
        result = parser.parse("Random")
        assert result is None


class TestFallbackFolderParser:
    """Testes para parser de fallback."""

    @pytest.fixture
    def parser(self):
        return FallbackFolderParser()

    def test_extracts_year(self, parser):
        result = parser.parse("Random Folder 2026 Name")
        assert result.year == "2026"
        assert result.supplier == "Random Folder 2026 Name"

    def test_no_year(self, parser):
        result = parser.parse("No Year Here")
        assert result.year == ""

    def test_numero_de_pc_nao_vira_ano(self, parser):
        """'PC 0335-2024 ...': 0335 é número da PC, não ano."""
        result = parser.parse("PC 0335-2024 ROLAMENTOS - ROLTEK")
        assert result.year == "2024"
        assert result.pc_number == ""

    def test_sem_ano_plausivel(self, parser):
        """'PC 0099 ...': sem ano 19xx/20xx, year deve ficar vazio."""
        result = parser.parse("PC 0099 - SV FOTOS E VIDEO - MYLENA")
        assert result.year == ""
        assert result.supplier == "PC 0099 - SV FOTOS E VIDEO - MYLENA"


class TestParseFolderName:
    """Testes para a função principal de parsing com chain de parsers."""

    def test_pc_format_priority(self):
        result = parse_folder_name("PC 1234-2026 - Material - Fornecedor A")
        assert result.pc_number == "1234"
        assert result.year == "2026"
        assert result.supplier == "Fornecedor A"

    def test_po_format_fallback(self):
        result = parse_folder_name("PO 2026 - 5678 - Fornecedor B")
        assert result.pc_number == "5678"
        assert result.year == "2026"
        assert result.supplier == "Fornecedor B"

    def test_fallback_for_unknown(self):
        result = parse_folder_name("Something Else 2024")
        assert result.year == "2024"
        assert result.supplier == "Something Else 2024"

    def test_custom_parsers_override(self):
        custom = [FallbackFolderParser()]
        result = parse_folder_name("PC 1234-2026 - Fornecedor", parsers=custom)
        assert result.year == "2026"  # Fallback ainda extrai ano


# ============================================================
#  MODELS (Pydantic)
# ============================================================

class TestSearchRequest:
    """Testes de validação do schema SearchRequest."""

    def test_valid_default(self):
        req = SearchRequest(query="fornecedor")
        assert req.query == "fornecedor"
        assert req.search_type == "supplier"
        assert req.limit == 500

    def test_valid_material(self):
        req = SearchRequest(query="aco", search_type="material", limit=100)
        assert req.search_type == "material"
        assert req.limit == 100

    def test_invalid_search_type(self):
        with pytest.raises(Exception):  # pydantic.ValidationError
            SearchRequest(query="test", search_type="invalid")

    def test_empty_query(self):
        with pytest.raises(Exception):
            SearchRequest(query="")

    def test_query_too_long(self):
        with pytest.raises(Exception):
            SearchRequest(query="x" * 201)

    def test_limit_out_of_range(self):
        with pytest.raises(Exception):
            SearchRequest(query="test", limit=0)
        with pytest.raises(Exception):
            SearchRequest(query="test", limit=1001)


class TestSearchResult:
    """Testes do schema SearchResult."""

    def test_valid(self):
        result = SearchResult(
            supplier="Forn A",
            folder_name="PC-2026-001",
            pc_number="001",
            year="2026",
            full_path=r"Z:\test",
        )
        assert result.material == ""  # default

    def test_with_material(self):
        result = SearchResult(
            supplier="Forn A",
            folder_name="PC-2026-001",
            pc_number="001",
            year="2026",
            full_path=r"Z:\test",
            material="Aco",
        )
        assert result.material == "Aco"


class TestFollowUpRecord:
    """Testes do schema FollowUpRecord."""

    def test_defaults(self):
        record = FollowUpRecord(pc_number="PC-001")
        assert record.fu_status == "Pendente"
        assert record.promised_date == ""

    def test_full(self, sample_order_data):
        record = FollowUpRecord(**sample_order_data)
        assert record.pc_number == "PC-2026-00123"
        assert record.excel_status == "EM ANDAMENTO"


class TestFollowUpAddRequest:
    """Testes do schema FollowUpAddRequest."""

    def test_valid(self):
        req = FollowUpAddRequest(
            pc_number="PC-001",
            user_windows="testuser",
            status="Concluido",
            observation="Entregue",
        )
        assert req.promised_date == ""


class TestSyncResult:
    """Testes do schema SyncResult."""

    def test_success(self):
        result = SyncResult(success=True, processed_count=42, message="OK")
        assert result.processed_count == 42


class TestUserPermission:
    """Testes do schema UserPermission."""

    def test_default_role(self):
        user = UserPermission(windows_user="testuser")
        assert user.role == "user"

    def test_admin_role(self):
        user = UserPermission(windows_user="admin", role="admin")
        assert user.role == "admin"


class TestHealthCheck:
    """Testes do schema HealthCheck."""

    def test_valid(self):
        hc = HealthCheck(
            status="ok",
            version="2.0.0",
            database="sqlite",
            server_time=datetime.now().isoformat(),
        )
        assert hc.indexed_orders == 0


class TestServerConfig:
    """Testes do schema ServerConfig."""

    def test_valid(self):
        cfg = ServerConfig(
            server_ip="192.168.1.100",
            port=8000,
            last_updated=datetime.now().isoformat(),
        )
        assert cfg.port == 8000


# ============================================================
#  AUTH
# ============================================================

class TestAuthDependencies:
    """Testes para auth.py com mock do database."""

    @pytest.fixture(autouse=True)
    def mock_db(self, monkeypatch):
        """Mocka funções do database para não depender de SQLite real."""
        def mock_check_user_access(username: str):
            if username == "validuser":
                return {"success": True, "windows_user": username, "role": "user"}
            if username == "adminuser":
                return {"success": True, "windows_user": username, "role": "admin"}
            return {"success": False}

        def mock_add_admin_user(username: str):
            return {"success": True, "message": f"{username} promovido"}

        monkeypatch.setattr("server.auth.check_user_access", mock_check_user_access)
        monkeypatch.setattr("server.auth.add_admin_user", mock_add_admin_user)

    @pytest.mark.asyncio
    async def test_get_current_user_valid(self):
        from server.auth import get_current_user
        result = await get_current_user("validuser")
        assert result["windows_user"] == "validuser"
        assert result["role"] == "user"

    @pytest.mark.asyncio
    async def test_get_current_user_missing_header(self):
        from server.auth import get_current_user
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user(None)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_get_current_user_unauthorized(self):
        from server.auth import get_current_user
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user("unknown")
        assert exc_info.value.status_code == 403

    @pytest.mark.asyncio
    async def test_require_admin_success(self):
        from server.auth import require_admin
        result = await require_admin("adminuser")
        assert result["role"] == "admin"

    @pytest.mark.asyncio
    async def test_require_admin_forbidden(self):
        from server.auth import require_admin
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            await require_admin("validuser")
        assert exc_info.value.status_code == 403
