# ============================================================
#  tests/test_portal.py — Portal de Tratativas (Etapas 1 e 2)
#  Isolamento por NOME DO SETOR (coluna C da planilha); 'compras'
#  enxerga todos os pedidos (regra de negocio).
# ============================================================
import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import database, portal_auth
from server.database import (
    delete_portal_access,
    get_pedidos_by_sectors,
    get_portal_access,
    list_portal_access,
    normalizar_setor,
    upsert_portal_access,
)
from server.followup_sync import _parse_raw_row
from server.portal import router as portal_router


@pytest.fixture()
def db_tmp(tmp_path, monkeypatch):
    """Banco temporario isolado por teste (schema completo + migracoes)."""
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "t.db"))
    if hasattr(database.db, "_local"):
        database.db._local.conn = None
    database.get_db()
    return str(tmp_path / "t.db")


# ------------------------------------------------------------
#  Parsers: SC (coluna B) e centro de custo (coluna F)
# ------------------------------------------------------------

class TestParserSCCC:
    def _linha(self) -> list:
        row = [""] * 47
        row[1] = "SC 2026-0123"          # B = SC
        row[2] = "Laboratorio"           # C = setor
        row[5] = "1234 - LAB"            # F = centro de custo
        row[17] = "0001-2026"            # R = PC
        return row

    def test_parse_extrai_sc_e_cc(self):
        r = _parse_raw_row(self._linha())
        assert r is not None
        assert r.sc_number == "SC 2026-0123"
        assert r.cost_center == "1234 - LAB"
        assert r.requested_sector == "Laboratorio"


# ------------------------------------------------------------
#  Banco: portal_access + isolamento por SETOR + migracoes
# ------------------------------------------------------------

class TestPortalAccess:
    def test_crud(self, db_tmp):
        assert get_portal_access("jsouza") is None
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        a = get_portal_access("JSOUZA")  # case-insensitive
        assert a["role"] == "setor"
        assert a["sectors"] == ["laboratorio"]
        upsert_portal_access("jsouza", "almoxarifado", "laboratorio,manutencao")
        assert get_portal_access("jsouza")["role"] == "almoxarifado"
        assert get_portal_access("jsouza")["sectors"] == [
            "laboratorio", "manutencao"]
        assert len(list_portal_access()) == 1
        assert delete_portal_access("jsouza") is True
        assert get_portal_access("jsouza") is None

    def test_normalizar_setor(self):
        assert normalizar_setor("Laboratório") == "laboratorio"
        assert normalizar_setor("  LAB  ") == "lab"
        assert normalizar_setor("Compras") == "compras"


class TestIsolamentoPorSetor:
    def _seed(self, db_tmp):
        conn = database.get_db()
        for pc, setor, cc, sc in [
            ("0001-2026", "Laboratorio", "1234 - LAB", "SC-1"),
            ("0002-2026", "Manutencao", "9999 - MANUT", "SC-2"),
        ]:
            conn.execute(
                "INSERT INTO followup_records (pc_number, supplier, "
                "item_description, requested_sector, pc_date, "
                "excel_status, cost_center, sc_number) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (pc, "Forn", "Item", setor, "2026-09-01", "aberto", cc, sc),
            )
        conn.commit()

    def test_setor_soh_ve_seus_pedidos(self, db_tmp):
        self._seed(db_tmp)
        pedidos = get_pedidos_by_sectors(["laboratorio"])
        assert len(pedidos) == 1
        assert pedidos[0]["pc_number"] == "0001-2026"

    def test_compras_enxerga_tudo(self, db_tmp):
        self._seed(db_tmp)
        pedidos = get_pedidos_by_sectors(["compras"])
        assert len(pedidos) == 2

    def test_sem_setor_retorna_vazio(self, db_tmp):
        self._seed(db_tmp)
        assert get_pedidos_by_sectors([]) == []


