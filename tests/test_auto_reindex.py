# ============================================================
#  tests/test_auto_reindex.py
#  Varredura incremental: agendamento (00:00/12:00), assinatura
#  de pastas, descoberta dinâmica de anos e regras de segurança.
# ============================================================
import os
import shutil
from datetime import datetime

from server import indexer
from server.auto_reindex import next_run_time
from server.indexer import (
    OrderIndexer,
    compute_folder_signature,
    discover_year_folders,
)


class TestNextRunTime:
    def test_antes_do_meio_dia(self):
        now = datetime(2026, 9, 10, 11, 59, 0)
        assert next_run_time(now, ("00:00", "12:00")) == \
            datetime(2026, 9, 10, 12, 0)

    def test_depois_do_meio_dia(self):
        now = datetime(2026, 9, 10, 12, 1, 0)
        assert next_run_time(now, ("00:00", "12:00")) == \
            datetime(2026, 9, 11, 0, 0)

    def test_virada_do_dia(self):
        now = datetime(2026, 9, 10, 23, 59, 0)
        assert next_run_time(now, ("00:00", "12:00")) == \
            datetime(2026, 9, 11, 0, 0)

    def test_exatamente_no_horario_vai_para_o_proximo(self):
        # Agora == 00:00 exato: não reexecuta o mesmo slot (evita loop)
        now = datetime(2026, 9, 10, 0, 0, 0)
        assert next_run_time(now, ("00:00", "12:00")) == \
            datetime(2026, 9, 10, 12, 0)


class TestDiscoverYearFolders:
    def test_descobre_so_pastas_de_ano(self, tmp_path, monkeypatch):
        (tmp_path / "PURCHASE ORDER 2026").mkdir()
        (tmp_path / "PURCHASE ORDER 2027").mkdir()
        (tmp_path / "OUTRA COISA").mkdir()
        (tmp_path / "PURCHASE ORDER 26").mkdir()
        (tmp_path / "arquivo.txt").write_text("x")
        monkeypatch.setattr(indexer, "BASE_ORDERS_DIR", str(tmp_path))
        found = discover_year_folders()
        assert [os.path.basename(p) for p in found] == [
            "PURCHASE ORDER 2026", "PURCHASE ORDER 2027",
        ]

    def test_diretorio_inacessivel_retorna_vazio(self, tmp_path,
                                                monkeypatch):
        monkeypatch.setattr(indexer, "BASE_ORDERS_DIR",
                            str(tmp_path / "nope"))
        assert discover_year_folders() == []


class TestComputeFolderSignature:
    def test_pasta_vazia(self, tmp_path):
        assert compute_folder_signature(str(tmp_path)) == "empty"

    def test_estavel_e_sensivel_a_conteudo(self, tmp_path):
        pdf = tmp_path / "doc.pdf"
        pdf.write_bytes(b"abc")
        sig1 = compute_folder_signature(str(tmp_path))
        assert compute_folder_signature(str(tmp_path)) == sig1
        pdf.write_bytes(b"abcd")
        assert compute_folder_signature(str(tmp_path)) != sig1

    def test_adicionar_pdf_muda(self, tmp_path):
        (tmp_path / "a.pdf").write_bytes(b"1")
        sig1 = compute_folder_signature(str(tmp_path))
        (tmp_path / "b.pdf").write_bytes(b"2")
        assert compute_folder_signature(str(tmp_path)) != sig1

    def test_pasta_inacessivel_none(self, tmp_path):
        assert compute_folder_signature(str(tmp_path / "nope")) is None


class TestScanIncremental:
    def _setup(self, monkeypatch, tmp_path):
        """Ano fake com 2 pastas; 'banco' simulado em memória."""
        ano_dir = tmp_path / "PURCHASE ORDER 2026"
        ano_dir.mkdir()
        p1 = ano_dir / "PC 0001-2026 - A"
        p2 = ano_dir / "PC 0002-2026 - B"
        p1.mkdir()
        p2.mkdir()
        (p1 / "doc.pdf").write_bytes(b"x")
        (p2 / "doc.pdf").write_bytes(b"y")
        monkeypatch.setattr(indexer, "discover_year_folders",
                            lambda: [str(ano_dir)])
        state = {"2026": {"PC 0001-2026 - A": "sig-velha"}}
        indexed, updated = [], []

        monkeypatch.setattr(indexer, "get_indexed_folders",
                            lambda year: dict(state.get(year, {})))

        def _update(name, sig):
            updated.append((name, sig))
            state.setdefault("2026", {})[name] = sig

        monkeypatch.setattr(indexer, "update_folder_signature", _update)
        idx = OrderIndexer()
        monkeypatch.setattr(idx, "index_folder",
                            lambda path: indexed.append(path) or True)
        monkeypatch.setattr(idx, "refresh_watchers", lambda: None)
        return idx, state, indexed, updated

    def test_nova_indexada_e_modificada_reindexada(self, monkeypatch,
                                                   tmp_path):
        idx, state, indexed, updated = self._setup(monkeypatch, tmp_path)
        result = idx.scan_incremental()
        assert any("PC 0001-2026 - A" in p for p in indexed)
        assert any("PC 0002-2026 - B" in p for p in indexed)
        assert result["success"] is True
        assert result["new"] == 1
        assert result["modified"] == 1

    def test_assinatura_igual_nao_reindexa(self, monkeypatch, tmp_path):
        idx, state, indexed, updated = self._setup(monkeypatch, tmp_path)
        p1 = str(tmp_path / "PURCHASE ORDER 2026" / "PC 0001-2026 - A")
        state["2026"]["PC 0001-2026 - A"] = \
            compute_folder_signature(p1)
        shutil.rmtree(tmp_path / "PURCHASE ORDER 2026" / "PC 0002-2026 - B")
        result = idx.scan_incremental()
        assert indexed == []
        assert result["modified"] == 0
        assert result["new"] == 0

    def test_orfao_detectado_mas_nao_removido(self, monkeypatch, tmp_path):
        idx, state, indexed, updated = self._setup(monkeypatch, tmp_path)
        state["2026"]["FANTASMA - 2026"] = "sig-x"
        result = idx.scan_incremental()
        assert result["orphans"] == 1
        assert state["2026"].get("FANTASMA - 2026") == "sig-x"

    def test_sem_pastas_de_ano_aborta(self, monkeypatch):
        monkeypatch.setattr(indexer, "discover_year_folders", lambda: [])
        result = OrderIndexer().scan_incremental()
        assert result["success"] is False
        assert result["reason"] == "no_year_folders"
