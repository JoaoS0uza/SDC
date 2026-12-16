# ============================================================
#  server/portal.py
#  Portal de tratativas por setor — Etapa 1 (base).
#
#  Paginas servidas pelo proprio FastAPI (Jinja2). O ISOLAMENTO
#  por setor acontece SEMPRE no servidor: /portal/api/pedidos so
#  retorna o que get_pedidos_by_ccs filtrar — nenhum dado de outro
#  setor chega ao navegador.
#
#  Decisao: HTTP na intranet (sem TLS) — debito consciente
#  registrado no design; o cookie e HttpOnly+SameSite, mas a senha
#  viaja em claro na rede neste modo.
# ============================================================
import logging
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Request, Response, Form
from fastapi.responses import (
    FileResponse, HTMLResponse, JSONResponse, RedirectResponse,
)
from fastapi.templating import Jinja2Templates

from . import database
from .mailer import send_feedback, MailerError
from .portal_auth import (
    SESSION_COOKIE,
    SESSION_DAYS,
    create_session,
    validate_ad_credentials,
    verify_session,
)

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(
    directory=str(Path(__file__).parent / "templates")
)

# Mesma paleta de cores da aba Tratativas do app.
# Paleta IDÊNTICA à do app (STATUS_COLORS em client/ui_followup.py) —
# mesmas chaves e mesmas cores, para fu_status e excel_status ficarem
# iguais aos do app lado a lado. Se o app mudar, copiar de lá.
STATUS_COLORS = {
    "EM ATRASO": "#DC3545",
    "EM ANDAMENTO": "#FFC107",
    "ENTREGA PARCIAL": "#17A2B8",
    "Pendente": "#6C757D",
    "Concluido": "#28A745",
    "Aguardando Fornecedor": "#FD7E14",
    "Cancelado": "#6F42C1",
    "Aguardando nota fiscal": "#0D6EFD",
    "Atualização de prazo": "#FFC107",
    "Antecipação de entrega": "#20C997",
    "Escalonamento": "#DC3545",
    "Encerramento": "#28A745",
    "E-mail Enviado": "#6F42C1",
    "Serviço": "#20C997",
    "Comentário": "#0D6EFD",
}


def _portal_user(request: Request) -> Optional[dict]:
    """Usuario do portal a partir do cookie (sessao + acesso cadastrado).

    Admin do SISTEMA (users_permissions) e elevado a admin do portal
    automaticamente.
    """
    username = verify_session(request.cookies.get(SESSION_COOKIE, ""))
    if username is None:
        return None
    access = database.get_portal_access(username)
    if access is not None and database.is_system_admin(username):
        access["role"] = "admin"
    return access


def _render(name: str, **ctx) -> HTMLResponse:
    """Renderiza template Jinja2 direto — imune às mudanças de assinatura
    do TemplateResponse entre versões do starlette (a antiga
    (name, context) e a nova (request, name, context) divergem).

    Com anti-cache: o navegador nunca serve o HTML/JS inline velho —
    sempre revalida com o servidor (o JS do portal mora no HTML).
    """
    html = templates.get_template(name).render(**ctx)
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@router.get("/SDCTratativas/home", response_class=HTMLResponse)
async def portal_home(request: Request):
    access = _portal_user(request)
    if access is None:
        return _render(
            "portal_login.html",
            erro=request.query_params.get("erro", ""),
        )
    return _render(
        "portal_home.html",
        usuario=access["username"],
        papel=access["role"],
        css_status=STATUS_COLORS,
        setores_display=", ".join(access["sectors"]),
    )