class TestMigracaoV5V6:
    def test_banco_antigo_ganha_sc_cc_e_setores(self, tmp_path, monkeypatch):
        """Banco com schema antigo migra sozinho (followup_records e
        portal_access com a coluna antiga 'ccs')."""
        caminho = str(tmp_path / "antigo.db")
        conn = sqlite3.connect(caminho)
        conn.execute(
            "CREATE TABLE followup_records (pc_number TEXT PRIMARY KEY, "
            "supplier TEXT, fu_status TEXT DEFAULT 'Pendente')"
        )
        conn.execute(
            "CREATE TABLE portal_access (username TEXT PRIMARY KEY, "
            "role TEXT NOT NULL DEFAULT 'setor', "
            "ccs TEXT NOT NULL DEFAULT '', created_at DATETIME)"
        )
        conn.commit()
        conn.close()
        monkeypatch.setattr(database, "DB_PATH", caminho)
        if hasattr(database.db, "_local"):
            database.db._local.conn = None
        database.get_db()
        conn = sqlite3.connect(caminho)
        fu = {r[1] for r in conn.execute("PRAGMA table_info(followup_records)")}
        pa = {r[1] for r in conn.execute("PRAGMA table_info(portal_access)")}
        conn.close()
        assert "sc_number" in fu
        assert "cost_center" in fu
        assert "last_fu" in fu
        assert "sectors" in pa
        assert "ccs" not in pa


# ------------------------------------------------------------
#  portal_auth: sessao HMAC + bind AD (ldap3 mockado)
# ------------------------------------------------------------

@pytest.fixture()
def secret_fixo(monkeypatch):
    monkeypatch.setattr(portal_auth, "_secret_cache", b"1" * 32)


class TestSessao:
    def test_criar_e_verificar(self, secret_fixo):
        c = portal_auth.create_session("jsouza")
        assert portal_auth.verify_session(c) == "jsouza"

    def test_cookie_corrompido_rejeitado(self, secret_fixo):
        c = portal_auth.create_session("jsouza")
        assert portal_auth.verify_session(c[:-2] + "xx") is None

    def test_cookie_expirado_rejeitado(self, secret_fixo):
        c = portal_auth.create_session("jsouza")
        payload = c.split(".")[0]
        import base64
        import json
        dados = json.loads(base64.urlsafe_b64decode(
            payload + "=" * (-len(payload) % 4)))
        dados["exp"] = int((datetime.now() - timedelta(days=1)).timestamp())
        novo = base64.urlsafe_b64encode(
            json.dumps(dados).encode()).decode().rstrip("=")
        assinado = novo + "." + portal_auth._sign(novo)
        assert portal_auth.verify_session(assinado) is None

    def test_vazio_rejeitado(self, secret_fixo):
        assert portal_auth.verify_session("") is None


