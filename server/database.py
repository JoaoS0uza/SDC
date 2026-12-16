# ============================================================
#  database.py
#  SQLite + FTS5 + WAL + Durabilidade maxima
# ============================================================

import sqlite3
import os
import re
import threading
from datetime import datetime
from typing import List, Dict, Optional, Any
from contextlib import contextmanager

from .config import DB_PATH


class Database:
    """Singleton de conexão SQLite — uma conexão por thread (thread-safe)."""

    _instance = None
    _local = threading.local()
    _all_conns_lock = threading.Lock()
    _all_conns: set = set()

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(Database, cls).__new__(cls)
        return cls._instance

    def get_connection(self) -> sqlite3.Connection:
        """Retorna conexão da thread atual ou cria nova."""
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
            with self._all_conns_lock:
                self._all_conns.add(conn)
            self._init_schema(conn)
        return self._local.conn

    def _init_schema(self, conn: sqlite3.Connection):
        """Cria tabelas e índices se não existirem."""
        cursor = conn.cursor()
        
        # Tabela principal de pedidos (metadados)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pc_number TEXT,
                year TEXT,
                supplier TEXT,
                folder_name TEXT UNIQUE,
                full_path TEXT,
                last_updated DATETIME,
                file_signature TEXT
            )
        ''')

        # Migração silenciosa v3 -> v4: adiciona file_signature em orders
        # (assinatura de arquivos usada pela varredura incremental).
        cursor.execute("PRAGMA table_info(orders)")
        order_cols = {col[1] for col in cursor.fetchall()}
        if "file_signature" not in order_cols:
            cursor.execute(
                "ALTER TABLE orders ADD COLUMN file_signature TEXT"
            )
            conn.commit()

        # Tabela virtual FTS5 para busca em texto de PDF
        cursor.execute('''
            CREATE VIRTUAL TABLE IF NOT EXISTS pdf_fts USING fts5(
                folder_name UNINDEXED,
                pdf_content,
                content='',
                content_rowid='id'
            )
        ''')
        
        # Tabela de follow-up (compartilhada entre usuários)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS followup_records (
                pc_number TEXT PRIMARY KEY,
                supplier TEXT,
                item_description TEXT,
                requested_sector TEXT,
                pc_date TEXT,
                excel_status TEXT,
                billing_type TEXT DEFAULT '',
                purchase_type TEXT DEFAULT '',
                fu_status TEXT DEFAULT 'Pendente',
                promised_date TEXT,
                reminder_date TEXT,
                last_user TEXT,
                last_update DATETIME,
                last_fu TEXT,
                sc_number TEXT DEFAULT '',
                cost_center TEXT DEFAULT ''
            )
        ''')

        # Migração silenciosa v4 -> v5: SC (coluna B da planilha) e centro
        # de custo (coluna F) em followup_records — usados pelo portal —
        # e last_fu, que existia em bancos antigos mas faltava no
        # CREATE TABLE (banco novo ficava sem a coluna).
        # DEPOIS do CREATE TABLE: banco novo já cria com as colunas (o
        # IF NOT EXISTS acima), banco antigo recebe o ALTER aqui.
        cursor.execute("PRAGMA table_info(followup_records)")
        fu_cols = {col[1] for col in cursor.fetchall()}
        if "last_fu" not in fu_cols:
            cursor.execute(
                "ALTER TABLE followup_records ADD COLUMN last_fu TEXT"
            )
        if "sc_number" not in fu_cols:
            cursor.execute(
                "ALTER TABLE followup_records ADD COLUMN sc_number "
                "TEXT DEFAULT ''"
            )
        if "cost_center" not in fu_cols:
            cursor.execute(
                "ALTER TABLE followup_records ADD COLUMN cost_center "
                "TEXT DEFAULT ''"
            )
        conn.commit()

        # Tabela de acesso ao portal de tratativas por setor (Etapa 1)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS portal_access (
                username TEXT PRIMARY KEY,
                role TEXT NOT NULL DEFAULT 'setor',
                sectors TEXT NOT NULL DEFAULT '',
                created_at DATETIME
            )
        ''')

        # Migração silenciosa v5 -> v6 do portal: a coluna 'ccs' virou
        # 'sectors' — o isolamento passou a ser por NOME DO SETOR por
        # extenso (ex.: "compras", "laboratorio"), regra de negocio
        # corrigida em 16/09/2026. Banco novo já cria com 'sectors'
        # (CREATE acima); banco existente recebe o RENAME.
        cursor.execute("PRAGMA table_info(portal_access)")
        pa_cols = {col[1] for col in cursor.fetchall()}
        if "sectors" not in pa_cols and "ccs" in pa_cols:
            cursor.execute(
                "ALTER TABLE portal_access RENAME COLUMN ccs TO sectors"
            )
            conn.commit()

        # Histórico de follow-ups
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS followup_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pc_number TEXT NOT NULL,
                user_windows TEXT NOT NULL,
                fu_status TEXT,
                observation TEXT NOT NULL,
                promised_date TEXT,
                reminder_date TEXT,
                created_at DATETIME NOT NULL,
                entry_type TEXT DEFAULT 'tratativa'
            )
        ''')

        # Migração silenciosa v7 -> v8: tipo da entrada no historico
        # ('comentario' | 'tratativa'). Banco novo já cria com a coluna;
        # banco antigo recebe o ALTER e registros existentes viram
        # 'tratativa' (era o único tipo até então).
        cursor.execute("PRAGMA table_info(followup_history)")
        hist_cols = {col[1] for col in cursor.fetchall()}
        if "entry_type" not in hist_cols:
            cursor.execute(
                "ALTER TABLE followup_history ADD COLUMN entry_type "
                "TEXT DEFAULT 'tratativa'"
            )
            conn.commit()
        
        # Permissões de usuários (vinculado ao login Windows)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                windows_user TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at DATETIME
            )
        ''')
        
        # Configurações globais
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS config (
                key_name TEXT PRIMARY KEY,
                key_value TEXT NOT NULL
            )
        ''')
        
        # Tabela de itens de follow-up (múltiplos itens por PC)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS followup_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pc_number TEXT NOT NULL,
                item_description TEXT NOT NULL,
                received INTEGER DEFAULT 0,
                received_at TEXT,
                received_by TEXT
            )
        ''')

        # Migração silenciosa v6 -> v7: flags de recebimento do
        # almoxarifado nos itens (Etapa 3). Banco novo já cria com as
        # colunas (CREATE acima); banco antigo recebe o ALTER.
        cursor.execute("PRAGMA table_info(followup_items)")
        item_cols = {col[1] for col in cursor.fetchall()}
        if "received" not in item_cols:
            cursor.execute(
                "ALTER TABLE followup_items ADD COLUMN received "
                "INTEGER DEFAULT 0"
            )
        if "received_at" not in item_cols:
            cursor.execute(
                "ALTER TABLE followup_items ADD COLUMN received_at TEXT"
            )
        if "received_by" not in item_cols:
            cursor.execute(
                "ALTER TABLE followup_items ADD COLUMN received_by TEXT"
            )
        conn.commit()

        # Pedidos acompanhados no portal (Etapa 4)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS portal_watch (
                username TEXT NOT NULL,
                pc_number TEXT NOT NULL,
                created_at DATETIME,
                PRIMARY KEY (username, pc_number)
            )
        ''')
        
        # Índices B-tree para performance
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_supplier ON orders(supplier)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_pc ON orders(pc_number)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_year ON orders(year)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_folder ON orders(folder_name)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_followup_pc ON followup_history(pc_number)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_followup_user ON followup_history(user_windows)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_items_pc ON followup_items(pc_number)")
        
        # Migração silenciosa: adiciona billing_type se não existir (schema v1 -> v2)
        cursor.execute("PRAGMA table_info(followup_records)")
        existing_cols = {col[1] for col in cursor.fetchall()}
        if "billing_type" not in existing_cols:
            cursor.execute(
                "ALTER TABLE followup_records ADD COLUMN billing_type TEXT DEFAULT ''"
            )
        # Migração silenciosa: adiciona purchase_type se não existir (schema v2 -> v3)
        if "purchase_type" not in existing_cols:
            cursor.execute(
                "ALTER TABLE followup_records ADD COLUMN purchase_type TEXT DEFAULT ''"
            )
        
        conn.commit()
    
    def close(self):
        """Fecha todas as conexões abertas de forma segura."""
        with self._all_conns_lock:
            conns = list(self._all_conns)
            self._all_conns.clear()
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass
        self._local.conn = None


