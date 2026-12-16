# ============================================================
#  server/portal_auth.py
#  Autenticação do Portal de Tratativas: valida usuário/senha do
#  Windows contra o AD (simple bind LDAP) e mantém a sessão em
#  cookie assinado (HMAC). A senha é validada e descartada —
#  nunca armazenada em lugar nenhum.
#
#  Decisão de design (2026-09-15): HTTP na intranet, sem SSO —
#  a equipe de redes confirmou que não há VLAN/GPO por setor, e o
#  diagnóstico de identidade não encontrou discriminante automático
#  confiável. Login + tabela portal_access é o mecanismo.
# ============================================================
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from ldap3 import Connection, Server
from ldap3.core.exceptions import (
    LDAPException,
    LDAPInvalidCredentialsResult,
)

from .config import AD_SERVER, AD_DOMAIN, DATA_DIR

logger = logging.getLogger(__name__)

SESSION_COOKIE = "snf_portal"
SESSION_DAYS = 7

_SECRET_PATH = Path(DATA_DIR) / "portal_secret.key"
_secret_cache: Optional[bytes] = None


def _secret() -> bytes:
    """Segredo HMAC do cookie: persistido em arquivo, gerado na 1ª
    execução, nunca hardcoded. Se o arquivo for inacessível, cai num
    segredo em memória (sessões não sobrevivem a restart — aceitável)."""
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache
    try:
        if _SECRET_PATH.exists():
            _secret_cache = _SECRET_PATH.read_bytes().strip()
            return _secret_cache
        _SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
        _secret_cache = secrets.token_bytes(32)
        _SECRET_PATH.write_bytes(_secret_cache)
        try:
            os.chmod(_SECRET_PATH, 0o600)
        except OSError:
            pass
        return _secret_cache
    except OSError as e:
        logger.warning(
            f"[PORTAL] não conseguiu persistir o segredo da sessão: {e}"
        )
        _secret_cache = secrets.token_bytes(32)
        return _secret_cache


def _candidate_servers() -> List[str]:
    """Endereços LDAP a tentar, em ordem de preferência.

    O FQDN fixo do config pode não resolver no DNS interno (caso real:
    16/09/2026, LDAPSocketOpenError 'invalid server address' para
    BR-CA-DC2.flopamdobrasil.com.br). Esta cadeia cobre os casos comuns
    sem configuração manual:
        1. SDC_AD_SERVER (env, se definida — ganha sempre)
        2. LOGONSERVER da máquina do servidor (o DC local dela)
        3. FQDN do LOGONSERVER
        4. o nome do domínio (alguns ambientes apontam para os DCs)
        5. AD_SERVER do config (último recurso)
    """
    cands: List[str] = []
    env = os.environ.get("SDC_AD_SERVER", "").strip()
    if env:
        cands.append(env)
    logon = os.environ.get("LOGONSERVER", "").strip().lstrip("\\").strip()
    if logon:
        cands.append(f"ldap://{logon}")
        cands.append(f"ldap://{logon.lower()}.{AD_DOMAIN}")
    cands.append(f"ldap://{AD_DOMAIN}")
    cands.append(AD_SERVER)
    vistos = set()
    unicos = []
    for c in cands:
        if c and c not in vistos:
            vistos.add(c)
            unicos.append(c)
    return unicos


def validate_ad_credentials(username: str, password: str) -> bool:
    """Valida usuário/senha do Windows contra o AD (simple bind).

    Tenta os servidores candidatos em ordem. Credencial inválida falha
    na hora (não adianta tentar outro DC). Falha de conexão em todos
    retorna False (nunca levanta exceção).
    """
    user = (username or "").strip()
    if not user or not password:
        return False
    if any(c in user for c in "\\/(),;\"'"):
        return False
    ultimo_erro: Optional[Exception] = None
    for endereco in _candidate_servers():
        server = Server(endereco, get_info=None)
        try:
            conn = Connection(
                server,
                user=f"{user}@{AD_DOMAIN}",
                password=password,
                auto_bind=True,
                receive_timeout=10,
            )
            conn.unbind()
            return True
        except LDAPInvalidCredentialsResult:
            return False
        except LDAPException as e:
            ultimo_erro = e
            logger.info(f"[PORTAL] bind AD em {endereco} falhou: {e}")
            continue
        except Exception as e:
            logger.error(f"[PORTAL] erro inesperado no bind AD: {e}")
            return False
    logger.info(f"[PORTAL] bind AD recusado para '{user}': {ultimo_erro}")
    return False


def _sign(payload_b64: str) -> str:
    return hmac.new(
        _secret(), payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()


def create_session(username: str) -> str:
    """Gera o valor do cookie de sessão (payload + assinatura HMAC)."""
    payload = {
        "u": username,
        "exp": int(
            (datetime.now() + timedelta(days=SESSION_DAYS)).timestamp()
        ),
    }
    b64 = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    return f"{b64}.{_sign(b64)}"


def verify_session(cookie_value: str) -> Optional[str]:
    """Valida o cookie e retorna o usuário; None se inválido/expirado."""
    if not cookie_value:
        return None
    try:
        b64, sig = cookie_value.rsplit(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, _sign(b64)):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except Exception:
        return None
    try:
        if int(payload.get("exp", 0)) < int(datetime.now().timestamp()):
            return None
    except (TypeError, ValueError):
        return None
    username = str(payload.get("u", "")).strip()
    return username or None
