# ============================================================
#  folder_parsers.py
#  Strategy Pattern para parsear nomes de pastas de ordens de compra.
#
#  Refatoração de A4: substitui a máquina de estados ad-hoc
#  parse_folder_name por parsers especializados com Protocol.
# ============================================================

import re
from typing import Protocol, Optional, NamedTuple, List


class ParsedFolder(NamedTuple):
    """Resultado estruturado do parsing de um nome de pasta."""
    pc_number: str
    year: str
    supplier: str


class FolderParser(Protocol):
    """Protocolo para estratégias de parsing de nomes de pastas.

    Cada implementação encapsula uma regex e a lógica de extração
    associada, seguindo o Strategy Pattern (GoF).
    """

    def parse(self, folder_name: str) -> Optional[ParsedFolder]:
        """Tenta extrair PC, ano e fornecedor do nome da pasta.

        Args:
            folder_name: Nome da pasta (ex: "PC 1234-2024 - Material - Forn").

        Returns:
            ParsedFolder preenchido se o padrão corresponder,
            None caso contrário para permitir fallback ao próximo parser.
        """
        ...


class PcFolderParser:
    """Parser para formato 'PC XXXX-YYYY - ... - Fornecedor'."""

    _RE = re.compile(r"PC\s*(\d+)[-_](\d{4})\s*-(.*)", re.IGNORECASE)
    _RE_DASH_SPLIT = re.compile(r"\s*-\s*")

    def parse(self, folder_name: str) -> Optional[ParsedFolder]:
        match = self._RE.match(folder_name)
        if not match:
            return None
        pc_num = match.group(1)
        year = match.group(2)
        remainder = match.group(3).strip()
        parts = self._RE_DASH_SPLIT.split(remainder)
        supplier = parts[-1].strip() if len(parts) >= 2 else remainder
        return ParsedFolder(pc_num, year, supplier)


class PoFolderParser:
    """Parser para formato 'PO YYYY - XXXX - ... - Fornecedor'."""

    _RE = re.compile(r"PO\s*(\d{4})\s*-(.*)", re.IGNORECASE)
    _RE_DASH_SPLIT = re.compile(r"\s*-\s*")

    def parse(self, folder_name: str) -> Optional[ParsedFolder]:
        match = self._RE.match(folder_name)
        if not match:
            return None
        year = match.group(1)
        remainder = match.group(2).strip()
        parts = self._RE_DASH_SPLIT.split(remainder)
        if len(parts) >= 2:
            pc_num = parts[0].strip()
            supplier = parts[-1].strip()
        else:
            pc_num = ""
            supplier = remainder
        return ParsedFolder(pc_num, year, supplier)


class PoAltFolderParser:
    """Parser para formato alternativo 'PO XXX-YYYY-ZZZ ...'."""

    _RE = re.compile(r"PO\s+[^\s]+-(\d{4})-(\d+)(.*)", re.IGNORECASE)
    _RE_DASH_SPLIT = re.compile(r"\s*-\s*")

    def parse(self, folder_name: str) -> Optional[ParsedFolder]:
        match = self._RE.match(folder_name)
        if not match:
            return None
        year = match.group(1)
        pc_num = match.group(2)
        remainder = match.group(3).strip()
        parts = self._RE_DASH_SPLIT.split(remainder)
        supplier = parts[-1].strip() if len(parts) >= 2 else remainder
        return ParsedFolder(pc_num, year, supplier)


class OrganizedFolderParser:
    """Parser para formato de pastas organizadas pelo script: 'AAAA-NNNN - Fornecedor'.

    Reconhece nomes como '2021-0001 - MC - tintas', '2020-0375 - JUNTA',
    '2019-063A - FERRAMENTAS GERAIS'.
    """

    # Pattern: ANO (4 digitos) + hifen + NUMERO (3-4 digitos, opcional letra) + resto
    _RE = re.compile(r"^(\d{4})-(\d{3,4}[A-Z]?)\s*-\s*(.*)$", re.IGNORECASE)

    def parse(self, folder_name: str) -> Optional[ParsedFolder]:
        match = self._RE.match(folder_name)
        if not match:
            return None
        year = match.group(1)
        pc_num = match.group(2)
        supplier = match.group(3).strip()
        return ParsedFolder(pc_num, year, supplier)


class FallbackFolderParser:
    """Parser de último recurso: extrai apenas o ano, usa nome inteiro como fornecedor."""

    _RE_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")

    def parse(self, folder_name: str) -> Optional[ParsedFolder]:
        year_match = self._RE_YEAR.search(folder_name)
        year = year_match.group(1) if year_match else ""
        return ParsedFolder(pc_number="", year=year, supplier=folder_name)


# Registro global de parsers em ordem de prioridade.
# A ordem importa: parsers mais específicos primeiro, fallback por último.
_DEFAULT_PARSERS: List[FolderParser] = [
    PcFolderParser(),
    PoFolderParser(),
    PoAltFolderParser(),
    OrganizedFolderParser(),  # Pastas organizadas pelo script: 2021-0001 - Fornecedor
    FallbackFolderParser(),
]


def parse_folder_name(
    folder_name: str,
    parsers: Optional[List[FolderParser]] = None,
) -> ParsedFolder:
    """Extrai número do PC, ano e fornecedor usando Strategy Pattern.

    Itera sobre os parsers registrados em ordem de prioridade e retorna
    o primeiro resultado bem-sucedido. Se nenhum parser específico
    corresponder, o FallbackFolderParser garante retorno não-None.

    Args:
        folder_name: Nome da pasta a ser analisada.
        parsers: Lista opcional de parsers customizados. Se None,
            usa o registro padrão.

    Returns:
        ParsedFolder sempre preenchido (pode conter strings vazias).

    Complexidade ciclomática: baixa (~4) — delegada aos parsers.
    """
    chain = parsers if parsers is not None else _DEFAULT_PARSERS
    for parser in chain:
        result = parser.parse(folder_name)
        if result is not None:
            return result
    # FallbackFolderParser sempre retorna algo, então nunca chegamos aqui.
    return ParsedFolder(pc_number="", year="", supplier=folder_name)