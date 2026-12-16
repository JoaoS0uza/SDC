# ============================================================
#  tests/test_indexer_scoped.py
#  Reindex por escopo de ano + handler on_moved do watchdog.
# ============================================================
from types import SimpleNamespace

from server import indexer
from server.indexer import (
    OrderEventHandler,
    OrderIndexer,
    resolve_year_folders,
)

PASTAS_FAKE = [
    "Z:/PURCHASES/001 - PURCHASE ORDERS/PURCHASE ORDER 2021",
    "Z:/PURCHASES/001 - PURCHASE ORDERS/PURCHASE ORDER 2019",
]


class TestResolveYearFolders:
    def test_sem_escopo_retorna_todos(self, monkeypatch):
        monkeypatch.setattr(indexer, "discover_year_folders",
                            lambda: list(PASTAS_FAKE))
        assert resolve_year_folders(None) == PASTAS_FAKE
        assert resolve_year_folders([]) == PASTAS_FAKE

    def test_escopo_filtra_anos(self, monkeypatch):
        monkeypatch.setattr(indexer, "discover_year_folders",
                            lambda: list(PASTAS_FAKE))
        pastas = resolve_year_folders(["2019", "2021"])
        assert len(pastas) == 2
        assert all(p.rsplit(" ", 1)[-1] in ("2019", "2021") for p in pastas)

    def test_ano_invalido_ignorado(self, monkeypatch):
        monkeypatch.setattr(indexer, "discover_year_folders",
                            lambda: list(PASTAS_FAKE))
        assert resolve_year_folders(["1997"]) == []


class TestFullReindexScoped:
    def test_reindex_por_ano(self, monkeypatch):
        monkeypatch.setattr(indexer, "discover_year_folders",
                            lambda: list(PASTAS_FAKE))
        idx = OrderIndexer()
        chamadas = []
        monkeypatch.setattr(
            idx, "index_directory",
            lambda pasta, stop_event=None: chamadas.append(pasta) or 1,
        )
        result = idx.full_reindex(years=["2021"])
        assert result["success"] is True
        assert result["indexed_count"] == 1
        assert result["scope"] == ["2021"]
        assert len(chamadas) == 1
        assert chamadas[0].endswith("2021")

    def test_escopo_vazio_falha(self, monkeypatch):
        monkeypatch.setattr(indexer, "discover_year_folders",
                            lambda: list(PASTAS_FAKE))
        idx = OrderIndexer()
        result = idx.full_reindex(years=["1997"])
        assert result["success"] is False
        assert result["indexed_count"] == 0


class TestOrderEventHandlerMoved:
    def _handler(self, monkeypatch):
        upserted, deleted = [], []
        monkeypatch.setattr(indexer, "upsert_order",
                            lambda *a: upserted.append(a))
        monkeypatch.setattr(indexer, "delete_order_by_folder",
                            lambda n: deleted.append(n))
        return OrderEventHandler(OrderIndexer()), upserted, deleted

    def test_on_moved_remove_origem_e_indexa_destino(
        self, monkeypatch, tmp_path
    ):
        handler, upserted, deleted = self._handler(monkeypatch)
        src = tmp_path / "PC 0001-2026 - Antigo"
        dst = tmp_path / "2026-0001 - Novo Nome"
        src.mkdir()
        dst.mkdir()
        event = SimpleNamespace(is_directory=True,
                                src_path=str(src), dest_path=str(dst))
        handler.on_moved(event)
        assert "PC 0001-2026 - Antigo" in deleted
        assert len(upserted) == 1
        assert upserted[0][3] == "2026-0001 - Novo Nome"

    def test_on_moved_ignora_arquivo(self, monkeypatch):
        handler, upserted, deleted = self._handler(monkeypatch)
        event = SimpleNamespace(is_directory=False,
                                src_path="a.pdf", dest_path="b.pdf")
        handler.on_moved(event)
        assert upserted == []
        assert deleted == []

    def test_on_created_indexa_pasta(self, monkeypatch, tmp_path):
        handler, upserted, _ = self._handler(monkeypatch)
        pasta = tmp_path / "PC 0002-2026 - Teste"
        pasta.mkdir()
        event = SimpleNamespace(is_directory=True, src_path=str(pasta))
        handler.on_created(event)
        assert len(upserted) == 1
