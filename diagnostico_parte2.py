# ============================================================
#  diagnostico_parte2.py
#  Medidas finais ANTES da correcao de indexacao.
#  Todas as fases sao leitura no banco real (mode=ro), exceto a
#  FASE D que indexa 2021 e 2019 em banco TEMPORARIO isolado.
#
#    FASE A - Cronologia: quando cada ano foi indexado por ultima vez
#    FASE B - Orfaos: registros no banco cujo folder_name NAO existe
#             mais no disco (teoria do renomeamento)
#    FASE C - Parser REAL sobre TODOS os anos (foco 2021/2019)
#    FASE D - Indexacao isolada de 2021 e 2019 no banco temporario:
#             tempo real + % que cairia no fallback
# ============================================================

import os
import sys
import time
import sqlite3
import tempfile
import traceback
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
except Exception:
    pass

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

R: dict = {}


def secao(t: str) -> None:
    print("")
    print("=" * 64)
    print(t)
    print("=" * 64)


def item(n: str, v: str) -> None:
    print(f"  {n:<46} {v}")


def ok(m: str) -> None:
    print(f"  [OK]   {m}")


def falha(m: str) -> None:
    print(f"  [FALHOU] {m}")


def aviso(m: str) -> None:
    print(f"  [AVISO] {m}")


# ============================================================
#  FASE A — CRONOLOGIA DO BANCO REAL
# ============================================================
def fase_a() -> None:
    from server.config import DB_PATH
    secao("FASE A — QUANDO CADA ANO FOI INDEXADO PELA ULTIMA VEZ")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(year,'(vazio)'), COUNT(*), "
            "MIN(last_updated), MAX(last_updated) "
            "FROM orders GROUP BY year ORDER BY year"
        )
        linhas = cur.fetchall()
        print("  ano        qtd    primeira indexacao      ultima indexacao")
        for ano, qtd, mn, mx in linhas:
            print(f"  {str(ano):<10} {qtd:<6} {str(mn):<23} {mx}")
        cur.execute("SELECT MAX(last_updated) FROM orders")
        item("Mais recente no banco (geral)", str(cur.fetchone()[0]))
        R["cronologia"] = linhas
    finally:
        conn.close()


# ============================================================
#  FASE B — ORFAOS: NO BANCO, FORA DO DISCO
# ============================================================
def fase_b() -> None:
    from server.config import YEAR_FOLDERS, DB_PATH
    secao("FASE B — REGISTROS NO BANCO CUJO folder_name NAO EXISTE NO DISCO")
    # nomes no disco por ano
    no_disco: dict = {}
    for pasta in YEAR_FOLDERS:
        if not os.path.exists(pasta):
            aviso(f"inacessivel: {pasta}")
            continue
        ano = pasta.rsplit(" ", 1)[-1]
        nomes = set()
        try:
            with os.scandir(pasta) as it:
                for e in it:
                    if e.is_dir():
                        nomes.add(e.name.casefold())
        except Exception as exc:
            falha(f"scandir: {exc}")
            continue
        no_disco[ano] = nomes

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    total_orfaos = 0
    try:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT year FROM orders ORDER BY year")
        for (ano,) in cur.fetchall():
            cur.execute(
                "SELECT folder_name FROM orders WHERE year = ?",
                (str(ano),),
            )
            nomes_db = [r[0] for r in cur.fetchall()]
            disco = no_disco.get(str(ano))
            if disco is None:
                continue
            orfaos = [n for n in nomes_db if n.casefold() not in disco]
            if orfaos:
                falha(f"ano {ano}: {len(orfaos)} de {len(nomes_db)} orfaos "
                      f"(renomeadas/deletadas)")
                for e in orfaos[:5]:
                    aviso(f"  exemplo orfao: {e}")
            else:
                ok(f"ano {ano}: nenhum orfao ({len(nomes_db)} registros)")
            total_orfaos += len(orfaos)
    finally:
        conn.close()
    item("TOTAL de orfaos no banco", str(total_orfaos))
    R["orfaos"] = total_orfaos


