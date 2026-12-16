    # ============================================================
#  followup_sync.py
#  Sincronização de Follow-up com Excel (.xlsb)
#  Refatorado (A5): Leitura direta de instância aberta do Excel.
# ============================================================

import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Any, List, Iterator, Optional
from urllib.parse import urlparse

from .database import (
    upsert_followup_record, clear_followup_records, clear_followup_items,
    add_followup_item, get_db
)
from .config import (
    DEFAULT_SHAREPOINT_URL, LOCAL_EXCEL_PATH,
    SHAREPOINT_USER, SHAREPOINT_PASS, FOLLOWUP_STRATEGY,
    FOLLOWUP_CUTOFF_DATE,
)

import logging

logger = logging.getLogger(__name__)

try:
    import pyxlsb
    PYXLSB_AVAILABLE = True
except ImportError:
    pyxlsb = None  # type: ignore[assignment]
    PYXLSB_AVAILABLE = False

try:
    import win32com.client
    WIN32COM_AVAILABLE = True
except ImportError:
    WIN32COM_AVAILABLE = False

try:
    from office365.sharepoint.client_context import ClientContext
    O365_AVAILABLE = True
except ImportError:
    O365_AVAILABLE = False


# ============================================================
#  MODELOS
# ============================================================

@dataclass(frozen=True)
class ExcelRow:
    """Representa uma linha validada da planilha de follow-up."""
    pc_number: str
    supplier: str
    item_description: str
    requested_sector: str
    pc_date: str
    excel_status: str
    nf_verification: str = ""
    billing_type: str = ""
    purchase_type: str = ""
    quantity_requested: str = ""
    quantity_received: str = ""
    sc_number: str = ""
    cost_center: str = ""


# ============================================================
#  PARSING DE DATA
# ============================================================

def parse_date(value: Any) -> str:
    """Converte vários formatos de data para ISO YYYY-MM-DD.

    Args:
        value: Valor bruto da celula (datetime, float, int, str ou None).

    Returns:
        String no formato 'YYYY-MM-DD' ou string vazia se não parseavel.
    """
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d')
    if isinstance(value, (float, int)):
        try:
            if pyxlsb is not None:
                return pyxlsb.convert_date(value).strftime('%Y-%m-%d')
        except Exception:
            pass
    if isinstance(value, str):
        value = value.strip().lstrip("'")
        match = re.match(r'(\d{2})/(\d{2})/(\d{4})', value)
        if match:
            return f"{match.group(3)}-{match.group(2)}-{match.group(1)}"
        match_iso = re.match(r'(\d{4})-(\d{2})-(\d{2})', value)
        if match_iso:
            return value
    return ""


# ============================================================
#  DOWNLOAD (fallback — mantido para compatibilidade)
# ============================================================

def sanitize_sharepoint_url(url: str) -> str:
    """Limpa URL do SharePoint para download.

    Remove prefixos SharePoint e query strings.
    """
    clean_url = url
    if ":x:/r/" in clean_url:
        clean_url = clean_url.replace(":x:/r/", "")
    if "?" in clean_url:
        clean_url = clean_url.split("?")[0]
    return clean_url


