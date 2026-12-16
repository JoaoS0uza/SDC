"""Testes do canal de atualizações no servidor (server/update_store.py).

Cobre: publicação, anti-downgrade, key pinning, verificação de assinatura
Ed25519, integridade SHA256, retração e telemetria de adoção.
"""
import hashlib
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

from server import update_store
from server.update_store import (
    UpdateStoreError, canonical_payload, verify_signature,
)


@pytest.fixture()
def updates_tmp(tmp_path, monkeypatch):
    """Redireciona todos os arquivos do canal de atualização para tmp."""
    upd = tmp_path / "updates"
    monkeypatch.setattr(update_store, "UPDATES_DIR", upd)
    monkeypatch.setattr(update_store, "LATEST_FILE", upd / "latest.json")
    monkeypatch.setattr(update_store, "HISTORY_FILE", upd / "history.json")
    monkeypatch.setattr(update_store, "PINNED_KEY_FILE", upd / "publisher_public_key.pem")
    monkeypatch.setattr(update_store, "AUDIT_LOG", upd / "audit.log")
    return upd


@pytest.fixture()
def keypair():
    """Par de chaves Ed25519 novo para cada teste."""
    priv = Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return priv, pub_pem


def make_meta(priv, version="2.1.0", payload=b"instalador-fake", notes="correções"):
    """Monta metadados assinados de forma válida para o payload dado."""
    meta = {
        "version": version,
        "min_client_version": "2.0.0",
        "published_at": "2026-08-20T12:00:00Z",
        "filename": f"setup-{version}.exe",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "notes": notes,
        "mandatory": False,
    }
    # O nome do arquivo gravado é o sanitizado — assinar com ele
    meta["filename"] = f"SDC-Client-Update-{version}.exe"
    sig = priv.sign(canonical_payload(meta))
    meta["signature"] = sig.hex()
    return meta


class TestCanonicalPayload:
    def test_formato_estavel(self):
        meta = {
            "version": "2.1.0",
            "min_client_version": "2.0.0",
            "published_at": "2026-08-20T12:00:00Z",
            "filename": "SDC-Client-Update-2.1.0.exe",
            "size": 123,
            "sha256": "ab" * 32,
        }
        payload = canonical_payload(meta).decode("utf-8")
        lines = payload.split("\n")
        assert lines[0] == "sdc-update-v1"
        assert lines[1] == "2.1.0"
        assert len(lines) == 9

    def test_assinatura_confere_e_adulteracao_falha(self, keypair):
        priv, pub_pem = keypair
        meta = make_meta(priv)
        assert verify_signature(pub_pem, meta)
        adulterado = dict(meta, notes="adulterado")
        assert not verify_signature(pub_pem, adulterado)


class TestPublish:
    def test_publicacao_valida(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        payload = b"conteudo-do-instalador"
        meta = make_meta(priv, "2.1.0", payload)
        result = update_store.publish(payload, meta, pub_pem, "jose.silva")

        assert result["version"] == "2.1.0"
        latest = update_store.get_latest()
        assert latest is not None
        assert latest["sha256"] == hashlib.sha256(payload).hexdigest()

        path = update_store.get_installer_path()
        assert path is not None
        assert path.read_bytes() == payload
        # Chave fixada na primeira publicação
        assert update_store.PINNED_KEY_FILE.read_text().strip() == pub_pem.strip()

    def test_rejeita_sha256_divergente(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        meta = make_meta(priv, "2.1.0", b"original")
        with pytest.raises(UpdateStoreError, match="SHA256"):
            # Mesmo tamanho, conteúdo diferente — cai na checagem de hash
            update_store.publish(b"adult3r4", meta, pub_pem, "jose.silva")

    def test_rejeita_assinatura_invalida(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        payload = b"instalador"
        meta = make_meta(priv, "2.1.0", payload)
        outra_chave = Ed25519PrivateKey.generate()
        meta["signature"] = outra_chave.sign(canonical_payload(meta)).hex()
        with pytest.raises(UpdateStoreError, match="Assinatura"):
            update_store.publish(payload, meta, pub_pem, "jose.silva")

    def test_anti_downgrade(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        payload = b"v1"
        update_store.publish(payload, make_meta(priv, "2.1.0", payload), pub_pem, "admin")
        with pytest.raises(UpdateStoreError, match="não é mais nova"):
            update_store.publish(payload, make_meta(priv, "2.0.9", payload), pub_pem, "admin")

    def test_key_pinning_rejeita_chave_divergente(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        payload = b"v1"
        update_store.publish(payload, make_meta(priv, "2.1.0", payload), pub_pem, "admin")

        priv2 = Ed25519PrivateKey.generate()
        pub2 = priv2.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("utf-8")
        meta2 = make_meta(priv2, "2.2.0", payload)
        with pytest.raises(UpdateStoreError, match="[Dd]ivergente"):
            update_store.publish(payload, meta2, pub2, "invasor")

    def test_versao_invalida_rejeitada(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        payload = b"x"
        meta = make_meta(priv, "../../etc/passwd", payload)
        with pytest.raises(UpdateStoreError, match="[Vv]ersão"):
            update_store.publish(payload, meta, pub_pem, "admin")

    def test_tamanho_maximo(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        meta = make_meta(priv, "2.1.0", b"x")
        meta["size"] = update_store.MAX_INSTALLER_BYTES + 1
        with pytest.raises(UpdateStoreError, match="tamanho máximo"):
            update_store.publish(b"x" * (update_store.MAX_INSTALLER_BYTES + 1),
                                 meta, pub_pem, "admin")


class TestRetract:
    def test_retrair_remove_latest(self, updates_tmp, keypair):
        priv, pub_pem = keypair
        payload = b"inst"
        update_store.publish(payload, make_meta(priv, "2.1.0", payload), pub_pem, "admin")
        assert update_store.get_latest() is not None

        assert update_store.retract("admin") is True
        assert update_store.get_latest() is None
        assert update_store.get_installer_path() is None

    def test_retrair_sem_nada_publicado(self, updates_tmp):
        assert update_store.retract("admin") is False


class TestAdoption:
    def test_registra_e_limita_relatorios(self, updates_tmp):
        for i in range(1005):
            update_store.record_report({"version": "2.1.0", "result": "downloaded",
                                        "detail": str(i)})
        reports = update_store.get_adoption()
        assert len(reports) == 1000
        # Mantém os mais recentes
        assert reports[-1]["detail"] == "1004"


class TestVersionCompare:
    @pytest.mark.parametrize("cand,cur,esperado", [
        ("2.1.0", "2.0.9", True),
        ("2.0.9", "2.1.0", False),
        ("2.1.0", "2.1.0", False),
        ("10.0.0", "9.9.9", True),
        ("2.1", "2.0.9", True),
    ])
    def test_comparacao(self, cand, cur, esperado):
        assert update_store._version_newer(cand, cur) is esperado