# Instância global
db = Database()


def get_db() -> sqlite3.Connection:
    """Helper para obter conexão."""
    return db.get_connection()


# ============================================================
#  OPERAÇÕES DE BUSCA
# ============================================================

def _extract_material(folder_name: str) -> str:
    """Tenta extrair material do nome da pasta.
    
    Formato esperado: 'PC XXXX-YYYY - MATERIAL - FORNECEDOR'
    Retorna o texto entre o número do PC e o fornecedor.
    """
    # Remove prefixo "PC XXXX-YYYY" / "PO YYYY-XXXX RM" tolerando
    # separadores "colados" (ex.: "PC 0261-2025- MATERIAL -FORNECEDOR").
    m = re.match(
        r"^\s*(?:PC|PO)\s*\d{3,}\s*-\s*\d{4}(?:\s*RM)?\s*-?",
        folder_name,
        re.IGNORECASE,
    )
    rest = folder_name[m.end():] if m else folder_name
    # Segmentos separados por traço; o último e o fornecedor
    segments = [s.strip() for s in rest.split("-") if s.strip()]
    if len(segments) >= 2:
        return " - ".join(segments[:-1])
    if segments:
        return segments[0]
    return folder_name


def search_orders_fts(query: str, search_type: str = "supplier", limit: int = 500) -> List[Dict[str, Any]]:
    """Busca otimizada com FTS5 + índices B-tree."""
    conn = get_db()
    cursor = conn.cursor()
    results = []
    
    if search_type == "material":
        # PRIORIDADE 1: Busca FTS5 no conteúdo dos PDFs
        cursor.execute('''
            SELECT o.supplier, o.folder_name, o.pc_number, o.year, o.full_path
            FROM pdf_fts f
            JOIN orders o ON o.folder_name = f.folder_name
            WHERE pdf_fts MATCH ?
            LIMIT ?
        ''', (query, limit))
        rows = cursor.fetchall()
        results = [dict(row) for row in rows]
        
        # Se FTS5 retornou pouco, faz fallback com LIKE no folder_name
        if len(results) < 10:
            cursor.execute('''
                SELECT supplier, folder_name, pc_number, year, full_path
                FROM orders
                WHERE folder_name LIKE ?
                LIMIT ?
            ''', (f"%{query}%", limit))
            rows = cursor.fetchall()
            results = [dict(row) for row in rows]
    
    elif search_type == "supplier":
        cursor.execute('''
            SELECT supplier, folder_name, pc_number, year, full_path
            FROM orders
            WHERE supplier LIKE ? OR folder_name LIKE ?
            LIMIT ?
        ''', (f"%{query}%", f"%{query}%", limit))
        rows = cursor.fetchall()
        results = [dict(row) for row in rows]
    
    else:  # order
        cursor.execute('''
            SELECT supplier, folder_name, pc_number, year, full_path
            FROM orders
            WHERE pc_number LIKE ? OR folder_name LIKE ?
            LIMIT ?
        ''', (f"%{query}%", f"%{query}%", limit))
        rows = cursor.fetchall()
        results = [dict(row) for row in rows]
    
    # Adiciona material extraido do nome da pasta
    for r in results:
        r["material"] = _extract_material(r.get("folder_name", ""))
    
    return results