def download_sharepoint_excel(url: str) -> str:
    """Baixa planilha .xlsb do SharePoint via Excel COM.

    Inicializa COM na thread (essencial quando chamado de thread pool
    do FastAPI/uvicorn, que não herda o COM do processo principal).

    Args:
        url: URL do SharePoint apontando para o arquivo .xlsb.

    Returns:
        Caminho local do arquivo temporário baixado.

    Raises:
        Exception: Se win32com não estiver disponível ou download falhar.
    """
    if not WIN32COM_AVAILABLE:
        raise RuntimeError("win32com não disponível. Instale pywin32.")

    # ESSENCIAL: Inicializa COM nesta thread (FastAPI roda em thread pool)
    import pythoncom
    pythoncom.CoInitialize()

    clean_url = sanitize_sharepoint_url(url)
    temp_dir = os.environ.get("TEMP", os.path.expanduser("~"))
    temp_file = os.path.join(temp_dir, "po_latest_synced.xlsb")

    if os.path.exists(temp_file):
        try:
            os.remove(temp_file)
        except Exception:
            pass

    excel = None
    wb = None
    try:
        excel = win32com.client.Dispatch("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False

        wb = excel.Workbooks.Open(clean_url, ReadOnly=True, UpdateLinks=False)
        if wb is None:
            raise RuntimeError("Não foi possível abrir o arquivo no SharePoint.")

        wb.SaveAs(temp_file, FileFormat=50)  # 50 = .xlsb
        wb.Close(False)
        excel.Quit()

        if os.path.exists(temp_file) and os.path.getsize(temp_file) > 10240:
            return temp_file
        raise RuntimeError("Arquivo baixado esta corrompido ou vazio.")

    except Exception as e:
        if wb:
            try:
                wb.Close(False)
            except Exception:
                pass
        if excel:
            try:
                excel.Quit()
            except Exception:
                pass
        raise RuntimeError(f"Erro no download via Excel: {e}") from e
    finally:
        pythoncom.CoUninitialize()


def download_sharepoint_rest(url: str, username: str, password: str) -> str:
    """Baixa planilha .xlsb do SharePoint via REST API com credenciais.

    Usa Office365-REST-Python-Client com with_user_credentials (NTLM).
    Requer que o tenant da SNF aceite autenticação NTLM.

    Args:
        url: URL absoluta do arquivo .xlsb no SharePoint.
        username: Email do usuário (ex: jsouza@flopamdobrasil.com.br).
        password: Senha do usuário.

    Returns:
        Caminho local do arquivo temporário baixado.

    Raises:
        RuntimeError: Se O365 não estiver disponível ou download falhar.
    """
    if not O365_AVAILABLE:
        raise RuntimeError("Office365-REST-Python-Client não instalado.")

    temp_dir = os.environ.get("TEMP", os.path.expanduser("~"))
    temp_file = os.path.join(temp_dir, "po_latest_synced_rest.xlsb")

    if os.path.exists(temp_file):
        try:
            os.remove(temp_file)
        except Exception:
            pass

    try:
        parsed = urlparse(url)
        path = parsed.path
        path_parts = path.strip("/").split("/")

        if len(path_parts) < 2:
            raise RuntimeError("URL do SharePoint não reconhecida.")

        site_path = "/".join(path_parts[:2])
        site_url = f"{parsed.scheme}://{parsed.netloc}/{site_path}"
        relative_url = path

        logger.info("SharePoint REST: site=%s, relative=%s", site_url, relative_url)

        ctx = ClientContext(site_url).with_user_credentials(
            username, password, allow_ntlm=True
        )
        file = ctx.web.get_file_by_server_relative_url(relative_url)
        with open(temp_file, "wb") as f:
            file.download(f).execute_query()

        if os.path.exists(temp_file) and os.path.getsize(temp_file) > 10240:
            logger.info("SharePoint REST: download OK, %s bytes", os.path.getsize(temp_file))
            return temp_file
        raise RuntimeError("Arquivo baixado esta corrompido ou vazio.")

    except Exception as e:
        logger.error("SharePoint REST: erro no download: %s", e)
        raise RuntimeError(f"Erro no download via REST: {e}") from e


# ============================================================
#  LEITURA DE INSTÂNCIA ABERTA DO EXCEL (NOVO — PRINCIPAL)
# ============================================================

def _find_open_workbook() -> Optional[Any]:
    """Encontra o workbook de follow-up aberto no Excel ativo.

    Tenta GetActiveObject primeiro. Se falhar, retorna None.
    Procura pelo nome do arquivo (contendo 'MONITORAMENTO' e
    'SOLICITAÇÃO'/'SOLICITAÇÃO') ou pela aba 'GESTÃO DE SCS'.

    Returns:
        Objeto Workbook COM se encontrado, None caso contrário.
    """
    if not WIN32COM_AVAILABLE:
        return None

    # ATENÇÃO: NÃO chamar CoInitialize/CoUninitialize aqui.
    # O ciclo de vida do apartamento COM pertence a quem chamou
    # (sync_from_open_excel). Encerrar o apartamento aqui mata o
    # objeto Workbook retornado (erro "<unknown>.Sheets" ao usar).
    try:
        excel = win32com.client.GetActiveObject("Excel.Application")
        for wb in excel.Workbooks:
            wb_name = wb.Name.upper()
            # Matching por nome do arquivo
            if ("MONITORAMENTO" in wb_name
                    and ("SOLICITAÇÃO" in wb_name or "SOLICITAÇÃO" in wb_name)):
                logger.info("Workbook encontrado por nome: %s", wb.Name)
                return wb
            # Matching por aba
            for sheet in wb.Sheets:
                if "GESTÃO DE SCS" in sheet.Name.upper():
                    logger.info("Workbook encontrado por aba '%s': %s", sheet.Name, wb.Name)
                    return wb
        logger.warning("Nenhum workbook de follow-up encontrado no Excel ativo.")
        return None
    except Exception as exc:
        logger.warning("GetActiveObject falhou: %s", exc)
        return None


def _find_target_sheet_com(workbook: Any) -> Any:
    """Encontra a aba 'GESTÃO DE SCS' em um workbook COM.

    Args:
        workbook: Objeto Workbook do win32com.

    Returns:
        Objeto Worksheet da aba encontrada, ou a primeira aba.
    """
    for sheet in workbook.Sheets:
        if "GESTÃO DE SCS" in sheet.Name.upper():
            return sheet
    return workbook.Sheets(1)


def _parse_com_row(row_vals: List[Any]) -> Optional[ExcelRow]:
    """Extrai e valida uma única linha vinda de leitura COM.

    Args:
        row_vals: Lista de valores brutos da linha (já convertidos
            pelo COM para tipos Python).

    Returns:
        ExcelRow se a linha contiver dados validos de PC,
        None caso contrário.
    """
    # Coluna AD (Data PC) = índice 29, precisa de pelo menos 30 colunas
    if len(row_vals) < 30:
        return None

    pc_number = str(row_vals[17]).strip() if row_vals[17] is not None else ""
    if not pc_number or pc_number.upper() in {"NONE", "0.0", "0", "N/A"}:
        return None

    # Data vem do COM como datetime ou float (serial Excel)
    # Coluna AD = índice 29 (0-based)
    pc_date_str = parse_date(row_vals[29])

    excel_status = (
        str(row_vals[43]).strip().upper()
        if row_vals[43] is not None else ""
    )

    nf_verification = ""
    if len(row_vals) > 46 and row_vals[46] is not None:
        nf_verification = str(row_vals[46]).strip()

    requested_sector = str(row_vals[2]).strip() if row_vals[2] is not None else ""
    # Coluna B = SC (solicitação de compra), coluna F = centro de custo
    sc_number = (
        str(row_vals[1]).strip()
        if len(row_vals) > 1 and row_vals[1] is not None else ""
    )
    cost_center = (
        str(row_vals[5]).strip()
        if len(row_vals) > 5 and row_vals[5] is not None else ""
    )
    supplier = (
        str(row_vals[19]).strip()
        if len(row_vals) > 19 and row_vals[19] is not None else ""
    )
    # Coluna U = índice 20 (Descrição do Pedido de Compras)
    item_description = (
        str(row_vals[20]).strip()
        if len(row_vals) > 20 and row_vals[20] is not None else ""
    )
    # Coluna V = índice 21 (Quantidade)
    quantity_requested = (
        str(row_vals[21]).strip()
        if len(row_vals) > 21 and row_vals[21] is not None else ""
    )
    # Coluna AE = índice 30 (Quantidade recebida)
    quantity_received = (
        str(row_vals[30]).strip()
        if len(row_vals) > 30 and row_vals[30] is not None else ""
    )
    billing_type = (
        str(row_vals[4]).strip()
        if len(row_vals) > 4 and row_vals[4] is not None else ""
    )
    purchase_type = (
        str(row_vals[6]).strip()
        if len(row_vals) > 6 and row_vals[6] is not None else ""
    )
    logger.debug(
        "Parse COM row: PC=%s qty_req=%s qty_rec=%s (raw len=%d)",
        pc_number, quantity_requested, quantity_received, len(row_vals),
    )

    return ExcelRow(
        pc_number=pc_number,
        supplier=supplier,
        item_description=item_description,
        requested_sector=requested_sector,
        pc_date=pc_date_str,
        excel_status=excel_status,
        nf_verification=nf_verification,
        billing_type=billing_type,
        purchase_type=purchase_type,
        sc_number=sc_number,
        cost_center=cost_center,
        quantity_requested=quantity_requested,
        quantity_received=quantity_received,
    )


def _read_rows_from_com_workbook(workbook: Any) -> Iterator[ExcelRow]:
    """Itera sobre todas as linhas validas de um workbook COM aberto.

    Pula as 3 primeiras linhas (cabeçalhos) e yield cada linha
    que contenha um número de PC valido.

    IMPORTANTE: NÃO fecha o workbook nem o Excel. Apenas lê.

    Args:
        workbook: Objeto Workbook do win32com já aberto.

    Yields:
        ExcelRow para cada linha parseavel.
    """
    sheet = _find_target_sheet_com(workbook)
    used_range = sheet.UsedRange
    rows = used_range.Value

    if rows is None:
        return

    # rows vem como tupla de tuplas ((val1, val2, ...), (val1, val2, ...), ...)
    # ou como valor único se só houver uma celula
    if not isinstance(rows, tuple):
        return

    for row_idx, row in enumerate(rows):
        if row_idx < 3:
            continue
        if not isinstance(row, tuple):
            continue
        row_vals = list(row)
        parsed = _parse_com_row(row_vals)
        if parsed is not None:
            yield parsed


def sync_from_open_excel() -> Dict[str, Any]:
    """Sincroniza follow-up a partir de instância aberta do Excel.

    Orquestra: encontra workbook aberto -> lê via COM -> filtra -> persiste.

    Returns:
        Dicionario com success, processed_count, source_used.
    """
    if not WIN32COM_AVAILABLE:
        return {
            "success": False,
            "message": "win32com não disponível. Instale pywin32.",
        }

    import pythoncom
    pythoncom.CoInitialize()
    wb = None
    try:
        wb = _find_open_workbook()
        if wb is None:
            return {
                "success": False,
                "message": (
                    "Nenhuma instância aberta do Excel encontrada com a planilha "
                    "de follow-up. Abra a planilha no Excel e tente novamente."
                ),
            }

        all_rows = _read_rows_from_com_workbook(wb)
        filtered = filter_rows(all_rows)
        valid_rows_count = persist_rows(filtered)

        sheet_used = _find_target_sheet_com(wb).Name

        return {
            "success": True,
            "processed_count": valid_rows_count,
            "sheet_used": sheet_used,
            "source_used": f"Excel_Open_Instance:{wb.Name}",
        }

    except Exception as e:
        logger.exception("Erro ao sincronizar do Excel aberto: %s", e)
        return {
            "success": False,
            "message": f"Erro ao ler planilha aberta: {e}",
        }
    finally:
        # NUNCA fecha o workbook — apenas libera COM
        pythoncom.CoUninitialize()


# ============================================================
#  RESOLUÇÃO DE CAMINHO (refatorado — nova prioridade)
# ============================================================

def resolve_local_path(source: str) -> str:
    """Resolve o caminho local do arquivo Excel a partir da fonte.

    Prioridade (controlada por FOLLOWUP_STRATEGY):
        1. Instância aberta do Excel (open_excel) — retorna string vazia
           como sinal para usar sync_from_open_excel()
        2. Caminho local configurado (LOCAL_EXCEL_PATH) se existir
        3. Download REST com credenciais (SNF_SP_USER + SNF_SP_PASS)
        4. Download via Excel COM do SharePoint
        5. Caminho passado diretamente (source)

    Args:
        source: "AUTO", URL http ou caminho de arquivo local.

    Returns:
        Caminho absoluto do arquivo .xlsb no disco local,
        ou string vazia se a estratégia for 'open_excel'.

    Raises:
        RuntimeError: Se o download falhar ou arquivo não for encontrado.
    """
    # Estratégia 1: leitura de instância aberta do Excel
    if FOLLOWUP_STRATEGY == "open_excel":
        logger.info("Estratégia: open_excel — tentando ler instância aberta.")
        return ""  # sinal para usar sync_from_open_excel()

    # Estratégia 2: fallback local (OneDrive sync)
    if LOCAL_EXCEL_PATH and os.path.exists(LOCAL_EXCEL_PATH):
        logger.info("Usando caminho local: %s", LOCAL_EXCEL_PATH)
        return LOCAL_EXCEL_PATH

    # Estratégia 3/4: download (apenas se estratégia não for open_excel)
    if source.upper() == "AUTO" or source.startswith("http"):
        target_url = source if source.startswith("http") else DEFAULT_SHAREPOINT_URL
        if SHAREPOINT_USER and SHAREPOINT_PASS:
            try:
                logger.info("Tentando download REST com user=%s", SHAREPOINT_USER)
                return download_sharepoint_rest(target_url, SHAREPOINT_USER, SHAREPOINT_PASS)
            except Exception as exc:
                logger.warning("REST falhou (%s), fallback para Excel COM", exc)
        else:
            logger.info("Credenciais SharePoint não configuradas, pulando REST")

        logger.info("Tentando download via Excel COM")
        return download_sharepoint_excel(target_url)

    # 5. Caminho direto passado pelo usuário
    return source


# ============================================================
#  PARSING DE LINHAS (pyxlsb — mantido para fallback local)
# ============================================================

def _find_target_sheet(workbook: Any) -> str:
    """Encontra o nome da aba 'GESTÃO DE SCS' ou retorna a primeira."""
    for s in workbook.sheets:
        if "GESTÃO DE SCS" in s.upper() or "GESTÃO DE SCS" in s.upper():
            return s
    return workbook.sheets[0]


def _parse_raw_row(row_vals: List[Any]) -> Optional[ExcelRow]:
    """Extrai e valida uma única linha da planilha (pyxlsb).

    Args:
        row_vals: Lista de valores brutos da linha.

    Returns:
        ExcelRow se a linha contiver dados validos de PC,
        None caso contrário.
    """
    # Coluna AD (Data PC) = índice 29, precisa de pelo menos 30 colunas
    if len(row_vals) < 30:
        return None

    pc_number = str(row_vals[17]).strip() if row_vals[17] is not None else ""
    if not pc_number or pc_number.upper() in {"NONE", "0.0", "0", "N/A"}:
        return None

    # Coluna AD = índice 29
    pc_date_str = parse_date(row_vals[29])
    excel_status = (
        str(row_vals[43]).strip().upper()
        if row_vals[43] is not None else ""
    )

    nf_verification = ""
    if len(row_vals) > 46 and row_vals[46] is not None:
        nf_verification = str(row_vals[46]).strip()

    requested_sector = str(row_vals[2]).strip() if row_vals[2] is not None else ""
    # Coluna B = SC (solicitação de compra), coluna F = centro de custo
    sc_number = (
        str(row_vals[1]).strip()
        if len(row_vals) > 1 and row_vals[1] is not None else ""
    )
    cost_center = (
        str(row_vals[5]).strip()
        if len(row_vals) > 5 and row_vals[5] is not None else ""
    )
    supplier = (
        str(row_vals[19]).strip()
        if len(row_vals) > 19 and row_vals[19] is not None else ""
    )
    # Coluna U = índice 20 (Descrição do Pedido de Compras)
    item_description = (
        str(row_vals[20]).strip()
        if len(row_vals) > 20 and row_vals[20] is not None else ""
    )
    # Coluna V = índice 21 (Quantidade)
    quantity_requested = (
        str(row_vals[21]).strip()
        if len(row_vals) > 21 and row_vals[21] is not None else ""
    )
    # Coluna AE = índice 30 (Quantidade recebida)
    quantity_received = (
        str(row_vals[30]).strip()
        if len(row_vals) > 30 and row_vals[30] is not None else ""
    )
    billing_type = (
        str(row_vals[4]).strip()
        if len(row_vals) > 4 and row_vals[4] is not None else ""
    )
    purchase_type = (
        str(row_vals[6]).strip()
        if len(row_vals) > 6 and row_vals[6] is not None else ""
    )
    logger.debug(
        "Parse raw row: PC=%s qty_req=%s qty_rec=%s (raw len=%d)",
        pc_number, quantity_requested, quantity_received, len(row_vals),
    )

    return ExcelRow(
        pc_number=pc_number,
        supplier=supplier,
        item_description=item_description,
        requested_sector=requested_sector,
        pc_date=pc_date_str,
        excel_status=excel_status,
        nf_verification=nf_verification,
        billing_type=billing_type,
        purchase_type=purchase_type,
        sc_number=sc_number,
        cost_center=cost_center,
        quantity_requested=quantity_requested,
        quantity_received=quantity_received,
    )


def parse_rows(local_path: str) -> Iterator[ExcelRow]:
    """Itera sobre todas as linhas validas da planilha Excel (pyxlsb).

    Pula as 3 primeiras linhas (cabeçalhos) e yield cada linha
    que contenha um número de PC valido.

    Args:
        local_path: Caminho para o arquivo .xlsb local.

    Yields:
        ExcelRow para cada linha parseavel.

    Raises:
        RuntimeError: Se pyxlsb não estiver instalado.
    """
    if not PYXLSB_AVAILABLE or pyxlsb is None:
        raise RuntimeError("pyxlsb não instalado.")

    with pyxlsb.open_workbook(local_path) as wb:
        target_sheet_name = _find_target_sheet(wb)
        with wb.get_sheet(target_sheet_name) as sheet:
            for row_idx, row in enumerate(sheet.rows()):
                if row_idx < 3:
                    continue
                row_vals = [cell.v for cell in row]
                parsed = _parse_raw_row(row_vals)
                if parsed is not None:
                    yield parsed


# ============================================================
#  FILTRO
# ============================================================

def filter_rows(
    rows: Iterator[ExcelRow],
    cutoff_date: str = FOLLOWUP_CUTOFF_DATE,
    valid_statuses: Optional[List[str]] = None,
) -> Iterator[ExcelRow]:
    """Aplica regras de negocio para filtrar linhas do Excel.

    Args:
        rows: Iterator de ExcelRow vindo do parser.
        cutoff_date: Data de corte minima (ISO). PCs anteriores são descartados.
        valid_statuses: Lista de status aceitos. Padrão: EM ATRASO, EM ANDAMENTO, ENTREGA PARCIAL.

    Yields:
        ExcelRow que satisfaca todas as regras de filtro.
    """
    if valid_statuses is None:
        valid_statuses = ["EM ATRASO", "EM ANDAMENTO", "ENTREGA PARCIAL", "CONCLUIDA", "CONCLUIDA COM ATRASO"]

    for row in rows:
        if not row.pc_date or row.pc_date < cutoff_date:
            logger.debug("Filtro: descartado por data %s < %s", row.pc_date, cutoff_date)
            continue
        if row.excel_status not in valid_statuses:
            logger.debug("Filtro: descartado por status %s", row.excel_status)
            continue
        if row.nf_verification and row.nf_verification.upper() not in {"NONE", "0", "0.0"}:
            logger.debug("Filtro: descartado por NF %s", row.nf_verification)
            continue
        billing_clean = row.billing_type.strip().upper() if row.billing_type else ""
        if billing_clean != "N/A":
            logger.debug(
                "Filtro: descartado PC=%s billing_type='%s' (limpo='%s')",
                row.pc_number, row.billing_type, billing_clean,
            )
            continue
        logger.debug("Filtro: aceito PC=%s billing_type='%s'", row.pc_number, row.billing_type)
        yield row


# ============================================================
#  PERSISTÊNCIA
# ============================================================

def persist_rows(rows: Iterator[ExcelRow]) -> int:
    """Persiste linhas filtradas no banco de dados.

    Agrupa todas as linhas por PC antes de persistir, garantindo que
    um PC com múltiplos itens não seja sobrescrito. Para cada item,
    calcula a quantidade faltante (solicitada - recebida) e concatena
    na descrição quando aplicável.

    Args:
        rows: Iterator de ExcelRow já filtrado.

    Returns:
        Número de PCs unicos persistidos.
    """
    # Passo 1: coleta tudo em memória e agrupa por PC
    pc_groups: Dict[str, List[ExcelRow]] = {}
    for row in rows:
        if row.pc_number not in pc_groups:
            pc_groups[row.pc_number] = []
        pc_groups[row.pc_number].append(row)

    clear_followup_records()
    clear_followup_items()

    for pc_number, lines in pc_groups.items():
        first = lines[0]

        # Determina fu_status inicial baseado no tipo de compra
        initial_fu_status = "Serviço" if first.purchase_type.strip().upper() == "SERVIÇOS" else "Pendente"

        upsert_followup_record(
            pc_number=pc_number,
            supplier=first.supplier,
            item_description=first.item_description,
            requested_sector=first.requested_sector,
            pc_date=first.pc_date,
            excel_status=first.excel_status,
            billing_type=first.billing_type,
            purchase_type=first.purchase_type,
            sc_number=first.sc_number,
            cost_center=first.cost_center,
        )

        # Todos os itens de todas as linhas do PC
        for line in lines:
            item_label = _format_item_label(line)
            add_followup_item(pc_number, item_label)

    return len(pc_groups)


def _format_item_label(row: ExcelRow) -> str:
    """Formata a descrição do item com quantidade faltante.

    Calcula: solicitada - recebida = faltante.
    Se solicitado > 1, concatena "(X faltando)".
    Se solicitado == 1, retorna apenas a descrição.
    """
    desc = row.item_description
    if not desc:
        return ""

    try:
        req = float(row.quantity_requested.replace(",", ".")) if row.quantity_requested else 0.0
        rec = float(row.quantity_received.replace(",", ".")) if row.quantity_received else 0.0
    except ValueError:
        return desc

    if req <= 1:
        return desc

    missing = int(req - rec)
    if missing > 0:
        return f"{desc} ({missing} faltando)"
    return desc


# ============================================================
#  ORQUESTRACAO
# ============================================================

def sync_from_excel(source: str = "AUTO", db_path: str = None) -> Dict[str, Any]:
    """Sincroniza follow-up a partir da planilha Excel/SharePoint.

    Orquestra: estratégia open_excel -> download -> parse -> filtro -> persistência.

    Args:
        source: "AUTO", URL http ou caminho de arquivo local.
        db_path: Parametro legado (não utilizado).

    Returns:
        Dicionario com success, processed_count, sheet_used, source_used.
    """
    # Estratégia principal: instância aberta do Excel
    if FOLLOWUP_STRATEGY == "open_excel":
        logger.info("Sync follow-up: estratégia open_excel")
        return sync_from_open_excel()

    # Fallback: leitura de arquivo local (pyxlsb)
    if not PYXLSB_AVAILABLE:
        return {"success": False, "message": "pyxlsb não instalado."}

    try:
        local_path = resolve_local_path(source)
    except Exception as e:
        return {"success": False, "message": str(e)}

    if not local_path or not os.path.exists(local_path):
        return {
            "success": False,
            "message": f"Arquivo não encontrado: {local_path}",
        }

    try:
        all_rows = parse_rows(local_path)
        filtered = filter_rows(all_rows)
        valid_rows_count = persist_rows(filtered)

        # Recupera o nome da aba usada para o retorno
        sheet_used = ""
        if pyxlsb is not None:
            with pyxlsb.open_workbook(local_path) as wb:
                sheet_used = _find_target_sheet(wb)

        return {
            "success": True,
            "processed_count": valid_rows_count,
            "sheet_used": sheet_used,
            "source_used": local_path,
        }
    except Exception as e:
        return {"success": False, "message": f"Erro ao processar planilha: {e}"}
