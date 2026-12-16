# ============================================================
#  diagnostico_definitivo.py
#  Teste definitivo da cadeia de indexacao do SDC.
#
#  RODE ESTE SCRIPT DO MESMO MODO QUE VOCE ABRE O SERVIDOR
#  (mesmo console, mesmo atalho, mesma elevacao/admin).
#
#  O que ele testa, usando o CODIGO REAL de producao:
#    FASE 0 - Contexto: usuario, elevacao, mapeamento Z: (net use)
#    FASE 1 - Acesso as pastas: caminho puro vs caminho com prefixo \\?\
#    FASE 2 - Parser real (server.folder_parsers) sobre pastas reais do Z:
#    FASE 3 - Banco REAL: integridade, totais, PCs vazios por ano (so leitura)
#    FASE 4 - Divergencia disco vs banco: pastas no Z: fora do banco
#    FASE 5 - Indexacao REAL ponta a ponta em banco TEMPORARIO isolado
#    FASE 6 - Logs do servidor: o que as ultimas reindexes registraram
#    RESUMO - Veredito automatico por hipotese + causa provavel
#
#  Seguranca: FASE 3/4 abrem o banco real em modo read-only (URI mode=ro).
#  FASE 5 redireciona server.database.DB_PATH para arquivo temporario
#  e o apaga ao final. Nada escreve no banco de producao.
# ============================================================

import os
import sys
import sqlite3
import subprocess
import tempfile
import traceback
from pathlib import Path

# ------------------------------------------------------------
#  Setup de console (Windows: cp850/cp1252 quebra com acentos)
# ------------------------------------------------------------
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
except Exception:
    pass

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

RESULTADOS: dict = {}


def secao(titulo: str) -> None:
    print("")
    print("=" * 64)
    print(titulo)
    print("=" * 64)


def item(nome: str, valor: str) -> None:
    print(f"  {nome:<46} {valor}")


def ok(msg: str) -> None:
    print(f"  [OK]   {msg}")


def falha(msg: str) -> None:
    print(f"  [FALHOU] {msg}")


def aviso(msg: str) -> None:
    print(f"  [AVISO] {msg}")


# ============================================================
#  FASE 0 — CONTEXTO DE EXECUCAO
# ============================================================
def fase0_contexto() -> None:
    secao("FASE 0 — CONTEXTO DE EXECUCAO")
    item("Diretorio do script", str(SCRIPT_DIR))
    item("Python", sys.version.split()[0])
    try:
        import ctypes
        elevado = bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        elevado = False
    item("Rodando como administrador", str(elevado))
    RESULTADOS["elevado"] = elevado
    if elevado:
        aviso("Processo ELEVADO. Drives mapeados na sessao normal podem")
        aviso("NAO existir aqui (politica EnableLinkedConnections).")
        aviso("Se voce abre o servidor NAO-elevado, rode este script NAO-elevado.")

    # Mapeamento real do Z: (so Windows)
    try:
        proc = subprocess.run(
            ["net", "use", "Z:"],
            capture_output=True, text=True, timeout=15,
        )
        saida = (proc.stdout + proc.stderr).strip()
        for linha in saida.splitlines():
            print("  net use | " + linha.strip())
        RESULTADOS["net_use_rc"] = proc.returncode
        if proc.returncode == 0:
            ok("Z: esta mapeado neste contexto")
        else:
            falha("Z: NAO esta mapeado neste contexto")
    except Exception as exc:
        falha(f"Nao foi possivel consultar 'net use Z:': {exc}")
        RESULTADOS["net_use_rc"] = -1


# ============================================================
#  FASE 1 — ACESSO: CAMINHO PURO vs PREFIXO \\?\
# ============================================================
def fase1_acesso() -> None:
    from server.indexer import make_extended_path  # CODIGO REAL
    from server.config import YEAR_FOLDERS

    secao("FASE 1 — ACESSO AS PASTAS: puro vs \\\\?\\ (codigo real de producao)")
    RESULTADOS["anos_puro_ok"] = 0
    RESULTADOS["anos_ext_ok"] = 0
    RESULTADOS["pares"] = []

    amostra = YEAR_FOLDERS[:3] + YEAR_FOLDERS[-2:]  # 2019..2021 + 2 ultimos
    for pasta in amostra:
        ext = make_extended_path(pasta)  # exatamente o que o indexer faz
        existe_puro = os.path.exists(pasta)
        try:
            existe_ext = os.path.exists(ext)
        except Exception as exc:
            existe_ext = False
            aviso(f"exists() com prefixo lancou excecao: {exc}")
        n_puro = n_ext = -1
        if existe_puro:
            try:
                n_puro = sum(1 for _ in os.scandir(pasta))
            except Exception as exc:
                aviso(f"scandir puro: {exc}")
        if existe_ext:
            try:
                n_ext = sum(1 for _ in os.scandir(ext))
            except Exception as exc:
                aviso(f"scandir com prefixo: {exc}")
        RESULTADOS["pares"].append((pasta, existe_puro, existe_ext, n_puro, n_ext))
        RESULTADOS["anos_puro_ok"] += 1 if existe_puro else 0
        RESULTADOS["anos_ext_ok"] += 1 if existe_ext else 0
        print("")
        item("Pasta", pasta)
        item("  exists() puro", f"{existe_puro} ({n_puro} entradas)")
        item("  exists() \\\\?\\   ", f"{existe_ext} ({n_ext} entradas)")
        if existe_puro and not existe_ext:
            falha("Prefixo \\\\?\\ BLOQUEIA o acesso (caminho puro funciona)")
        elif existe_puro and existe_ext and n_puro != n_ext:
            falha(f"scandir divergente: puro={n_puro} vs ext={n_ext}")
        elif existe_ext:
            ok("Ambos acessam")
        else:
            falha("Nem puro nem extendido acessa — Z: indisponivel neste contexto")