def get_order_count() -> int:
    """Retorna número total de pedidos indexados."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM orders")
    return cursor.fetchone()[0]


# ============================================================
#  OPERAÇÕES DE INDEXAÇÃO
# ============================================================

def upsert_order(pc_number: str, year: str, supplier: str, folder_name: str, 
                 full_path: str, pdf_content: str = ""):
    """Insere ou atualiza pedido e seu índice FTS5."""
    conn = get_db()
    cursor = conn.cursor()
    now = datetime.now().isoformat()
    
    try:
        cursor.execute("BEGIN IMMEDIATE")
        
        # 1. Tabela principal
        cursor.execute('''
            INSERT INTO orders (pc_number, year, supplier, folder_name, full_path, last_updated)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(folder_name) DO UPDATE SET
                pc_number=excluded.pc_number,
                year=excluded.year,
                supplier=excluded.supplier,
                full_path=excluded.full_path,
                last_updated=excluded.last_updated
        ''', (pc_number, year, supplier, folder_name, full_path, now))
        
        # 2. Índice FTS5 (virtual table não suporta UPSERT)
        cursor.execute("DELETE FROM pdf_fts WHERE folder_name = ?", (folder_name,))
        cursor.execute('''
            INSERT INTO pdf_fts (folder_name, pdf_content)
            VALUES (?, ?)
        ''', (folder_name, pdf_content))
        
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def delete_order_by_folder(folder_name: str):
    """Remove pedido e seu índice FTS5."""
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("DELETE FROM pdf_fts WHERE folder_name = ?", (folder_name,))
        cursor.execute("DELETE FROM orders WHERE folder_name = ?", (folder_name,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def get_indexed_folders(year: str) -> Dict[str, Optional[str]]:
    """Retorna ``folder_name -> file_signature`` das pastas indexadas de um ano.

    ``file_signature`` é ``None`` para registros indexados antes da
    migração v4 (assinatura ainda não populada).
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT folder_name, file_signature FROM orders WHERE year = ?",
        (year,),
    )
    return {row[0]: row[1] for row in cursor.fetchall()}


def update_folder_signature(folder_name: str, signature: str) -> None:
    """Atualiza a assinatura de arquivos de uma pasta já indexada."""
    conn = get_db()
    conn.execute(
        "UPDATE orders SET file_signature = ? WHERE folder_name = ?",
        (signature, folder_name),
    )
    conn.commit()


# ------------------------------------------------------------
#  Portal de tratativas por setor (Etapa 1)
# ------------------------------------------------------------

