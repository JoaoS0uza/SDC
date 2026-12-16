# ============================================================
#  signing.py
#  Assinatura Ed25519 do Publisher — geração/carregamento de
#  chaves e assinatura do payload canônico de atualização.
#
#  ATENÇÃO: o formato do payload canônico precisa ser
#  IDÊNTICO, byte a byte, ao de server/update_store.py e de
#  client/updater.py. Mudou aqui, muda nos três.
# ============================================================
import hashlib
from pathlib import Path
from typing import Any, Dict, Tuple

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

KEYS_DIR = Path(__file__).resolve().parent / "keys"
PRIVATE_KEY_FILE = KEYS_DIR / "update_private_key.pem"
PUBLIC_KEY_FILE = KEYS_DIR / "update_public_key.pem"


def canonical_payload(meta: Dict[str, Any]) -> bytes:
    """Serialização canônica dos metadados — é ISSO que é assinado.

    Publisher, servidor e cliente precisam produzir byte a byte a mesma
    string; por isso o formato é fixo, um campo por linha, sem espaços.
    """
    fields = [
        "sdc-update-v1",
        str(meta["version"]),
        str(meta.get("min_client_version", "0.0.0")),
        str(meta["published_at"]),
        str(meta["filename"]),
        str(meta["size"]),
        str(meta["sha256"]),
        "1" if meta.get("mandatory") else "0",
        str(meta.get("notes", "")),
    ]
    return "\n".join(fields).encode("utf-8")


def generate_keypair() -> Tuple[str, str]:
    """Gera um novo par de chaves Ed25519 e grava em publisher/keys/.

    Returns:
        (private_pem, public_pem)
    """
    priv = Ed25519PrivateKey.generate()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")

    KEYS_DIR.mkdir(parents=True, exist_ok=True)
    PRIVATE_KEY_FILE.write_text(priv_pem, encoding="utf-8")
    PUBLIC_KEY_FILE.write_text(pub_pem, encoding="utf-8")
    return priv_pem, pub_pem


def load_private_key() -> Ed25519PrivateKey:
    """Carrega a chave privada do Publisher.

    Raises:
        FileNotFoundError: chave não existe — rode generate_keypair().
    """
    if not PRIVATE_KEY_FILE.exists():
        raise FileNotFoundError(
            f"Chave privada não encontrada em {PRIVATE_KEY_FILE}. "
            "Gere um par de chaves antes de publicar."
        )
    pem = PRIVATE_KEY_FILE.read_bytes()
    key = serialization.load_pem_private_key(pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("A chave carregada não é Ed25519.")
    return key


def load_public_key_pem() -> str:
    """Retorna a chave pública em PEM (derivada da privada)."""
    priv = load_private_key()
    return priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")


def sha256_of_file(path: Path) -> str:
    """SHA256 de um arquivo em hexadecimal minúsculo."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sign_update(meta: Dict[str, Any]) -> str:
    """Assina os metadados e retorna a assinatura em hexadecimal."""
    priv = load_private_key()
    return priv.sign(canonical_payload(meta)).hex()
