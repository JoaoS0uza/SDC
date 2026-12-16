# ============================================================
#  client/database.py
#  Banco local: fila persistente + índice FTS5 fallback
#  Refatorado (A3): conexões persistentes com WAL.
# ============================================================

import os
import sqlite3
import json
import atexit
from datetime import datetime
from typing import List, Dict, Any, Optional

from .config import LOCAL_APP_DIR

DB_DIR = os.path.join(LOCAL_APP_DIR, "Database")
os.makedirs(DB_DIR, exist_ok=True)

QUEUE_DB = os.path.join(DB_DIR, "pending_queue.db")
INDEX_DB = os.path.join(DB_DIR, "local_index.db")


class LocalDatabase:
    """Gerencia banco local do cliente: fila + índice FTS5 fallback.

    Mantém conexões SQLite persistentes por instância, com
    journal_mode=WAL para melhor concorrencia leitura/escrita.
    """

    def __init__(self) -> None:
        self._conn_queue: Optional[sqlite3.Connection] = None
        self._conn_index: Optional[sqlite3.Connection] = None
        self._init_queue_db()
        self._init_index_db()
        atexit.register(self.close)

    def _open_db(self, path: str) -> sqlite3.Connection:
        """Abre conexão SQLite com WAL e configurações otimizadas para cliente."""
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_queue_db(self) -> None:
        """Cria fila persistente de operações pendentes."""
        self._conn_queue = self._open_db(QUEUE_DB)
        cursor = self._conn_queue.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS pending_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at DATETIME NOT NULL,
                retry_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending'
            )
        """)
        self._conn_queue.commit()

    def _init_index_db(self) -> None:
        """Cria índice FTS5 local para busca offline."""
        self._conn_index = self._open_db(INDEX_DB)
        cursor = self._conn_index.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pc_number TEXT,
                year TEXT,
                supplier TEXT,
                folder_name TEXT UNIQUE,
                full_path TEXT,
                last_updated DATETIME
            )
        """)

        cursor.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS pdf_fts USING fts5(
                folder_name UNINDEXED,
                pdf_content,
                content='',
                content_rowid='id'
            )
        """)

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_local_supplier ON orders(supplier)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_local_pc ON orders(pc_number)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_local_year ON orders(year)")

        # Tabela de itens de follow-up (múltiplos itens por PC)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS followup_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pc_number TEXT NOT NULL,
                item_description TEXT NOT NULL
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_local_items_pc ON followup_items(pc_number)")

        self._conn_index.commit()

    # ============================================================
    #  FILA PERSISTENTE
    # ============================================================

    def enqueue(self, endpoint: str, payload: dict) -> None:
        """Adiciona operação a fila local."""
        cursor = self._conn_queue.cursor()
        cursor.execute("""
            INSERT INTO pending_queue (endpoint, payload, created_at, status)
            VALUES (?, ?, ?, 'pending')
        """, (endpoint, json.dumps(payload), datetime.now().isoformat()))
        self._conn_queue.commit()

    def get_pending(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retorna itens pendentes da fila."""
        cursor = self._conn_queue.cursor()
        cursor.execute("""
            SELECT id, endpoint, payload, created_at, retry_count
            FROM pending_queue
            WHERE status = 'pending' AND retry_count < 10
            ORDER BY created_at ASC
            LIMIT ?
        """, (limit,))
        rows = cursor.fetchall()
        return [
            {
                "id": r[0],
                "endpoint": r[1],
                "payload": json.loads(r[2]),
                "created_at": r[3],
                "retry_count": r[4],
            }
            for r in rows
        ]

    def mark_synced(self, item_id: int) -> None:
        """Marca item como sincronizado (remove da fila)."""
        cursor = self._conn_queue.cursor()
        cursor.execute("DELETE FROM pending_queue WHERE id = ?", (item_id,))
        self._conn_queue.commit()

    def mark_failed(self, item_id: int) -> None:
        """Incrementa retry_count."""
        cursor = self._conn_queue.cursor()
        cursor.execute(
            "UPDATE pending_queue SET retry_count = retry_count + 1 WHERE id = ?",
            (item_id,),
        )
        self._conn_queue.commit()

    def get_pending_count(self) -> int:
        """Retorna número de itens pendentes."""
        cursor = self._conn_queue.cursor()
        cursor.execute("SELECT COUNT(*) FROM pending_queue WHERE status = 'pending'")
        return cursor.fetchone()[0]

    # ============================================================
    #  ÍNDICE LOCAL (Fallback Offline)
    # ============================================================

    def upsert_local_order(
        self,
        pc_number: str,
        year: str,
        supplier: str,
        folder_name: str,
        full_path: str,
        pdf_content: str = "",
    ) -> None:
        """Atualiza índice local."""
        cursor = self._conn_index.cursor()
        now = datetime.now().isoformat()

        try:
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("""
                INSERT INTO orders (pc_number, year, supplier, folder_name, full_path, last_updated)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(folder_name) DO UPDATE SET
                    pc_number=excluded.pc_number,
                    year=excluded.year,
                    supplier=excluded.supplier,
                    full_path=excluded.full_path,
                    last_updated=excluded.last_updated
            """, (pc_number, year, supplier, folder_name, full_path, now))

            cursor.execute("DELETE FROM pdf_fts WHERE folder_name = ?", (folder_name,))
            cursor.execute("""
                INSERT INTO pdf_fts (folder_name, pdf_content)
                VALUES (?, ?)
            """, (folder_name, pdf_content))

            self._conn_index.commit()
        except Exception:
            self._conn_index.rollback()
            raise

    def search_local(
        self, query: str, search_type: str = "supplier", limit: int = 500
    ) -> List[Dict[str, Any]]:
        """Busca no índice local (modo offline)."""
        cursor = self._conn_index.cursor()
        results: List[Dict[str, Any]] = []

        if search_type == "material":
            cursor.execute("""
                SELECT o.supplier, o.folder_name, o.pc_number, o.year, o.full_path
                FROM pdf_fts f
                JOIN orders o ON o.folder_name = f.folder_name
                WHERE pdf_fts MATCH ?
                LIMIT ?
            """, (query, limit))
            results = [
                {"supplier": r[0], "folder_name": r[1], "pc_number": r[2],
                 "year": r[3], "full_path": r[4]}
                for r in cursor.fetchall()
            ]

            if len(results) < 10:
                cursor.execute("""
                    SELECT supplier, folder_name, pc_number, year, full_path
                    FROM orders
                    WHERE folder_name LIKE ?
                    LIMIT ?
                """, (f"%{query}%", limit))
                results = [
                    {"supplier": r[0], "folder_name": r[1], "pc_number": r[2],
                     "year": r[3], "full_path": r[4]}
                    for r in cursor.fetchall()
                ]

        elif search_type == "supplier":
            cursor.execute("""
                SELECT supplier, folder_name, pc_number, year, full_path
                FROM orders
                WHERE supplier LIKE ? OR folder_name LIKE ?
                LIMIT ?
            """, (f"%{query}%", f"%{query}%", limit))
            results = [
                {"supplier": r[0], "folder_name": r[1], "pc_number": r[2],
                 "year": r[3], "full_path": r[4]}
                for r in cursor.fetchall()
            ]

        else:  # order
            cursor.execute("""
                SELECT supplier, folder_name, pc_number, year, full_path
                FROM orders
                WHERE pc_number LIKE ? OR folder_name LIKE ?
                LIMIT ?
            """, (f"%{query}%", f"%{query}%", limit))
            results = [
                {"supplier": r[0], "folder_name": r[1], "pc_number": r[2],
                 "year": r[3], "full_path": r[4]}
                for r in cursor.fetchall()
            ]

        return results

    def clear_local_index(self) -> None:
        """Limpa índice local."""
        cursor = self._conn_index.cursor()
        cursor.execute("DELETE FROM pdf_fts")
        cursor.execute("DELETE FROM orders")
        self._conn_index.commit()

    def get_local_count(self) -> int:
        """Retorna número de pedidos no índice local."""
        cursor = self._conn_index.cursor()
        cursor.execute("SELECT COUNT(*) FROM orders")
        return cursor.fetchone()[0]

    # ============================================================
    #  ITENS DE FOLLOW-UP LOCAL (Fallback Offline)
    # ============================================================

    def clear_local_followup_items(self) -> None:
        """Limpa todos os itens de follow-up locais."""
        cursor = self._conn_index.cursor()
        cursor.execute("DELETE FROM followup_items")
        self._conn_index.commit()

    def clear_local_followup_items_for_pc(self, pc_number: str) -> None:
        """Limpa itens de follow-up locais de um PC específico."""
        cursor = self._conn_index.cursor()
        cursor.execute(
            "DELETE FROM followup_items WHERE pc_number = ?", (pc_number,)
        )
        self._conn_index.commit()

    def add_local_followup_item(self, pc_number: str, item_description: str) -> None:
        """Adiciona um item de follow-up local."""
        cursor = self._conn_index.cursor()
        cursor.execute("""
            INSERT INTO followup_items (pc_number, item_description)
            VALUES (?, ?)
        """, (pc_number, item_description))
        self._conn_index.commit()

    def get_local_followup_items(self, pc_number: str) -> List[str]:
        """Retorna todos os itens de um PC no banco local."""
        cursor = self._conn_index.cursor()
        cursor.execute("""
            SELECT item_description FROM followup_items
            WHERE pc_number = ?
            ORDER BY id
        """, (pc_number,))
        return [row[0] for row in cursor.fetchall()]

    def close(self) -> None:
        """Fecha todas as conexões abertas de forma segura."""
        if self._conn_queue:
            try:
                self._conn_queue.close()
            except Exception:
                pass
            self._conn_queue = None
        if self._conn_index:
            try:
                self._conn_index.close()
            except Exception:
                pass
            self._conn_index = None


# Instância global
local_db = LocalDatabase()