def get_portal_access(username: str) -> Optional[Dict[str, Any]]:
    """Retorna o acesso do usuario ao portal (papel + setores).

    ``sectors`` vem como lista de nomes de setores (por extenso, como na
    coluna C da planilha). ``None`` se o usuario nao tem acesso — a
    porta de entrada do isolamento por setor.
    """
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT username, role, sectors FROM portal_access "
        "WHERE LOWER(username) = LOWER(?)",
        (username,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return {
        "username": row[0],
        "role": row[1],
        "sectors": [s.strip() for s in (row[2] or "").split(",") if s.strip()],
    }


def upsert_portal_access(username: str, role: str, sectors: Any) -> None:
    """Cadastra ou atualiza acesso ao portal (mantido pelo admin).

    ``sectors``: nomes dos setores por extenso, separados por virgula.
    O setor 'compras' enxerga todos os pedidos (regra de negocio).
    """
    if isinstance(sectors, (list, tuple)):
        sec_str = ",".join(str(s).strip() for s in sectors if str(s).strip())
    else:
        sec_str = str(sectors)
    conn = get_db()
    conn.execute(
        """
        INSERT INTO portal_access (username, role, sectors, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(username) DO UPDATE SET
            role = excluded.role,
            sectors = excluded.sectors
        """,
        (username, role, sec_str, datetime.now().isoformat()),
    )
    conn.commit()


def is_system_admin(username: str) -> bool:
    """True se o usuario e admin do SISTEMA (users_permissions do app).

    Admin do sistema e admin no portal automaticamente — nao faz
    sentido o 'dono de tudo' ter permissao de menos no portal.
    """
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT 1 FROM users_permissions WHERE LOWER(windows_user) = "
        "LOWER(?) AND role = 'admin'",
        (username,),
    )
    return cur.fetchone() is not None


def delete_portal_access(username: str) -> bool:
    """Revoga o acesso ao portal. Retorna True se havia acesso."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM portal_access WHERE username = ?", (username,))
    conn.commit()
    return cur.rowcount > 0


def list_portal_access() -> List[Dict[str, Any]]:
    """Lista todos os acessos cadastrados (tela admin)."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT username, role, sectors FROM portal_access ORDER BY username"
    )
    return [
        {"username": r[0], "role": r[1],
         "sectors": [s.strip() for s in (r[2] or "").split(",") if s.strip()]}
        for r in cur.fetchall()
    ]


def normalizar_setor(nome: str) -> str:
    """Normaliza nome de setor para comparacao: minusculas, sem acentos,
    espacos colapsados. ``Laboratório`` casa com ``laboratorio``."""
    import unicodedata
    n = unicodedata.normalize("NFKD", (nome or ""))
    n = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", n).strip().lower()


def _e_compras(sectors: List[str]) -> bool:
    """Regra de negocio: o setor 'compras' enxerga todos os pedidos."""
    return any(normalizar_setor(s) == "compras" for s in sectors)