# ============================================================
#  FASE 2 — PARSER REAL SOBRE PASTAS REAIS
# ============================================================
def fase2_parser() -> None:
    from server.folder_parsers import parse_folder_name  # CODIGO REAL
    from server.config import YEAR_FOLDERS

    secao("FASE 2 — PARSER REAL sobre amostra de pastas do Z:")
    RESULTADOS["pct_fallback"] = None
    for pasta in YEAR_FOLDERS[:3]:
        if not os.path.exists(pasta):
            continue
        total = reconhecidas = 0
        amostra_nomes: list = []
        try:
            with os.scandir(pasta) as it:
                for entry in it:
                    if total >= 300:
                        break
                    if not entry.is_dir():
                        continue
                    total += 1
                    r = parse_folder_name(entry.name)
                    if r.pc_number:
                        reconhecidas += 1
                    elif len(amostra_nomes) < 5:
                        amostra_nomes.append(entry.name)
        except Exception as exc:
            falha(f"scandir {pasta}: {exc}")
            continue
        if total:
            pct = reconhecidas * 100.0 / total
            print("")
            item("Ano (pasta)", pasta)
            item("  Amostra", f"{total} pastas")
            item("  PC reconhecido", f"{reconhecidas} ({pct:.1f}%)")
            item("  Fallback (PC vazio)", f"{total - reconhecidas}")
            if pct < 50:
                falha("Mais da metade cai no fallback (parser NAO reconhece estas pastas)")
            else:
                ok("Parser reconhece a maioria")
            if amostra_nomes:
                for n in amostra_nomes:
                    aviso(f"exemplo nao reconhecido: {n}")
            RESULTADOS["pct_fallback"] = 100.0 - pct


