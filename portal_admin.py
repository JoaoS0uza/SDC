# ============================================================
#  portal_admin.py — gerencia acessos ao Portal de Tratativas
#  (linha de comando, provisorio ate a Etapa 4 trazer a tela
#  na aba Admin do app).
#
#  USO:
#    python portal_admin.py add <usuario> <papel> <setor1,setor2,...>
#    python portal_admin.py list
#    python portal_admin.py remove <usuario>
#
#  <papel>: setor | almoxarifado
#  <setor>: nome por extenso como na planilha (coluna C), ex.: compras.
#           "compras" enxerga todos os pedidos.
#  <usuario>: login Windows (sem dominio), ex.: jsouza
# ============================================================
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from server.database import (  # noqa: E402
    delete_portal_access,
    get_portal_access,
    list_portal_access,
    upsert_portal_access,
)


def cmd_add(args: list) -> int:
    if len(args) < 3:
        print("uso: portal_admin.py add <usuario> <papel> <setor1,setor2,...>")
        return 1
    username, role, sectors = args[0], args[1], args[2]
    if role not in ("usuario", "almoxarifado", "admin"):
        print("papel invalido: use 'usuario', 'almoxarifado' ou 'admin'")
        return 1
    upsert_portal_access(username, role, sectors)
    print(f"ok: {username} -> papel={role}, setores={sectors}")
    return 0


def cmd_list(_: list) -> int:
    acessos = list_portal_access()
    if not acessos:
        print("nenhum acesso cadastrado")
        return 0
    for a in acessos:
        print(f"  {a['username']:<20} papel={a['role']:<13} CCs={', '.join(a['ccs'])}")
    return 0


def cmd_remove(args: list) -> int:
    if len(args) < 1:
        print("uso: portal_admin.py remove <usuario>")
        return 1
    if delete_portal_access(args[0]):
        print(f"ok: acesso de {args[0]} removido")
    else:
        print(f"usuario {args[0]} nao tinha acesso")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd, args = sys.argv[1], sys.argv[2:]
    funcs = {"add": cmd_add, "list": cmd_list, "remove": cmd_remove}
    func = funcs.get(cmd)
    if func is None:
        print(f"comando desconhecido: {cmd}")
        print(__doc__)
        return 1
    return func(args)


if __name__ == "__main__":
    sys.exit(main())