def get_pedidos_by_sectors(sectors: List[str]) -> List[Dict[str, Any]]:
    """Pedidos de follow-up do(s) setor(es) do usuario.

    ISOLAMENTO: e esta funcao (sempre filtrada no servidor) que garante
    que um setor nunca ve dados de outro. Excecao de negocio: 'compras'
    enxerga tudo. O filtro por setor acontece em Python com normalizacao
    completa (acentos/maiusculas), algo que SQL puro nao faria.
    """
    if not sectors:
        return []
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT pc_number, sc_number, supplier, requested_sector,
               cost_center, fu_status, promised_date, last_fu, pc_date,
               excel_status
        FROM followup_records
        ORDER BY pc_date DESC
    """)
    cols = ["pc_number", "sc_number", "supplier", "requested_sector",
            "cost_center", "fu_status", "promised_date", "last_fu",
            "pc_date", "excel_status"]
    rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    pcs = [r["pc_number"] for r in rows]
    # Status FU (ultima movimentacao) e data da ultima TRATATIVA
    # (comentario nao conta nem como status nem como data).
    status_fus: Dict[str, str] = {}
    datas_fus: Dict[str, str] = {}
    if pcs:
        placeholders = ",".join("?" * len(pcs))
        cur.execute(f"""
            SELECT pc_number, fu_status, entry_type, created_at
            FROM followup_history
            WHERE id IN (
                SELECT MAX(id) FROM followup_history
                WHERE pc_number IN ({placeholders})
                GROUP BY pc_number
            )
        """, tuple(pcs))
        for rh in cur.fetchall():
            if (rh["entry_type"] or "tratativa") == "comentario":
                status_fus[rh["pc_number"]] = "Comentário"
            else:
                status_fus[rh["pc_number"]] = rh["fu_status"] or ""
        cur.execute(f"""
            SELECT pc_number, MAX(created_at) FROM followup_history
            WHERE pc_number IN ({placeholders})
              AND (entry_type IS NULL OR entry_type != 'comentario')
            GROUP BY pc_number
        """, tuple(pcs))
        for rh in cur.fetchall():
            datas_fus[rh["pc_number"]] = rh[1] or ""
    for r in rows:
        pc = r["pc_number"]
        r["fu_status"] = status_fus.get(pc, r["fu_status"] or "")
        r["last_fu"] = datas_fus.get(pc, r["last_fu"] or "")
    if _e_compras(sectors):
        return rows
    permitidos = {normalizar_setor(s) for s in sectors}
    return [
        r for r in rows
        if normalizar_setor(r.get("requested_sector", "")) in permitidos
    ]


def pedido_permitido(registro: Dict[str, Any],
                     sectors: List[str]) -> bool:
    """True se o pedido esta no escopo do usuario (usado no detalhe)."""
    if _e_compras(sectors):
        return True
    permitidos = {normalizar_setor(s) for s in sectors}
    return normalizar_setor(
        registro.get("requested_sector", "")
    ) in permitidos


# ------------------------------------------------------------
#  Etapa 3 — Almoxarifado: recebimento por item + encerramento
# ------------------------------------------------------------

def get_followup_items_full(pc_number: str) -> List[Dict[str, Any]]:
    """Itens de um pedido com flags de recebimento (portal)."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, item_description, COALESCE(received, 0),
               received_at, received_by
        FROM followup_items
        WHERE pc_number = ?
        ORDER BY id
    """, (pc_number,))
    return [
        {"id": r[0], "item": r[1], "received": bool(r[2]),
         "received_at": r[3] or "", "received_by": r[4] or ""}
        for r in cur.fetchall()
    ]


def receber_item(item_id: int, user: str) -> Optional[str]:
    """Marca um item como recebido pelo almoxarifado.

    Returns:
        O pc_number do item, para o portal checar encerramento.
    """
    conn = get_db()
    cur = conn.cursor()
    cur.execute("BEGIN IMMEDIATE")
    cur.execute(
        "SELECT pc_number FROM followup_items WHERE id = ?", (item_id,))
    row = cur.fetchone()
    if row is None:
        conn.rollback()
        return None
    pc = row[0]
    cur.execute(
        "UPDATE followup_items SET received = 1, received_at = ?, "
        "received_by = ? WHERE id = ?",
        (datetime.now().isoformat(), user, item_id),
    )
    conn.commit()
    return pc


def pedido_todos_recebidos(pc_number: str) -> bool:
    """True se o pedido tem itens e TODOS estao recebidos."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*), COALESCE(SUM(received), 0) "
        "FROM followup_items WHERE pc_number = ?", (pc_number,))
    total, recebidos = cur.fetchone()
    return total > 0 and recebidos == total


def encerrar_pedido_almoxarifado(pc_number: str, user: str) -> bool:
    """fu_status -> 'Encerramento' + entrada no historico.

    Chamado pelo portal quando o ultimo item e sinalizado. Retorna
    True se encerrou agora (False se ja estava encerrado).
    """
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("BEGIN IMMEDIATE")
        cur.execute(
            "SELECT fu_status FROM followup_records WHERE pc_number = ?",
            (pc_number,))
        row = cur.fetchone()
        if row is None:
            conn.rollback()
            return False
        if (row[0] or "") == "Encerramento":
            conn.rollback()
            return False
        agora = datetime.now().isoformat()
        cur.execute("""
            UPDATE followup_records
            SET fu_status = 'Encerramento', last_user = ?, last_update = ?
            WHERE pc_number = ?
        """, (user, agora, pc_number))
        cur.execute("""
            INSERT INTO followup_history (pc_number, user_windows, fu_status,
                                          observation, promised_date,
                                          reminder_date, created_at)
            VALUES (?, ?, 'Encerramento',
                    'Todos os itens recebidos — sinalizado pelo almoxarifado',
                    '', '', ?)
        """, (pc_number, user, agora))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


# ------------------------------------------------------------
#  Etapa 4 — Acompanhar pedido (watch) do portal
# ------------------------------------------------------------

def acompanhar_pedido(username: str, pc_number: str) -> None:
    conn = get_db()
    conn.execute(
        "INSERT OR IGNORE INTO portal_watch (username, pc_number, "
        "created_at) VALUES (?, ?, ?)",
        (username, pc_number, datetime.now().isoformat()),
    )
    conn.commit()


def desacompanhar_pedido(username: str, pc_number: str) -> bool:
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "DELETE FROM portal_watch WHERE username = ? AND pc_number = ?",
        (username, pc_number),
    )
    conn.commit()
    return cur.rowcount > 0


def listar_acompanhados(username: str) -> List[str]:
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT pc_number FROM portal_watch WHERE username = ? "
        "ORDER BY pc_number", (username,))
    return [r[0] for r in cur.fetchall()]


