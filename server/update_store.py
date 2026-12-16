# -*- coding: utf-8 -*-
# ============================================================
#  server/update_store.py
#  Canal de atualização do cliente — armazenamento e confiança.
#
#  Segurança (camadas):
#   1. O instalador é ASSINADO (Ed25519) pelo Publisher; o servidor
#      só armazena blob + metadados + assinatura — nunca vê a chave
#      privada. Quem adultera o arquivo no servidor não consegue
#      gerar uma assinatura válida, e o cliente rejeita.
#   2. Key pinning: a primeira publicação fixa a chave pública do
#      Publisher; publicações posteriores com outra chave são
#      rejeitadas (impede troca silenciosa da identidade).
#   3. O hash SHA256 e o tamanho informados precisam bater com o
#      arquivo recebido (integridade na transferência).
#   4. Escritas são atômicas (arquivo temporário + rename): um
#      latest.json nunca fica pela metade.
#
#  NADA aqui toca o banco de dados — metadados em JSON, auditoria
#  em arquivo de log, instaladores em pasta própria.
# ============================================================

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DATA_DIR

UPDATES_DIR = DATA_DIR / "updates"
LATEST_FILE = UPDATES_DIR / "latest.json"
HISTORY_FILE = UPDATES_DIR / "history.json"
PINNED_KEY_FILE = UPDATES_DIR / "publisher_public_key.pem"
AUDIT_LOG = UPDATES_DIR / "audit.log"

# Tamanho máximo aceito para um instalador (proteção básica)
MAX_INSTALLER_BYTES = 500 * 1024 * 1024  # 500 MB

_SAFE_VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}$")


class UpdateStoreError(Exception):
    """Erro de validação/armazenamento do canal de atualização."""


def canonical_payload(meta: Dict[str, Any]) -> bytes:
    """Serialização canônica dos metadados — é ISSO que é assinado.

    Publisher e cliente precisam produzir byte a byte a mesma string;
    por isso o formato é fixo, um campo por linha, sem espaços.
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
        # Notas assinadas também — ninguém altera o texto de release no caminho
        str(meta.get("notes", "")),
    ]
    return "\n".join(fields).encode("utf-8")


def verify_signature(public_key_pem: str, meta: Dict[str, Any]) -> bool:
    """Confere a assinatura Ed25519 dos metadados com a chave pública."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
        from cryptography.hazmat.primitives.serialization import (
            load_pem_public_key,
        )
    except ImportError as exc:  # pragma: no cover - dependência presente
        raise UpdateStoreError(
            "Biblioteca 'cryptography' não instalada no servidor."
        ) from exc

    try:
        key = load_pem_public_key(public_key_pem.encode("utf-8"))
        if not isinstance(key, Ed25519PublicKey):
            return False
        signature = bytes.fromhex(str(meta.get("signature", "")))
        key.verify(signature, canonical_payload(meta))
        return True
    except Exception:
        return False