# ============================================================
#  FASE C — PARSER REAL SOBRE TODOS OS ANOS
# ============================================================
def fase_c() -> None:
    from server.folder_parsers import parse_folder_name
    from server.config import YEAR_FOLDERS
    secao("FASE C — PARSER REAL SOBRE TODOS OS ANOS (amostra 400/ano)")
    R["fallback_por_ano"] = {}
    for pasta in YEAR_FOLDERS:
        if not os.path.exists(pasta):
            continue
        ano = pasta.rsplit(" ", 1)[-1]
        total = rec = 0
        exemplos: list = []
        try:
            with os.scandir(pasta) as it:
                for e in it:
                    if total >= 400:
                        break
                    if not e.is_dir():
                        continue
                    total += 1
                    r = parse_folder_name(e.name)
                    if r.pc_number:
                        rec += 1
                    elif len(exemplos) < 4:
                        exemplos.append(e.name)
        except Exception as exc:
            falha(f"{pasta}: {exc}")
            continue
        if total:
            fb = total - rec
            pct = fb * 100.0 / total
            tag = "OK" if pct < 10 else "ATENCAO"
            print(f"  [{tag}] ano {ano}: {fb}/{total} fallback ({pct:.1f}%)")
            for e in exemplos:
                aviso(f"  nao reconhecido ({ano}): {e}")
            R["fallback_por_ano"][ano] = pct


# ============================================================
#  FASE D — INDEXACAO ISOLADA DE 2021 E 2019 (banco temporario)
# ============================================================
def fase_d() -> None:
    import server.database as dbmod
    secao("FASE D — INDEXACAO REAL DE 2021 E 2019 EM BANCO TEMPORARIO")
    tmp = os.path.join(tempfile.gettempdir(), "sdc_diag_parte2.db")
    for s in ("", "-wal", "-shm"):
        try:
            os.remove(tmp + s)
        except OSError:
            pass
    R["index_2021"] = R["index_2019"] = None
    try:
        dbmod.DB_PATH = tmp
        if hasattr(dbmod.db._local, "conn"):
            dbmod.db._local.conn = None
        from server.indexer import OrderIndexer
        from server.config import YEAR_FOLDERS

        alvos = [p for p in YEAR_FOLDERS if p.endswith(("2021", "2019"))]
        idx = OrderIndexer()
        for alvo in alvos:
            ano = alvo.rsplit(" ", 1)[-1]
            t0 = time.perf_counter()
            try:
                count = idx.index_directory(alvo)
            except Exception as exc:
                falha(f"index {ano}: {exc}")
                traceback.print_exc()
                continue
            dt = time.perf_counter() - t0
            item(f"Ano {ano} indexado", f"{count} pastas em {dt:.1f}s")
            R[f"index_{ano}"] = count
            R[f"tempo_{ano}"] = dt
        dbmod.db.close()
        # quantas ficaram com PC vazio no temporario
        conn = sqlite3.connect(tmp)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT year, COUNT(*) FROM orders WHERE pc_number = '' "
                "OR pc_number IS NULL GROUP BY year"
            )
            vazios = cur.fetchall()
            if vazios:
                for ano, qtd in vazios:
                    falha(f"no banco temporario, ano {ano}: {qtd} com PC vazio")
                    R[f"vazio_{ano}"] = qtd
            else:
                ok("Nenhuma pasta com PC vazio no banco temporario")
        finally:
            conn.close()
        ok("Fim da indexacao isolada")
    finally:
        for s in ("", "-wal", "-shm"):
            try:
                os.remove(tmp + s)
            except OSError:
                pass


def resumo() -> None:
    secao("RESUMO PARA DECISAO")
    fb21 = R.get("fallback_por_ano", {}).get("2021")
    fb19 = R.get("fallback_por_ano", {}).get("2019")
    item("% fallback parser 2021", f"{fb21:.1f}%" if fb21 is not None else "?")
    item("% fallback parser 2019", f"{fb19:.1f}%" if fb19 is not None else "?")
    item("orfaos no banco real", str(R.get("orfaos", "?")))
    item("indexacao teste 2021", str(R.get("index_2021", "?")))
    item("indexacao teste 2019", str(R.get("index_2019", "?")))
    print("")
    print("  DECISAO:")
    if fb21 is not None and fb19 is not None and fb21 < 10 and fb19 < 10:
        print("    >> Parser cobre 2021/2019. SEGURO implementar a correcao")
        print("    >> (reindex por ano) e reindexar 2019 e 2021 em seguida.")
    else:
        print("    >> Parser com fallback alto em 2021/2019. ANTES de reindexar,")
        print("    >> ajustar server/folder_parsers.py com os exemplos acima.")


def main() -> int:
    print("=" * 64)
    print("DIAGNOSTICO PARTE 2 — MEDIDAS FINAIS ANTES DA CORRECAO")
    print("=" * 64)
    try:
        fase_a()
        fase_b()
        fase_c()
        fase_d()
        resumo()
    except Exception:
        falha("Excecao inesperada:")
        traceback.print_exc()
    print("")
    input("Pressione Enter para sair...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