def list_sectors() -> List[str]:
    """Setores distintos ja vistos no follow-up (coluna C da planilha).

    Alimenta a lista de selecao do admin do portal — sempre atual apos
    um sync, sem hardcode e sem erro de digitacao.
    """
    conn = get_db()
    cur = conn.cursor()
    # GROUP BY COLLATE NOCASE: unifica grafias que diferem so por caixa
    # ("Laboratorio"/"laboratorio") e ordena alfabeticamente ignorando caixa
    cur.execute(
        "SELECT MIN(requested_sector) FROM followup_records "
        "WHERE requested_sector IS NOT NULL "
        "AND TRIM(requested_sector) != '' "
        "GROUP BY requested_sector COLLATE NOCASE "
        "ORDER BY requested_sector COLLATE NOCASE"
    )
    setores = [r[0] for r in cur.fetchall()]
    # 'COMPRAS' nunca aparece como setor requisitante na planilha
    # (compras e quem COMPRA), mas e um papel valido de acesso total —
    # garantido na lista de selecao.
    if not any(s.casefold() == "compras" for s in setores):
        setores.insert(0, "COMPRAS")
    return setores


# ============================================================
#  OPERAÇÕES DE FOLLOW-UP
# ============================================================

def get_followup_list(filter_type: str = "Todos") -> List[Dict[str, Any]]:
    """Lista follow-ups com filtros parametrizados (sem SQL injection).

    Args:
        filter_type: Filtro a aplicar — "Todos", "Alertas" ou "Atrasados".

    Returns:
        Lista de dicionários com os registros de follow-up.
    """
    conn = get_db()
    cursor = conn.cursor()
    today_str = datetime.now().strftime('%Y-%m-%d')

    query = '''
        SELECT pc_number, supplier, item_description, requested_sector, pc_date, excel_status,
               billing_type, purchase_type, fu_status, promised_date, reminder_date, last_user, last_update,
               (SELECT observation FROM followup_history
                WHERE pc_number = followup_records.pc_number
                ORDER BY id DESC LIMIT 1) as last_obs
        FROM followup_records
    '''
    params: List[Any] = []

    if filter_type == "Alertas":
        query += (
            " WHERE reminder_date IS NOT NULL AND reminder_date != ''"
            " AND reminder_date <= date(?, '+3 days')"
        )
        params.append(today_str)
    elif filter_type == "Atrasados":
        query += " WHERE excel_status = ?"
        params.append("EM ATRASO")
    elif filter_type in ("EM ANDAMENTO", "ENTREGA PARCIAL", "EM ATRASO"):
        query += " WHERE excel_status = ?"
        params.append(filter_type)

    query += " ORDER BY pc_date DESC"

    cursor.execute(query, params)
    rows = cursor.fetchall()

    # Busca o status mais recente do histórico para todos os PCs de uma vez
    pc_numbers = [row["pc_number"] for row in rows]
    latest_statuses: Dict[str, str] = {}
    if pc_numbers:
        placeholders = ",".join("?" * len(pc_numbers))
        # Status FU da tabela = ultima movimentacao do pedido. Se for um
        # comentario (entry_type), exibe "Comentário" — comentario e a
        # movimentacao mais recente e nao deve ser pulado.
        cursor.execute(f'''
            SELECT pc_number, fu_status, entry_type FROM followup_history
            WHERE id IN (
                SELECT MAX(id) FROM followup_history
                WHERE pc_number IN ({placeholders})
                GROUP BY pc_number
            )
        ''', tuple(pc_numbers))
        for row_hist in cursor.fetchall():
            if (row_hist["entry_type"] or "tratativa") == "comentario":
                latest_statuses[row_hist["pc_number"]] = "Comentário"
            else:
                latest_statuses[row_hist["pc_number"]] = row_hist["fu_status"]

    # Mescla: se há histórico, usa o status da tratativa mais recente
    result = []
    for row in rows:
        row_dict = dict(row)
        pc = row_dict["pc_number"]
        if pc in latest_statuses:
            row_dict["fu_status"] = latest_statuses[pc]
        result.append(row_dict)

    return result


def add_followup_tratativa(pc_number: str, user_windows: str, fu_status: str, 
                           observation: str, promised_date: str = "", 
                           reminder_date: str = "") -> bool:
    """Registra nova tratativa no histórico e atualiza registro principal."""
    conn = get_db()
    cursor = conn.cursor()
    now_str = datetime.now().isoformat()
    
    try:
        cursor.execute("BEGIN IMMEDIATE")
        
        cursor.execute('''
            INSERT INTO followup_history (pc_number, user_windows, fu_status, observation, 
                                          promised_date, reminder_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (pc_number, user_windows, fu_status, observation, promised_date, reminder_date, now_str))
        
        cursor.execute('''
            UPDATE followup_records
            SET fu_status = ?,
                promised_date = ?,
                reminder_date = ?,
                last_user = ?,
                last_update = ?
            WHERE pc_number = ?
        ''', (fu_status, promised_date, reminder_date, user_windows, now_str, pc_number))
        
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def get_followup_history(pc_number: str) -> List[Dict[str, Any]]:
    """Retorna histórico de tratativas de um PC."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, user_windows, fu_status, observation, promised_date,
               reminder_date, created_at, entry_type
        FROM followup_history
        WHERE pc_number = ?
        ORDER BY id DESC
    ''', (pc_number,))
    return [dict(row) for row in cursor.fetchall()]