# ============================================================
#  FASE 3 — BANCO REAL (apenas leitura, mode=ro)
# ============================================================
def fase3_banco_real() -> None:
    from server.config import DB_PATH

    secao("FASE 3 — BANCO REAL (somente leitura)")
    RESULTADOS["db_existe"] = os.path.exists(DB_PATH)
    if not RESULTADOS["db_existe"]:
        falha(f"Banco nao existe: {DB_PATH}")
        return
    item("Banco", DB_PATH)
    item("Tamanho (MB)", f"{os.path.getsize(DB_PATH) / (1024 * 1024):.1f}")
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    except Exception as exc:
        falha(f"Nao conseguiu abrir o banco: {exc}")
        return
    try:
        cur = conn.cursor()
        cur.execute("PRAGMA quick_check")
        qc = cur.fetchone()[0]
        item("quick_check", qc)
        RESULTADOS["db_integridade"] = qc
        if qc != "ok":
            falha("quick_check FALHOU — banco com problema fisico/logico")
        cur.execute("PRAGMA journal_mode")
        item("journal_mode", cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM orders")
        total = cur.fetchone()[0]
        item("Total de orders", str(total))
        RESULTADOS["db_total_orders"] = total
        cur.execute(
            "SELECT COALESCE(year,'(vazio)'), COUNT(*) FROM orders "
            "WHERE pc_number = '' OR pc_number IS NULL GROUP BY year ORDER BY year"
        )
        vazios = cur.fetchall()
        if vazios:
            print("")
            falha("Orders com pc_number VAZIO (indice de busca por PC inutil):")
            for ano, qtd in vazios:
                item(f"  ano={ano}", f"{qtd} pastas")
        else:
            ok("Nenhum order com pc_number vazio")
        RESULTADOS["db_pc_vazio"] = sum(q for _, q in vazios)
        # FTS5 funcionando?
        try:
            cur.execute(
                "SELECT COUNT(*) FROM pdf_fts WHERE pdf_fts MATCH 'fornecedor'"
            )
            item("FTS5 MATCH teste", f"{cur.fetchone()[0]} linhas")
            RESULTADOS["fts5_ok"] = True
        except Exception as exc:
            falha(f"FTS5 indisponivel/quebrado: {exc}")
            RESULTADOS["fts5_ok"] = False
    finally:
        conn.close()


# ============================================================
#  FASE 4 — DIVERGENCIA: PASTAS NO DISCO vs BANCO
# ============================================================
def fase4_divergencia() -> None:
    from server.config import YEAR_FOLDERS, DB_PATH

    secao("FASE 4 — PASTAS NO DISCO QUE NAO ESTAO NO BANCO")
    RESULTADOS["fora_do_banco"] = None
    if not os.path.exists(DB_PATH):
        aviso("Sem banco real para comparar. Pulando.")
        return
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    except Exception as exc:
        falha(f"Abrir banco: {exc}")
        return
    try:
        cur = conn.cursor()
        for pasta in YEAR_FOLDERS:
            if not os.path.exists(pasta):
                aviso(f"inacessivel (pulando): {pasta}")
                continue
            total = fora = 0
            exemplos: list = []
            try:
                with os.scandir(pasta) as it:
                    for entry in it:
                        if not entry.is_dir():
                            continue
                        total += 1
                        cur.execute(
                            "SELECT 1 FROM orders WHERE folder_name = ?",
                            (entry.name,),
                        )
                        if cur.fetchone() is None:
                            fora += 1
                            if len(exemplos) < 5:
                                exemplos.append(entry.name)
            except Exception as exc:
                falha(f"scandir {pasta}: {exc}")
                continue
            status = f"{fora} de {total} FORA do banco"
            if fora:
                falha(f"{pasta} -> {status}")
                for e in exemplos:
                    aviso(f"  exemplo ausente: {e}")
            else:
                ok(f"{pasta} -> todas no banco ({total})")
            RESULTADOS["fora_do_banco"] = fora
    finally:
        conn.close()


# ============================================================
#  FASE 5 — INDEXACAO REAL EM BANCO TEMPORARIO
# ============================================================
def fase5_indexacao_isolada() -> None:
    import server.database as dbmod  # CODIGO REAL

    secao("FASE 5 — INDEXACAO REAL ponta a ponta em banco TEMPORARIO")
    tmp = os.path.join(tempfile.gettempdir(), "sdc_diag_index.db")
    for sufixo in ("", "-wal", "-shm"):
        try:
            os.remove(tmp + sufixo)
        except OSError:
            pass
    RESULTADOS["indexacao_isolada"] = None
    try:
        dbmod.DB_PATH = tmp  # redireciona ANTES de qualquer get_db()
        if hasattr(dbmod.db._local, "conn"):
            dbmod.db._local.conn = None
        from server.indexer import OrderIndexer
        from server.database import search_orders_fts, get_order_count

        idx = OrderIndexer()
        alvo = None
        from server.config import YEAR_FOLDERS
        for pasta in YEAR_FOLDERS:
            if os.path.exists(pasta):
                alvo = pasta
                break
        if alvo is None:
            falha("Nenhuma pasta de ano acessivel para indexar de teste")
            return
        item("Indexando (teste)", alvo)
        count = idx.index_directory(alvo)
        item("Pastas indexadas", str(count))
        item("Total no banco temporario", str(get_order_count()))
        if count > 0:
            res = search_orders_fts("SNF", "supplier", limit=5)
            item("Busca FTS/LIKE 'SNF'", f"{len(res)} resultados")
            ok("Pipeline completo: disco -> parser -> PDF -> SQLite+FTS5 -> busca")
            RESULTADOS["indexacao_isolada"] = count
        else:
            falha("index_directory retornou 0 em banco limpo — replicou o problema")
            RESULTADOS["indexacao_isolada"] = 0
    except Exception as exc:
        falha(f"Excecao na indexacao isolada: {exc}")
        traceback.print_exc()
        RESULTADOS["indexacao_isolada"] = -1
    finally:
        dbmod.db.close()
        for sufixo in ("", "-wal", "-shm"):
            try:
                os.remove(tmp + sufixo)
            except OSError:
                pass


# ============================================================
#  FASE 6 — LOGS DO SERVIDOR
# ============================================================
def fase6_logs() -> None:
    secao("FASE 6 — ULTIMOS REGISTROS DE INDEXACAO NOS LOGS")
    RESULTADOS["log_reindex"] = []
    padroes = ("[REINDEX]", "[INDEX]", "Diretorio nao encontrado",
               "Diretório não encontrado", "Erro indexar", "Watchdog")
    for pasta_logs in (SCRIPT_DIR / "logs", SCRIPT_DIR / "data" / "logs"):
        if not pasta_logs.exists():
            continue
        logs = sorted(pasta_logs.glob("*.log"), key=os.path.getmtime)
        for log in logs[-2:]:
            item("Log", log.name)
            try:
                linhas = log.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception as exc:
                aviso(f"ler log: {exc}")
                continue
            achados = [l for l in linhas if any(p in l for p in padroes)]
            for l in achados[-15:]:
                print("    | " + l[-110:])
            RESULTADOS["log_reindex"].extend(achados[-15:])
    if not RESULTADOS["log_reindex"]:
        aviso("Nenhum registro de indexacao encontrado nos logs.")


# ============================================================
#  RESUMO — VEREDITO
# ============================================================
def resumo() -> None:
    secao("RESUMO — VEREDITO")
    r = RESULTADOS

    print("  Hipoteses:")
    ext_quebra = any(p and not e for _, p, e, _, _ in r.get("pares", []))
    z_ok = r.get("anos_puro_ok", 0) > 0
    item("  H-(\\\\?\\ quebra o acesso)", "CONFIRMADA" if ext_quebra else "descartada")
    item("  H-(Z: fora deste contexto)", "descartada" if z_ok else "CONFIRMADA")
    item("  H-(parser nao reconhece)", "CONFIRMADA"
        if (r.get("pct_fallback") or 0) > 50 else "descartada/ok")
    item("  H-(banco corrompido)", "CONFIRMADA"
        if r.get("db_integridade", "ok") != "ok" else "descartada")
    item("  H-(pipeline indexacao)", "QUEBRADO (replicou em banco limpo)"
        if r.get("indexacao_isolada") == 0 else "funciona em banco limpo")
    print("")
    print("  Dados-chave:")
    item("  anos acessiveis (caminho puro)", f"{r.get('anos_puro_ok', 0)} de {len(r.get('pares', []))}")
    item("  anos acessiveis (com \\\\?\\)", f"{r.get('anos_ext_ok', 0)}")
    item("  orders no banco real", str(r.get("db_total_orders", "?")))
    item("  orders com PC vazio", str(r.get("db_pc_vazio", "?")))
    item("  pastas fora do banco (ultimo ano analisado)", str(r.get("fora_do_banco", "?")))

    print("")
    print("  CAUSA PROVAVEL:")
    if ext_quebra and z_ok:
        print("    >> O prefixo \\\\?\\ (make_extended_path) BLOQUEIA o acesso ao Z:")
        print("    >> em DFS mapeado. O caminho puro funciona; o extendido nao.")
        print("    >> Correcao: nao aplicar \\\\?\\ no gate de entrada da indexacao")
        print("    >> (manter \\\\?\\ apenas em full_path/copia, onde >260 chars).")
    elif not z_ok:
        print("    >> Z: INACESSIVEL neste contexto de execucao.")
        if r.get("elevado"):
            print("    >> Processo elevado: drives de rede da sessao nao-elevada")
            print("    >> nao existem aqui. Abra o servidor sem elevacao OU")
            print("    >> habilite EnableLinkedConnections OU use UNC nos YEAR_FOLDERS.")
        else:
            print("    >> Mapeamento Z: ausente/nao-persistente para este usuario.")
            print("    >> Correcao: apontar YEAR_FOLDERS para o UNC do DFS:")
            print("    >> \\\\BRCA-DC2.FLOPAMDOBRASIL\\DFS_FLOPAMDOBRASIL\\PURCHASES\\...")
    elif r.get("pct_fallback") and r["pct_fallback"] > 50:
        print("    >> Parser NAO reconhece o formato atual das pastas.")
        print("    >> Correcao: revisar server/folder_parsers.py com exemplos reais.")
    elif r.get("fora_do_banco") and r["fora_do_banco"] > 0 and r.get("indexacao_isolada", 0) > 0:
        print("    >> O pipeline funciona; as pastas ausentes sao retido de")
        print("    >> reindexes antigos falhando. Rode a reindexacao apos a")
        print("    >> correcao acima e valide FASE 4 zerando as divergencias.")
    else:
        print("    >> Nenhuma causa isolada automaticamente. Envie a saida")
        print("    >> completa deste script para analise.")


def main() -> int:
    print("=" * 64)
    print("DIAGNOSTICO DEFINITIVO — INDEXACAO SDC")
    print("Importante: rode do MESMO jeito que abre o servidor.")
    print("=" * 64)
    try:
        fase0_contexto()
        fase1_acesso()
        fase2_parser()
        fase3_banco_real()
        fase4_divergencia()
        fase5_indexacao_isolada()
        fase6_logs()
        resumo()
    except Exception:
        print("")
        falha("Excecao inesperada no diagnostico:")
        traceback.print_exc()
    print("")
    input("Pressione Enter para sair...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
