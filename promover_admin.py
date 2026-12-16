# ============================================================
#  promover_admin.py — Promove usuario Windows a admin (SNF Compras)
#
#  Resolve o bootstrap do primeiro administrador: a interface so
#  permite promover quem ja eh admin, entao o primeiro admin precisa
#  ser criado direto no banco — UMA vez, com o servidor parado ou
#  em execucao (WAL permite escrita concorrente segura).
#
#  Uso (na maquina do servidor):
#    python promover_admin.py              -> promove o usuario logado
#    python promover_admin.py tmoreira     -> promove outro usuario
#
#  Apos rodar, feche e reabra o cliente (a role eh lida no startup).
# ============================================================

import os
import sqlite3
import sys

# Caminhos possiveis do banco: exe instalado (ProgramData) ou modo fonte
_CANDIDATE_PATHS = [
    os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
                 "SNF_ConsultaPCs", "Server", "data", "po_storage.db"),
    r"C:\SNF\snf_compras\data\po_storage.db",
]


def _find_db() -> str:
    for path in _CANDIDATE_PATHS:
        if os.path.exists(path):
            return path
    return _CANDIDATE_PATHS[0]  # para mensagem de erro coerente


DB_PATH = _find_db()


def main() -> int:
    user = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("USERNAME", ""))
    user = user.strip().lower()

    if not user:
        print("ERRO: nao foi possivel detectar o usuario Windows.")
        print("Rode: python promover_admin.py SEU_USUARIO")
        return 1

    if not os.path.exists(DB_PATH):
        print(f"ERRO: banco nao encontrado em {DB_PATH}")
        print("Suba o servidor ao menos uma vez (ele cria o banco) e tente de novo.")
        return 1

    print(f"Banco usado: {DB_PATH}")
    print(f"Usuario:     {user}")

    conn = sqlite3.connect(DB_PATH)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "users_permissions" not in tables:
            print("ERRO: tabela users_permissions nao existe.")
            print("Suba o servidor uma vez (ele cria o schema) e tente de novo.")
            return 1

        row = conn.execute(
            "SELECT role FROM users_permissions WHERE LOWER(windows_user) = ?",
            (user,),
        ).fetchone()

        if row:
            old_role = row[0]
            conn.execute(
                "UPDATE users_permissions SET role = 'admin' "
                "WHERE LOWER(windows_user) = ?",
                (user,),
            )
            acao = f"atualizado (role anterior: '{old_role}')"
        else:
            conn.execute(
                "INSERT INTO users_permissions (windows_user, role, created_at) "
                "VALUES (?, 'admin', datetime('now'))",
                (user,),
            )
            acao = "cadastrado"

        conn.commit()

        final = conn.execute(
            "SELECT role FROM users_permissions WHERE LOWER(windows_user) = ?",
            (user,),
        ).fetchone()
        print(f"OK: usuario '{user}' {acao}. Role atual: {final[0]}")
        print("Feche e reabra o cliente para aplicar.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