def _sha256_of_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    """Escreve JSON atomicamente (tmp + replace) — nunca fica pela metade."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_name, str(path))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _audit(event: str, detail: str) -> None:
    """Apenda uma linha no log de auditoria do canal de atualização."""
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat()
    with open(AUDIT_LOG, "a", encoding="utf-8") as f:
        f.write(f"{stamp} | {event} | {detail}\n")


def _sanitize_filename(version: str, original: str) -> str:
    """Nome padronizado do instalador — sem path traversal, sem espaços."""
    if not _SAFE_VERSION_RE.match(version):
        raise UpdateStoreError(f"Versão inválida: {version!r}")
    ext = ".exe" if original.lower().endswith(".exe") else ".exe"
    return f"SDC-Client-Update-{version}{ext}"


def get_latest() -> Optional[Dict[str, Any]]:
    """Retorna os metadados da atualização publicada, ou None."""
    if not LATEST_FILE.exists():
        return None
    try:
        return json.loads(LATEST_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def get_installer_path() -> Optional[Path]:
    """Caminho do instalador publicado, conferindo integridade básica."""
    meta = get_latest()
    if not meta:
        return None
    path = UPDATES_DIR / str(meta.get("filename", ""))
    if not path.exists() or path.stat().st_size != int(meta.get("size", -1)):
        return None
    return path


def publish(
    file_bytes: bytes,
    meta: Dict[str, Any],
    publisher_public_key_pem: str,
    published_by: str,
) -> Dict[str, Any]:
    """Publica uma nova atualização após todas as verificações.

    Raises:
        UpdateStoreError: qualquer falha de validação (assinatura,
            hash, tamanho, versão, chave divergente da fixada).
    """
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)

    version = str(meta.get("version", "")).strip()
    filename = _sanitize_filename(version, str(meta.get("filename", "")))

    if len(file_bytes) > MAX_INSTALLER_BYTES:
        raise UpdateStoreError("Instalador excede o tamanho máximo (500 MB).")
    if len(file_bytes) != int(meta.get("size", -1)):
        raise UpdateStoreError("Tamanho do arquivo não confere com os metadados.")

    # Key pinning: a primeira publicação fixa a chave; depois, só ela.
    if PINNED_KEY_FILE.exists():
        pinned = PINNED_KEY_FILE.read_text(encoding="utf-8").strip()
        if pinned != publisher_public_key_pem.strip():
            _audit("PUBLISH_REJECTED", f"chave divergente, by={published_by}")
            raise UpdateStoreError(
                "Chave pública divergente da chave fixada na primeira "
                "publicação. Publicação rejeitada."
            )

    meta = dict(meta)
    meta["filename"] = filename

    # Integridade: hash do arquivo recebido precisa bater
    real_hash = hashlib.sha256(file_bytes).hexdigest()
    if real_hash != str(meta.get("sha256", "")).lower():
        raise UpdateStoreError("SHA256 do arquivo não confere com os metadados.")

    # Autenticidade: assinatura Ed25519 dos metadados
    if not verify_signature(publisher_public_key_pem, meta):
        _audit("PUBLISH_REJECTED", f"assinatura inválida, by={published_by}")
        raise UpdateStoreError("Assinatura digital inválida.")

    # Anti-downgrade no servidor: nova versão precisa ser maior
    current = get_latest()
    if current and not _version_newer(version, str(current.get("version", "0"))):
        raise UpdateStoreError(
            f"Versão {version} não é mais nova que a publicada "
            f"({current.get('version')})."
        )

    # Grava instalador (atômico) e metadados
    installer_path = UPDATES_DIR / filename
    fd, tmp_name = tempfile.mkstemp(dir=str(UPDATES_DIR), suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(file_bytes)
        os.replace(tmp_name, str(installer_path))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    if not PINNED_KEY_FILE.exists():
        PINNED_KEY_FILE.write_text(publisher_public_key_pem.strip(), encoding="utf-8")

    _atomic_write_json(LATEST_FILE, meta)

    history: List[Dict[str, Any]] = []
    if HISTORY_FILE.exists():
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            history = list(data.get("items", []))
        except (OSError, json.JSONDecodeError, AttributeError):
            history = []
    history.append({
        "version": version,
        "published_at": meta.get("published_at"),
        "published_by": published_by,
        "sha256": real_hash,
        "mandatory": bool(meta.get("mandatory", False)),
    })
    _atomic_write_json(HISTORY_FILE, {"items": history})

    _audit("PUBLISHED", f"version={version} sha256={real_hash} by={published_by}")
    return meta


def retract(retracted_by: str) -> bool:
    """Retira a atualização do ar (o arquivo permanece no histórico)."""
    current = get_latest()
    if not current:
        return False
    if LATEST_FILE.exists():
        LATEST_FILE.unlink()
    _audit(
        "RETRACTED",
        f"version={current.get('version')} by={retracted_by}",
    )
    return True


def record_report(report: Dict[str, Any]) -> None:
    """Registra o resultado de atualização enviado por um cliente."""
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    reports_file = UPDATES_DIR / "adoption.json"
    reports: List[Dict[str, Any]] = []
    if reports_file.exists():
        try:
            data = json.loads(reports_file.read_text(encoding="utf-8"))
            reports = list(data.get("items", []))
        except (OSError, json.JSONDecodeError, AttributeError):
            reports = []
    report = dict(report)
    report["received_at"] = datetime.now(timezone.utc).isoformat()
    reports.append(report)
    # Mantém só os últimos 1000 relatórios
    _atomic_write_json(reports_file, {"items": reports[-1000:]})


def get_adoption() -> List[Dict[str, Any]]:
    """Lista os relatórios de atualização enviados pelos clientes."""
    reports_file = UPDATES_DIR / "adoption.json"
    if not reports_file.exists():
        return []
    try:
        data = json.loads(reports_file.read_text(encoding="utf-8"))
        return list(data.get("items", []))
    except (OSError, json.JSONDecodeError):
        return []


def _version_newer(candidate: str, current: str) -> bool:
    """Comparação semântica simples: 2.1 > 2.0.3, 3 > 2.9.9."""
    def _parts(v: str) -> tuple:
        return tuple(int(p) for p in v.split(".") if p.isdigit())

    a, b = _parts(candidate), _parts(current)
    size = max(len(a), len(b))
    a += (0,) * (size - len(a))
    b += (0,) * (size - len(b))
    return a > b
