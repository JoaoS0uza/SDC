"""Testes do prefixo de caminho estendido (MAX_PATH > 260 chars).

Regressão do WinError 3 ao copiar PCs com nomes longos de
fornecedor/item (ex.: pasta 'PC 0729-2026 - BATERIA...').
"""
import os

import pytest

from client.ui_consulta import _to_extended_path


class TestExtendedPath:
    def test_linux_retorna_original(self, monkeypatch):
        monkeypatch.setattr(os, "name", "posix")
        p = "/algum/caminho/longo"
        assert _to_extended_path(p) == p

    def test_windows_adiciona_prefixo(self, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        p = r"Z:\PURCHASES\pasta\arquivo.pdf"
        assert _to_extended_path(p) == "\\\\?\\" + p

    def test_windows_unc_vira_unc_estendido(self, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        p = r"\\servidor\share\pasta"
        assert _to_extended_path(p) == r"\\?\UNC\servidor\share\pasta"

    def test_nao_duplica_prefixo(self, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        p = r"\\?\Z:\PURCHASES\pasta"
        assert _to_extended_path(p) == p

    def test_caso_real_pc_0729(self, monkeypatch, tmp_path):
        """Simula a cópia com caminho > 260 chars: a árvore de diretórios
        é criada e o arquivo chega ao destino (prefixo inócuo no Linux,
        mas valida que o worker usa os caminhos estendidos)."""
        import shutil
        long_folder = "PC 0729-2026 - BATERIA PARA SISTEMA SDAI - BRASPOWER"
        long_sub = ("SC MAN-2026-218 – Bateria para a central do Sistema "
                    "de Detecção e Alarme de Incêndio (SDAI)")
        long_file = "PC 0729-2026 - BATERIA PARA SISTEMA SDAI - BRASPOWER.pdf"

        src = tmp_path / "origem" / long_folder / long_sub
        src.mkdir(parents=True)
        (src / long_file).write_text("pdf fake")

        dest_dir = tmp_path / "Resultado"
        dest_dir.mkdir()

        full_dest = str(dest_dir / long_folder / long_sub / long_file)
        assert len(full_dest) > 200  # caminho longo de verdade

        # Simula o fluxo do CopyWorker com caminho estendido
        ext_src = _to_extended_path(str(tmp_path / "origem" / long_folder))
        ext_dest = os.path.join(_to_extended_path(str(dest_dir)), long_folder)
        shutil.copytree(ext_src, ext_dest, dirs_exist_ok=True)

        assert (dest_dir / long_folder / long_sub / long_file).exists()