@router.post("/portal/login")
@router.post("/SDCTratativas/login")
async def portal_login(
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
):
    user = (username or "").strip()
    if not validate_ad_credentials(user, password or ""):
        return RedirectResponse("/SDCTratativas?erro=credenciais", status_code=303)
    access = database.get_portal_access(user)
    if access is None:
        logger.info(f"[PORTAL] '{user}' autenticou no AD mas sem acesso cadastrado")
        return RedirectResponse("/SDCTratativas?erro=sem_acesso", status_code=303)
    resp = RedirectResponse("/SDCTratativas", status_code=303)
    resp.set_cookie(
        SESSION_COOKIE,
        create_session(access["username"]),
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@router.get("/SDCTratativas/api/pedidos")
async def portal_pedidos(request: Request):
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    pedidos = database.get_pedidos_by_sectors(access["sectors"])
    return {
        "pedidos": pedidos,
        "total": len(pedidos),
        "sectors": access["sectors"],
        "papel": access["role"],
        "acompanhados": database.listar_acompanhados(access["username"]),
    }


@router.get("/SDCTratativas/logout")
async def portal_logout():
    resp = RedirectResponse("/SDCTratativas", status_code=303)
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@router.get("/SDCTratativas")
async def portal_raiz():
    return RedirectResponse("/SDCTratativas/home", status_code=303)


@router.get("/SDCTratativas/login", response_class=HTMLResponse)
async def portal_login_page(request: Request):
    """Tela de login dedicada (se ja logado, vai pra home)."""
    if _portal_user(request) is not None:
        return RedirectResponse("/SDCTratativas/home", status_code=303)
    return _render(
        "portal_login.html",
        erro=request.query_params.get("erro", ""),
    )


@router.get("/SDCTratativas/ajuda", response_class=HTMLResponse)
async def portal_ajuda():
    """Pagina de ajuda (publica — acessivel sem login)."""
    return _render("portal_ajuda.html")


# Logo oficial do app (mesma imagem do header do cliente) — servida
# para o portal usar, fim do CSS que tentava imitar a logo.
_LOGO_PATH = (
    Path(__file__).resolve().parent.parent / "client" / "assets"
    / "logo_header.png"
)


@router.get("/SDCTratativas/logo.png")
async def portal_logo():
    if _LOGO_PATH.exists():
        return FileResponse(str(_LOGO_PATH), media_type="image/png")
    return JSONResponse({"error": "logo nao encontrada"}, status_code=404)


# Favicon proprio: azul SNF com SDC branco (visivel em aba clara e escura).
# A logo_header.png e feita para fundo escuro e some como icone em tema claro.
_FAVICON_PATH = Path(__file__).parent / "templates" / "favicon.svg"


@router.get("/SDCTratativas/favicon.svg")
async def portal_favicon():
    if _FAVICON_PATH.exists():
        return FileResponse(str(_FAVICON_PATH), media_type="image/svg+xml")
    return JSONResponse({"error": "favicon nao encontrado"}, status_code=404)


# Favicon em PNG (letras rasterizadas e centradas na geracao — nao depende
# de renderizacao de texto/fonte do navegador, que deslocava o SVG).
_FAVICON_PNG_PATH = Path(__file__).parent / "templates" / "favicon.png"


@router.get("/SDCTratativas/favicon.png")
async def portal_favicon_png():
    if _FAVICON_PNG_PATH.exists():
        return FileResponse(str(_FAVICON_PNG_PATH), media_type="image/png")
    return JSONResponse({"error": "favicon nao encontrado"}, status_code=404)


@router.get("/portal")
async def portal_legacy():
    """Caminho antigo — mantido como redirect para nao quebrar."""
    return RedirectResponse("/SDCTratativas/home", status_code=301)


@router.get("/portal/login")
async def portal_legacy_login():
    return RedirectResponse("/SDCTratativas/login", status_code=301)


@router.get("/portal/home")
async def portal_legacy_home():
    return RedirectResponse("/SDCTratativas/home", status_code=301)


@router.get("/portal/ajuda")
async def portal_legacy_ajuda():
    return RedirectResponse("/SDCTratativas/ajuda", status_code=301)


@router.get("/login")
async def login_curto():
    """Atalho /login -> tela de login do portal."""
    return RedirectResponse("/SDCTratativas/login", status_code=301)


@router.get("/SDCtratativas/{resto:path}")
async def portal_typo_t(resto: str):
    """Capitalizacao errada comum (SDCtratativas) -> canonico."""
    return RedirectResponse(f"/SDCTratativas/{resto}", status_code=301)


@router.get("/sdctratativas/{resto:path}")
async def portal_typo_lower(resto: str):
    """Tudo minusculo -> canonico."""
    return RedirectResponse(f"/SDCTratativas/{resto}", status_code=301)


@router.delete("/SDCTratativas/api/historico/{entry_id}")
@router.post("/SDCTratativas/api/historico/{entry_id}/apagar")
async def portal_apagar_historico(entry_id: int, request: Request):
    """Apaga UMA entrada do historico.

    Regra: admin do portal apaga qualquer entrada; qualquer usuario
    apaga apenas o proprio COMENTARIO (entry_type='comentario').
    Tratativas do app de compras: somente admin.
    """
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    entrada = database.get_historico_entry(entry_id)
    if entrada is None:
        return JSONResponse({"error": "nao_encontrado"}, status_code=404)
    eh_admin = access["role"] == "admin"
    eh_dono_comentario = (
        entrada["entry_type"] == "comentario"
        and entrada["user_windows"].casefold()
        == access["username"].casefold()
    )
    if not (eh_admin or eh_dono_comentario):
        return JSONResponse({"error": "sem_permissao"}, status_code=403)
    database.apagar_historico(entry_id)
    logger.info(
        f"[PORTAL] historico {entry_id} apagado por "
        f"{access['username']} (pc={entrada['pc_number']}, "
        f"tipo={entrada['entry_type']})"
    )
    return {"ok": True, "pc_number": entrada["pc_number"]}


@router.post("/SDCTratativas/ajuda/feedback")
async def portal_feedback(
    request: Request,
    categoria: str = Form(...),
    mensagem: str = Form(...),
    nome: str = Form(""),
    allow_contact: str = Form(""),
):
    """Feedback/suporte da pagina de ajuda — envia e-mail anonimo pelo
    Outlook da maquina servidora (mesmo mecanismo da aba Ajuda do app).
    Publico: nao exige login; se logado, identifica pelo cookie."""
    access = _portal_user(request)
    remetente = access["username"] if access else (nome or "").strip() or None
    try:
        send_feedback(
            categoria, mensagem,
            allow_contact=bool(allow_contact),
            windows_user=remetente,
        )
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except MailerError as e:
        logger.error(f"[PORTAL] feedback falhou: {e}")
        return JSONResponse(
            {"error": "Não foi possível enviar agora. Tente pela aba "
                      "Ajuda do app SDC ou contate o suporte por "
                      "telefone/ramal."},
            status_code=502,
        )
    logger.info(
        f"[PORTAL] feedback '{categoria}' enviado por "
        f"{remetente or 'anonimo'}"
    )
    return {"ok": True}


@router.get("/SDCTratativas/api/pedido/{pc_number}")
async def portal_pedido_detalhe(pc_number: str, request: Request):
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    registro = database.get_followup_record(pc_number)
    if registro is None or not database.pedido_permitido(
        registro, access["sectors"]
    ):
        # 404 proposital: nao revela se o pedido existe fora do escopo
        return JSONResponse({"error": "nao_encontrado"}, status_code=404)
    return {
        "registro": registro,
        "itens": database.get_followup_items_full(pc_number),
        "historico": database.get_followup_history(pc_number),
        "papel": access["role"],
        "usuario": access["username"],
        "acompanhando": pc_number in database.listar_acompanhados(
            access["username"]
        ),
    }


@router.post("/SDCTratativas/api/item/{item_id}/receber")
async def portal_receber_item(item_id: int, request: Request):
    """Almoxarifado sinaliza a chegada de um item (Etapa 3)."""
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    if access["role"] != "almoxarifado":
        return JSONResponse({"error": "sem_permissao"}, status_code=403)
    pc = database.receber_item(item_id, access["username"])
    if pc is None:
        return JSONResponse({"error": "item_nao_encontrado"}, status_code=404)
    registro = database.get_followup_record(pc)
    if registro is None or not database.pedido_permitido(
        registro, access["sectors"]
    ):
        return JSONResponse({"error": "nao_encontrado"}, status_code=404)
    encerrou = False
    if database.pedido_todos_recebidos(pc):
        encerrou = database.encerrar_pedido_almoxarifado(
            pc, access["username"]
        )
    logger.info(
        f"[PORTAL] item {item_id} recebido por {access['username']} "
        f"(pc={pc}, encerrado={encerrou})"
    )
    return {"ok": True, "pc_number": pc, "pedido_encerrado": encerrou}


@router.post("/SDCTratativas/api/pedido/{pc_number}/acompanhar")
async def portal_acompanhar(pc_number: str, request: Request):
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    registro = database.get_followup_record(pc_number)
    if registro is None or not database.pedido_permitido(
        registro, access["sectors"]
    ):
        return JSONResponse({"error": "nao_encontrado"}, status_code=404)
    database.acompanhar_pedido(access["username"], pc_number)
    return {"ok": True}


@router.post("/SDCTratativas/api/pedido/{pc_number}/desacompanhar")
async def portal_desacompanhar(pc_number: str, request: Request):
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    database.desacompanhar_pedido(access["username"], pc_number)
    return {"ok": True}


@router.post("/SDCTratativas/api/pedido/{pc_number}/comentario")
async def portal_comentario(
    pc_number: str, request: Request, texto: str = Form(...)
):
    access = _portal_user(request)
    if access is None:
        return JSONResponse({"error": "nao_autenticado"}, status_code=401)
    texto = (texto or "").strip()
    if not texto:
        return JSONResponse({"error": "texto_vazio"}, status_code=400)
    registro = database.get_followup_record(pc_number)
    if registro is None or not database.pedido_permitido(
        registro, access["sectors"]
    ):
        return JSONResponse({"error": "nao_encontrado"}, status_code=404)
    database.add_followup_comment(
        pc_number, access["username"], texto[:2000]
    )
    logger.info(f"[PORTAL] comentário de {access['username']} em {pc_number}")
    return {"ok": True}