def get_historico_entry(entry_id: int) -> Optional[Dict[str, Any]]:
    """Uma entrada do historico (para checar permissao antes de apagar)."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, pc_number, user_windows, entry_type "
        "FROM followup_history WHERE id = ?",
        (entry_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return {"id": row[0], "pc_number": row[1],
            "user_windows": row[2], "entry_type": row[3] or "tratativa"}


def apagar_historico(entry_id: int) -> bool:
    """Remove uma entrada do historico (ja validada pelo chamador)."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM followup_history WHERE id = ?", (entry_id,))
    conn.commit()
    return cur.rowcount > 0


def get_followup_record(pc_number: str) -> Optional[Dict[str, Any]]:
    """Registro unico de follow-up (detalhe do portal)."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT pc_number, supplier, item_description, requested_sector, pc_date,
               excel_status, fu_status, promised_date, reminder_date, last_user,
               last_update, last_fu, billing_type, purchase_type,
               sc_number, cost_center
        FROM followup_records
        WHERE pc_number = ?
    ''', (pc_number,))
    # (excel_status ja estava no SELECT — mantido para o detalhe do portal)
    row = cursor.fetchone()
    return dict(row) if row is not None else None


def add_followup_comment(pc_number: str, user_windows: str,
                         observation: str) -> bool:
    """Comentario de um setor no portal (Etapa 2): entra no historico
    SEM alterar fu_status/datas — compras ve a entrada no app atual."""
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "SELECT fu_status FROM followup_records WHERE pc_number = ?",
            (pc_number,),
        )
        row = cursor.fetchone()
        fu_atual = row[0] if row else ""
        cursor.execute('''
            INSERT INTO followup_history (pc_number, user_windows, fu_status,
                                          observation, promised_date,
                                          reminder_date, created_at,
                                          entry_type)
            VALUES (?, ?, ?, ?, '', '', ?, 'comentario')
        ''', (pc_number, user_windows, fu_atual, observation,
              datetime.now().isoformat()))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def upsert_followup_record(pc_number: str, supplier: str, item_description: str,
                           requested_sector: str, pc_date: str, excel_status: str,
                           billing_type: str = "", purchase_type: str = "",
                           sc_number: str = "", cost_center: str = ""):
    """Insere ou atualiza registro de follow-up vindo do Excel/SharePoint.

    IMPORTANTE: campos de tratativa (fu_status, promised_date, reminder_date,
    last_user) NÃO são sobrescritos em update — preservam o estado manual do
    usuário entre sincronizações.

    Quando purchase_type == "Serviços", o fu_status inicial é "Serviço"
    em vez de "Pendente".
    """
    conn = get_db()
    cursor = conn.cursor()
    
    # Determina fu_status inicial para novos registros
    initial_fu_status = "Serviço" if purchase_type.strip().upper() == "SERVIÇOS" else "Pendente"
    
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute('''
            INSERT INTO followup_records (pc_number, supplier, item_description,
                                          requested_sector, pc_date, excel_status, billing_type, purchase_type, fu_status, last_update,
                                          sc_number, cost_center)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(pc_number) DO UPDATE SET
                supplier=excluded.supplier,
                item_description=excluded.item_description,
                requested_sector=excluded.requested_sector,
                pc_date=excluded.pc_date,
                excel_status=excluded.excel_status,
                billing_type=excluded.billing_type,
                purchase_type=excluded.purchase_type,
                last_update=excluded.last_update,
                sc_number=excluded.sc_number,
                cost_center=excluded.cost_center
        ''', (pc_number, supplier, item_description, requested_sector,
              pc_date, excel_status, billing_type, purchase_type, initial_fu_status, datetime.now().isoformat(),
              sc_number, cost_center))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def clear_followup_records():
    """Limpa todos os registros de follow-up (usado antes de re-sync)."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM followup_records")
    conn.commit()


def clear_followup_items():
    """Limpa todos os itens de follow-up (usado antes de re-sync)."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM followup_items")
    conn.commit()


def add_followup_item(pc_number: str, item_description: str):
    """Adiciona um item ao follow-up de um PC.

    Cada PC pode ter múltiplos itens (uma linha na planilha = um item).

    Args:
        pc_number: Número do PC.
        item_description: Descrição do item.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO followup_items (pc_number, item_description)
        VALUES (?, ?)
    ''', (pc_number, item_description))
    conn.commit()


def get_followup_items(pc_number: str) -> List[str]:
    """Retorna todos os itens de um PC.

    Args:
        pc_number: Número do PC.

    Returns:
        Lista de descricoes de itens.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT item_description FROM followup_items
        WHERE pc_number = ?
        ORDER BY id
    ''', (pc_number,))
    return [row[0] for row in cursor.fetchall()]