class TestBindAD:
    def _fake_conn(self, ok: bool, monkeypatch):
        from ldap3.core.exceptions import LDAPInvalidCredentialsResult
        from ldap3.core.exceptions import LDAPException

        class FakeConnection:
            def __init__(self, server, user, password, auto_bind,
                         receive_timeout):
                if not ok:
                    raise LDAPInvalidCredentialsResult("no")

            def unbind(self):
                return None

        monkeypatch.setattr(portal_auth, "Server", lambda *a, **k: object())
        monkeypatch.setattr(portal_auth, "Connection", FakeConnection)

    def test_credenciais_ok(self, monkeypatch):
        self._fake_conn(True, monkeypatch)
        assert portal_auth.validate_ad_credentials("jsouza", "senha") is True

    def test_credenciais_falham(self, monkeypatch):
        self._fake_conn(False, monkeypatch)
        assert portal_auth.validate_ad_credentials("jsouza", "errada") is False

    def test_usuario_vazio_falha_sem_bind(self, monkeypatch):
        assert portal_auth.validate_ad_credentials("", "x") is False

    def test_caracteres_perigosos_falham_sem_bind(self, monkeypatch):
        assert portal_auth.validate_ad_credentials("js)ouza", "x") is False

    def test_tenta_proximo_servidor_quando_socket_falha(self, monkeypatch):
        from ldap3.core.exceptions import LDAPSocketOpenError
        tentados = []

        class FakeConn:
            def __init__(self, server, **kw):
                tentados.append(server.host)
                if len(tentados) == 1:
                    raise LDAPSocketOpenError("invalid server address")

            def unbind(self):
                return None

        monkeypatch.setattr(
            portal_auth, "_candidate_servers",
            lambda: ["ldap://dc1", "ldap://dc2"],
        )
        monkeypatch.setattr(
            portal_auth, "Server",
            lambda addr, **k: SimpleNamespace(host=addr),
        )
        monkeypatch.setattr(portal_auth, "Connection", FakeConn)
        assert portal_auth.validate_ad_credentials("jsouza", "x") is True
        assert tentados == ["ldap://dc1", "ldap://dc2"]

    def test_credencial_invalida_nao_tenta_outros(self, monkeypatch):
        from ldap3.core.exceptions import LDAPInvalidCredentialsResult
        tentados = []

        class FakeConn:
            def __init__(self, server, **kw):
                tentados.append(server.host)
                raise LDAPInvalidCredentialsResult("no")

            def unbind(self):
                return None

        monkeypatch.setattr(
            portal_auth, "_candidate_servers",
            lambda: ["ldap://dc1", "ldap://dc2"],
        )
        monkeypatch.setattr(
            portal_auth, "Server",
            lambda addr, **k: SimpleNamespace(host=addr),
        )
        monkeypatch.setattr(portal_auth, "Connection", FakeConn)
        assert portal_auth.validate_ad_credentials("jsouza", "errada") is False
        assert tentados == ["ldap://dc1"]


# ------------------------------------------------------------
#  Ajuda: abas de e-mail + redirects do caminho antigo
# ------------------------------------------------------------

