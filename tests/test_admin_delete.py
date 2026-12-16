# ============================================================
#  tests/test_admin_delete.py
#  Senha de admin + exclusão destrutiva de follow-ups.
#
#  Usa banco SQLite temporário — nunca toca o banco real.
# ============================================================

import sqlite3

import pytest

import server.database as db_mod


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Banco temporário com as tabelas de follow-up e config."""
    db_file = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_file), check_same_thread=False)
    conn.execute("""
        CREATE TABLE followup_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pc_number TEXT NOT NULL, fu_status TEXT
        )""")
    conn.execute("""
        CREATE TABLE followup_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pc_number TEXT NOT NULL, user_windows TEXT NOT NULL,
            fu_status TEXT, observation TEXT NOT NULL,
            promised_date TEXT, reminder_date TEXT, created_at DATETIME NOT NULL
        )""")
    conn.execute("""
        CREATE TABLE followup_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pc_number TEXT NOT NULL, item_description TEXT NOT NULL
        )""")
    conn.execute("""
        CREATE TABLE config (key_name TEXT PRIMARY KEY, key_value TEXT NOT NULL)""")
    conn.commit()
    monkeypatch.setattr(db_mod, "get_db", lambda: conn)
    yield conn
    conn.close()


def _seed(conn):
    conn.execute("INSERT INTO followup_records (pc_number, fu_status) VALUES ('0001-2026', 'Pendente')")
    conn.execute("INSERT INTO followup_records (pc_number, fu_status) VALUES ('0002-2026', 'Pendente')")
    conn.execute("INSERT INTO followup_history (pc_number, user_windows, observation, created_at) "
                 "VALUES ('0001-2026', 'jsouza', 'obs', '2026-08-18')")
    conn.execute("INSERT INTO followup_items (pc_number, item_description) VALUES ('0001-2026', 'item')")
    conn.commit()


# ============================================================
#  SENHA DE ADMIN
# ============================================================

class TestAdminPassword:
    def test_sem_senha_definida(self, temp_db):
        assert not db_mod.admin_password_is_set()
        assert not db_mod.verify_admin_password("qualquer")

    def test_define_e_verifica(self, temp_db):
        db_mod.set_admin_password("segredo123")
        assert db_mod.admin_password_is_set()
        assert db_mod.verify_admin_password("segredo123")
        assert not db_mod.verify_admin_password("errada")
        assert not db_mod.verify_admin_password("")

    def test_senha_curta_rejeitada(self, temp_db):
        with pytest.raises(ValueError):
            db_mod.set_admin_password("abc")

    def test_hash_nao_armazena_texto_puro(self, temp_db):
        db_mod.set_admin_password("segredo123")
        stored = db_mod.get_config("admin_password_hash")
        assert stored != "segredo123"
        assert len(stored) == 64  # sha256 hex


# ============================================================
#  EXCLUSÃO DE FOLLOW-UPS
# ============================================================

class TestDeleteFollowups:
    def test_delete_pc_especifico(self, temp_db):
        _seed(temp_db)
        deleted = db_mod.delete_followup("0001-2026")
        assert deleted == 3  # record + history + item
        # PC 0002 intacto
        row = temp_db.execute(
            "SELECT pc_number FROM followup_records WHERE pc_number = '0002-2026'"
        ).fetchone()
        assert row is not None

    def test_delete_pc_inexistente(self, temp_db):
        _seed(temp_db)
        assert db_mod.delete_followup("9999-2026") == 0

    def test_delete_todos(self, temp_db):
        _seed(temp_db)
        deleted = db_mod.delete_all_followups()
        assert deleted == 4
        for table in ("followup_records", "followup_history", "followup_items"):
            assert temp_db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