# ============================================================
#  OPERAÇÕES DE USUÁRIO
# ============================================================

def check_user_access(windows_user: str) -> Dict[str, Any]:
    """Verifica permissão do usuário. Retorna user se não existir."""
    conn = get_db()
    cursor = conn.cursor()
    clean_user = windows_user.split("\\")[-1].lower()
    
    cursor.execute("SELECT role FROM users_permissions WHERE LOWER(windows_user) = ?", (clean_user,))
    row = cursor.fetchone()
    
    if row:
        return {"success": True, "windows_user": clean_user, "role": row[0]}
    else:
        # Auto-cadastra como user na primeira vez
        cursor.execute('''
            INSERT INTO users_permissions (windows_user, role, created_at)
            VALUES (?, 'user', ?)
        ''', (clean_user, datetime.now().isoformat()))
        conn.commit()
        return {"success": True, "windows_user": clean_user, "role": "user"}


def add_admin_user(windows_user: str) -> Dict[str, Any]:
    """Promove usuário a admin."""
    conn = get_db()
    cursor = conn.cursor()
    clean_user = windows_user.split("\\")[-1].lower()
    
    cursor.execute('''
        INSERT INTO users_permissions (windows_user, role, created_at)
        VALUES (?, 'admin', ?)
        ON CONFLICT(windows_user) DO UPDATE SET role='admin'
    ''', (clean_user, datetime.now().isoformat()))
    conn.commit()
    
    return {"success": True, "message": f"Usuário '{clean_user}' configurado como Admin."}


def user_exists(windows_user: str) -> bool:
    """Verifica se um usuário já foi cadastrado (auto ou manual)."""
    conn = get_db()
    cursor = conn.cursor()
    clean_user = windows_user.split("\\")[-1].lower()
    cursor.execute(
        "SELECT 1 FROM users_permissions WHERE LOWER(windows_user) = ?",
        (clean_user,)
    )
    return cursor.fetchone() is not None


def get_all_users() -> List[Dict[str, Any]]:
    """Lista todos os usuários cadastrados."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT windows_user, role, created_at FROM users_permissions ORDER BY windows_user")
    return [dict(row) for row in cursor.fetchall()]


# ============================================================
#  CONFIGURAÇÕES
# ============================================================

def get_config(key: str, default: str = "") -> str:
    """Lê configuração do banco."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT key_value FROM config WHERE key_name = ?", (key,))
    row = cursor.fetchone()
    return row[0] if row else default


def set_config(key: str, value: str):
    """Grava configuração no banco."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO config (key_name, key_value)
        VALUES (?, ?)
        ON CONFLICT(key_name) DO UPDATE SET key_value=excluded.key_value
    ''', (key, value))
    conn.commit()

# ============================================================
#  SENHA DE ADMINISTRADOR (ações destrutivas)
# ============================================================

def _hash_admin_password(password: str) -> str:
    """Hash SHA-256 da senha de admin. Nunca armazenar texto puro."""
    import hashlib
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def admin_password_is_set() -> bool:
    """Indica se já existe senha de admin configurada."""
    return bool(get_config("admin_password_hash", ""))


def set_admin_password(new_password: str) -> None:
    """Define ou troca a senha de admin (armazena apenas o hash)."""
    if not new_password or len(new_password) < 4:
        raise ValueError("A senha deve ter pelo menos 4 caracteres.")
    set_config("admin_password_hash", _hash_admin_password(new_password))


def verify_admin_password(password: str) -> bool:
    """Confere a senha informada com o hash armazenado."""
    stored = get_config("admin_password_hash", "")
    if not stored:
        return False
    import hmac
    return hmac.compare_digest(stored, _hash_admin_password(password or ""))


# ============================================================
#  EXCLUSÃO DE FOLLOW-UPS (ação destrutiva, exige senha)
# ============================================================

def delete_followup(pc_number: str) -> int:
    """Apaga todos os dados de follow-up de um PC.

    Remove registro atual, histórico de tratativas e itens.

    Args:
        pc_number: Número do PC (ex.: "0905-2026").

    Returns:
        Total de linhas removidas nas três tabelas.
    """
    conn = get_db()
    cursor = conn.cursor()
    total = 0
    for table in ("followup_records", "followup_history", "followup_items"):
        cursor.execute(f"DELETE FROM {table} WHERE pc_number = ?", (pc_number,))
        total += cursor.rowcount
    conn.commit()
    return total


def delete_all_followups() -> int:
    """Apaga TODOS os follow-ups (registros, histórico e itens).

    Returns:
        Total de linhas removidas nas três tabelas.
    """
    conn = get_db()
    cursor = conn.cursor()
    total = 0
    for table in ("followup_records", "followup_history", "followup_items"):
        cursor.execute(f"DELETE FROM {table}")
        total += cursor.rowcount
    conn.commit()
    return total