class TestAjudaFeedback:
    def test_feedback_ok(self, client_portal, monkeypatch):
        import server.portal as portal_mod
        from server.mailer import MailerError
        enviados = []

        def fake_send(cat, msg, allow_contact, windows_user):
            enviados.append((cat, msg, allow_contact, windows_user))

        monkeypatch.setattr(portal_mod, "send_feedback", fake_send)
        r = client_portal.post(
            "/SDCTratativas/ajuda/feedback",
            data={"categoria": "sugestao", "mensagem": "Seria bom filtrar",
                  "nome": "Maria", "allow_contact": "1"})
        assert r.status_code == 200
        assert enviados == [("sugestao", "Seria bom filtrar", True, "Maria")]

    def test_feedback_mailer_indisponivel_502(self, client_portal,
                                              monkeypatch):
        import server.portal as portal_mod
        from server.mailer import MailerError

        def falha(cat, msg, allow_contact, windows_user):
            raise MailerError("Outlook indisponivel")

        monkeypatch.setattr(portal_mod, "send_feedback", falha)
        r = client_portal.post(
            "/SDCTratativas/ajuda/feedback",
            data={"categoria": "suporte", "mensagem": "ajuda",
                  "nome": "", "allow_contact": ""})
        assert r.status_code == 502

    def test_feedback_invalido_400(self, client_portal, monkeypatch):
        import server.portal as portal_mod

        def invalido(cat, msg, allow_contact, windows_user):
            raise ValueError("Categoria invalida")

        monkeypatch.setattr(portal_mod, "send_feedback", invalido)
        r = client_portal.post(
            "/SDCTratativas/ajuda/feedback",
            data={"categoria": "x", "mensagem": "m",
                  "nome": "", "allow_contact": ""})
        assert r.status_code == 400

    def test_redirects_caminho_antigo(self, client_portal):
        for antigo, novo in [("/portal", "/SDCTratativas/home"),
                             ("/portal/login", "/SDCTratativas/login"),
                             ("/portal/home", "/SDCTratativas/home"),
                             ("/portal/ajuda", "/SDCTratativas/ajuda"),
                             ("/login", "/SDCTratativas/login"),
                             ("/SDCtratativas/ajuda", "/SDCTratativas/ajuda"),
                             ("/sdctratativas/", "/SDCTratativas/")]:
            r = client_portal.get(antigo, follow_redirects=False)
            assert r.status_code == 301, antigo
            assert r.headers["location"] == novo, antigo

    def test_post_login_no_caminho_antigo(self, client_portal, db_tmp):
        """Pagina de login antiga (aberta antes da atualizacao) ainda
        consegue autenticar ao submeter no caminho antigo."""
        upsert_portal_access("jsouza", "usuario", ["compras"])
        r = client_portal.post(
            "/portal/login",
            data={"username": "jsouza", "password": "ok"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        assert r.cookies.get(portal_auth.SESSION_COOKIE)


# ------------------------------------------------------------
#  Rotas do portal (app minimo — sem watchdog/scheduler)
# ------------------------------------------------------------

@pytest.fixture()
def client_portal(db_tmp, secret_fixo, monkeypatch):
    # portal.py importa o nome por valor — patch no portal, nao no portal_auth
    import server.portal as portal_mod
    monkeypatch.setattr(
        portal_mod, "validate_ad_credentials",
        lambda u, p: u == "jsouza" and p == "ok",
    )
    app = FastAPI()
    app.include_router(portal_router)
    return TestClient(app)


class TestRotasPortal:
    def _login(self, client_portal) -> str:
        r = client_portal.post(
            "/SDCTratativas/login",
            data={"username": "jsouza", "password": "ok"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        return r.cookies.get(portal_auth.SESSION_COOKIE)

    def _seed_pedido(self, db_tmp, pc="0001-2026", setor="Laboratorio"):
        conn = database.get_db()
        conn.execute(
            "INSERT INTO followup_records (pc_number, supplier, "
            "item_description, requested_sector, pc_date, excel_status, "
            "cost_center, sc_number, fu_status) VALUES (?,?,?,?,?,?,?,?,?)",
            (pc, "Forn", "Item A", setor, "2026-09-01", "aberto",
             "1234 - LAB", "SC-1", "Pendente"),
        )
        conn.execute(
            "INSERT INTO followup_items (pc_number, item_description) "
            "VALUES (?, ?)", (pc, "Item A"),
        )
        conn.commit()

    def test_sem_cookie_mostra_login(self, client_portal):
        r = client_portal.get("/SDCTratativas/home")
        assert r.status_code == 200
        assert "Portal de Tratativas" in r.text

    def test_api_sem_cookie_401(self, client_portal):
        r = client_portal.get("/SDCTratativas/api/pedidos")
        assert r.status_code == 401

    def test_login_sem_acesso_cadastrado(self, client_portal):
        r = client_portal.post(
            "/SDCTratativas/login",
            data={"username": "jsouza", "password": "ok"},
            follow_redirects=False,
        )
        assert r.status_code == 303
        assert "sem_acesso" in r.headers["location"]

    def test_fluxo_completo(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        self._seed_pedido(db_tmp)
        cookie = self._login(client_portal)

        r2 = client_portal.get(
            "/SDCTratativas/api/pedidos",
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r2.status_code == 200
        dados = r2.json()
        assert dados["total"] == 1
        assert dados["pedidos"][0]["sc_number"] == "SC-1"

        r3 = client_portal.get(
            "/SDCTratativas/home",
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r3.status_code == 200
        assert "jsouza" in r3.text
        assert "Tratativas" in r3.text

    def test_compras_ve_todos_na_api(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["compras"])
        self._seed_pedido(db_tmp, pc="0001-2026", setor="Laboratorio")
        self._seed_pedido(db_tmp, pc="0002-2026", setor="Manutencao")
        cookie = self._login(client_portal)
        r = client_portal.get(
            "/SDCTratativas/api/pedidos",
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r.json()["total"] == 2

    def test_detalhe_fora_do_setor_404(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        self._seed_pedido(db_tmp, pc="9999-2026", setor="Manutencao")
        cookie = self._login(client_portal)
        r = client_portal.get(
            "/SDCTratativas/api/pedido/9999-2026",
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r.status_code == 404

    def test_detalhe_dentro_do_setor(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        self._seed_pedido(db_tmp)
        cookie = self._login(client_portal)
        r = client_portal.get(
            "/SDCTratativas/api/pedido/0001-2026",
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r.status_code == 200
        dados = r.json()
        assert dados["registro"]["sc_number"] == "SC-1"
        assert dados["itens"][0]["item"] == "Item A"
        assert dados["itens"][0]["received"] is False

    def test_comentario_grava_no_historico(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        self._seed_pedido(db_tmp)
        cookie = self._login(client_portal)
        r = client_portal.post(
            "/SDCTratativas/api/pedido/0001-2026/comentario",
            data={"texto": "Chegou parcialmente, falta item B"},
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r.status_code == 200
        historico = database.get_followup_history("0001-2026")
        comentarios = [h for h in historico
                       if h.get("entry_type") == "comentario"]
        assert any("falta item B" in (h.get("observation") or "")
                   for h in comentarios)
        assert comentarios[0]["user_windows"] == "jsouza"

    def test_comentario_vazio_400(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        self._seed_pedido(db_tmp)
        cookie = self._login(client_portal)
        r = client_portal.post(
            "/SDCTratativas/api/pedido/0001-2026/comentario",
            data={"texto": "   "},
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r.status_code == 400

    def test_comentario_fora_do_setor_404(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        self._seed_pedido(db_tmp, pc="9999-2026", setor="Manutencao")
        cookie = self._login(client_portal)
        r = client_portal.post(
            "/SDCTratativas/api/pedido/9999-2026/comentario",
            data={"texto": "tentativa"},
            cookies={portal_auth.SESSION_COOKIE: cookie},
        )
        assert r.status_code == 404


# ------------------------------------------------------------
#  Etapa 3 — Almoxarifado: recebimento por item + encerramento
# ------------------------------------------------------------

class TestEtapa3Almoxarifado:
    def _setup(self, client_portal, db_tmp, papel="almoxarifado",
               setor="Laboratorio"):
        upsert_portal_access("jsouza", papel, [setor.lower()])
        conn = database.get_db()
        conn.execute(
            "INSERT INTO followup_records (pc_number, supplier, "
            "item_description, requested_sector, pc_date, excel_status, "
            "cost_center, sc_number, fu_status) VALUES (?,?,?,?,?,?,?,?,?)",
            ("0001-2026", "Forn", "Itens", setor, "2026-09-01", "aberto",
             "1234 - LAB", "SC-1", "Pendente"),
        )
        conn.execute(
            "INSERT INTO followup_items (pc_number, item_description) "
            "VALUES ('0001-2026', 'Item A'), ('0001-2026', 'Item B')")
        conn.commit()
        r = client_portal.post(
            "/SDCTratativas/login",
            data={"username": "jsouza", "password": "ok"},
            follow_redirects=False,
        )
        return r.cookies.get(portal_auth.SESSION_COOKIE)

    def test_recebe_itens_e_encerra_pedido(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        itens = database.get_followup_items_full("0001-2026")
        assert len(itens) == 2

        r1 = client_portal.post(
            f"/SDCTratativas/api/item/{itens[0]['id']}/receber",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r1.status_code == 200
        assert r1.json()["pedido_encerrado"] is False

        r2 = client_portal.post(
            f"/SDCTratativas/api/item/{itens[1]['id']}/receber",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r2.status_code == 200
        assert r2.json()["pedido_encerrado"] is True

        reg = database.get_followup_record("0001-2026")
        assert reg["fu_status"] == "Encerramento"
        hist = database.get_followup_history("0001-2026")
        assert any(h["fu_status"] == "Encerramento" for h in hist)

    def test_papel_setor_nao_recebe(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp, papel="setor")
        itens = database.get_followup_items_full("0001-2026")
        r = client_portal.post(
            f"/SDCTratativas/api/item/{itens[0]['id']}/receber",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 403

    def test_recebimento_fora_do_escopo_404(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        conn = database.get_db()
        conn.execute(
            "INSERT INTO followup_records (pc_number, supplier, "
            "item_description, requested_sector, pc_date, excel_status) "
            "VALUES ('9999-2026','F','I','Manutencao','2026-09-01','aberto')")
        conn.execute(
            "INSERT INTO followup_items (pc_number, item_description) "
            "VALUES ('9999-2026', 'Item X')")
        conn.commit()
        item_fora = database.get_followup_items_full("9999-2026")[0]
        r = client_portal.post(
            f"/SDCTratativas/api/item/{item_fora['id']}/receber",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 404


# ------------------------------------------------------------
#  Etapa 4 — Acompanhar pedido (watch)
# ------------------------------------------------------------

class TestSectorsEndpoint:
    def test_setores_distintos(self, db_tmp):
        conn = database.get_db()
        for pc, setor in [("0001-2026", "Laboratorio"),
                          ("0002-2026", "laboratorio"),
                          ("0003-2026", "Manutencao")]:
            conn.execute(
                "INSERT INTO followup_records (pc_number, supplier, "
                "requested_sector) VALUES (?, 'F', ?)", (pc, setor))
        conn.execute(
            "INSERT INTO followup_records (pc_number, supplier, "
            "requested_sector) VALUES ('0004-2026', 'F', '   ')")
        conn.commit()
        setores = database.list_sectors()
        # grafias que diferem so por caixa unificam em um unico grupo;
        # COMPRAS e garantida em primeiro (opcao de acesso total)
        assert len(setores) == 3
        assert {s.casefold() for s in setores} == {
            "laboratorio", "manutencao", "compras"}
        assert setores[0].casefold() == "compras"

    def test_compras_sempre_presente_mesmo_vazio(self, db_tmp):
        assert database.list_sectors() == ["COMPRAS"]


class TestApagarHistorico:
    def _setup(self, client_portal, db_tmp, papel="usuario"):
        upsert_portal_access("jsouza", papel, ["compras"])
        conn = database.get_db()
        conn.execute(
            "INSERT INTO followup_records (pc_number, supplier, "
            "requested_sector) VALUES ('0001-2026','F','Compras')")
        conn.execute(
            "INSERT INTO followup_history (pc_number, user_windows, "
            "fu_status, observation, entry_type, created_at) "
            "VALUES ('0001-2026','maria','Pendente','tratativa x',"
            "'tratativa','2026-09-18T09:00:00')")
        conn.execute(
            "INSERT INTO followup_history (pc_number, user_windows, "
            "fu_status, observation, entry_type, created_at) "
            "VALUES ('0001-2026','jsouza','Pendente','meu comentario',"
            "'comentario','2026-09-18T09:01:00')")
        conn.commit()
        r = client_portal.post(
            "/SDCTratativas/login",
            data={"username": "jsouza", "password": "ok"},
            follow_redirects=False)
        return r.cookies.get(portal_auth.SESSION_COOKIE)

    def test_usuario_apaga_proprio_comentario(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        comentario = [h for h in database.get_followup_history("0001-2026")
                      if h["entry_type"] == "comentario"][0]
        r = client_portal.delete(
            f"/SDCTratativas/api/historico/{comentario['id']}",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 200
        assert all(h["id"] != comentario["id"]
                   for h in database.get_followup_history("0001-2026"))

    def test_usuario_nao_apaga_tratativa(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        trat = [h for h in database.get_followup_history("0001-2026")
                if h["entry_type"] == "tratativa"][0]
        r = client_portal.delete(
            f"/SDCTratativas/api/historico/{trat['id']}",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 403

    def test_usuario_nao_apaga_comentario_alheio(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        conn = database.get_db()
        conn.execute(
            "INSERT INTO followup_history (pc_number, user_windows, "
            "fu_status, observation, entry_type, created_at) VALUES "
            "('0001-2026','carlos','Pendente','comentario alheio',"
            "'comentario','2026-09-18T09:02:00')")
        conn.commit()
        alheio = [h for h in database.get_followup_history("0001-2026")
                  if h["user_windows"] == "carlos"][0]
        r = client_portal.delete(
            f"/SDCTratativas/api/historico/{alheio['id']}",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 403

    def test_admin_apaga_qualquer_entrada(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp, papel="admin")
        trat = [h for h in database.get_followup_history("0001-2026")
                if h["entry_type"] == "tratativa"][0]
        r = client_portal.delete(
            f"/SDCTratativas/api/historico/{trat['id']}",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 200
        assert all(h["id"] != trat["id"]
                   for h in database.get_followup_history("0001-2026"))

    def test_sem_login_401(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "usuario", ["compras"])
        r = client_portal.delete("/SDCTratativas/api/historico/1")
        assert r.status_code == 401

    def test_admin_do_sistema_apaga_sem_ser_admin_do_portal(
            self, client_portal, db_tmp):
        """Papel 'usuario' no portal, mas admin do SISTEMA — deve
        poder apagar qualquer entrada (elevacao automatica)."""
        cookie = self._setup(client_portal, db_tmp, papel="usuario")
        conn = database.get_db()
        conn.execute(
            "INSERT INTO users_permissions (windows_user, role) "
            "VALUES ('jsouza', 'admin')")
        conn.commit()
        trat = [h for h in database.get_followup_history("0001-2026")
                if h["entry_type"] == "tratativa"][0]
        r = client_portal.delete(
            f"/SDCTratativas/api/historico/{trat['id']}",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 200


class TestEtapa4Watch:
    def _setup(self, client_portal, db_tmp):
        upsert_portal_access("jsouza", "setor", ["laboratorio"])
        conn = database.get_db()
        conn.execute(
            "INSERT INTO followup_records (pc_number, supplier, "
            "item_description, requested_sector, pc_date, excel_status) "
            "VALUES ('0001-2026','F','I','Laboratorio','2026-09-01','aberto')")
        conn.commit()
        r = client_portal.post(
            "/SDCTratativas/login",
            data={"username": "jsouza", "password": "ok"},
            follow_redirects=False,
        )
        return r.cookies.get(portal_auth.SESSION_COOKIE)

    def test_acompanhar_desacompanhar(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        r = client_portal.post(
            "/SDCTratativas/api/pedido/0001-2026/acompanhar",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 200
        assert database.listar_acompanhados("jsouza") == ["0001-2026"]

        r2 = client_portal.get(
            "/SDCTratativas/api/pedidos",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert "0001-2026" in r2.json()["acompanhados"]

        r3 = client_portal.post(
            "/SDCTratativas/api/pedido/0001-2026/desacompanhar",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r3.status_code == 200
        assert database.listar_acompanhados("jsouza") == []

    def test_acompanhar_fora_do_escopo_404(self, client_portal, db_tmp):
        cookie = self._setup(client_portal, db_tmp)
        r = client_portal.post(
            "/SDCTratativas/api/pedido/9999-2026/acompanhar",
            cookies={portal_auth.SESSION_COOKIE: cookie})
        assert r.status_code == 404
