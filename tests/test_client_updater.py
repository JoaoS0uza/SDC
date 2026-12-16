"""Testes do canal de atualização no cliente (client/updater.py).

Foco nas funções puras: comparação de versão, verificação de assinatura
Ed25519 com a chave embutida e validação do arquivo baixado.
"""
import hashlib

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

from client import updater


@pytest.fixture()
def fake_keypair(monkeypatch):
    """Par Ed25519 novo; a chave pública substitui a embutida."""
    priv = Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    monkeypatch.setattr(updater, "_public_key_pem", lambda: pub_pem)
    return priv


def make_meta(priv, version="2.1.0", payload=b"instalador"):
    meta = {
        "version": version,
        "min_client_version": "2.0.0",
        "published_at": "2026-08-20T12:00:00Z",
        "filename": f"SDC-Client-Update-{version}.exe",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "mandatory": False,
        "notes": "Correções",
    }
    meta["signature"] = priv.sign(updater.canonical_payload(meta)).hex()
    return meta


class TestVersionCompare:
    @pytest.mark.parametrize("cand,cur,esperado", [
        ("2.1.0", "2.0.0", True),
        ("2.0.0", "2.1.0", False),
        ("2.1.0", "2.1.0", False),
        ("10.0.0", "9.9.9", True),
        ("2.1", "2.0.9", True),
    ])
    def test_version_newer(self, cand, cur, esperado):
        assert updater.version_newer(cand, cur) is esperado

    def test_version_supported(self):
        assert updater.version_supported({"min_client_version": "2.0.0"}, "2.0.0")
        assert updater.version_supported({"min_client_version": "2.0.0"}, "2.1.0")
        assert not updater.version_supported({"min_client_version": "2.5.0"}, "2.0.0")


class TestSignature:
    def test_meta_valida_confere(self, fake_keypair):
        meta = make_meta(fake_keypair)
        assert updater.verify_update(meta) is True

    def test_meta_adulterada_falha(self, fake_keypair):
        meta = make_meta(fake_keypair)
        meta["notes"] = "texto adulterado por terceiros"
        assert updater.verify_update(meta) is False

    def test_assinatura_de_outra_chave_falha(self, fake_keypair):
        meta = make_meta(fake_keypair)
        outra = Ed25519PrivateKey.generate()
        meta["signature"] = outra.sign(updater.canonical_payload(meta)).hex()
        assert updater.verify_update(meta) is False

    def test_mandatory_adulterado_falha(self, fake_keypair):
        meta = make_meta(fake_keypair)
        meta["mandatory"] = True  # alguém tentou forçar obrigatoriedade
        assert updater.verify_update(meta) is False


class TestDownloadVerify:
    def test_arquivo_correto(self, tmp_path, fake_keypair):
        payload = b"conteudo-do-instalador" * 100
        meta = make_meta(fake_keypair, payload=payload)
        f = tmp_path / "update.exe.part"
        f.write_bytes(payload)
        assert updater.verify_downloaded_file(f, meta) is True

    def test_arquivo_corrompido(self, tmp_path, fake_keypair):
        payload = b"conteudo-do-instalador" * 100
        meta = make_meta(fake_keypair, payload=payload)
        f = tmp_path / "update.exe.part"
        f.write_bytes(payload[:-5] + b"XXXXX")
        assert updater.verify_downloaded_file(f, meta) is False

    def test_tamanho_errado(self, tmp_path, fake_keypair):
        payload = b"conteudo-do-instalador" * 100
        meta = make_meta(fake_keypair, payload=payload)
        f = tmp_path / "update.exe.part"
        f.write_bytes(payload + b"lixo-extra")
        assert updater.verify_downloaded_file(f, meta) is False


class TestCanonicalParity:
    """O formato canônico do cliente precisa ser idêntico ao do servidor."""

    def test_mesmo_payload_que_servidor(self):
        from server.update_store import canonical_payload as server_payload
        meta = {
            "version": "2.1.0",
            "min_client_version": "2.0.0",
            "published_at": "2026-08-20T12:00:00Z",
            "filename": "SDC-Client-Update-2.1.0.exe",
            "size": 1234,
            "sha256": "ab" * 32,
            "mandatory": True,
            "notes": "Acentuação: ção, é, í",
        }
        assert updater.canonical_payload(meta) == server_payload(meta)
