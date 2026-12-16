"""Testes dos endpoints HTTP do canal de atualizações (server/main.py).

Usa TestClient com o lifespan desligado na prática (o app sobe normalmente,
mas as funções de banco/senha/store são substituídas por dublês).
"""
import hashlib
import io
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient

from server import update_store
from server.main import app
from server.auth import require_admin
from server.update_store import canonical_payload


@pytest.fixture()
def client(tmp_path, monkeypatch):
    upd = tmp_path / "updates"
    monkeypatch.setattr(update_store, "UPDATES_DIR", upd)
    monkeypatch.setattr(update_store, "LATEST_FILE", upd / "latest.json")
    monkeypatch.setattr(update_store, "HISTORY_FILE", upd / "history.json")
    monkeypatch.setattr(update_store, "PINNED_KEY_FILE", upd / "publisher_public_key.pem")
    monkeypatch.setattr(update_store, "AUDIT_LOG", upd / "audit.log")

    import server.main as main_mod
    monkeypatch.setattr(main_mod, "admin_password_is_set", lambda: True)
    monkeypatch.setattr(main_mod, "verify_admin_password", lambda pw: pw == "s3nh4")

    # Bypass da autenticação de admin do Windows (testada em outro lugar)
    app.dependency_overrides[require_admin] = lambda: {"windows_user": "tester.admin"}
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_signed_update(version="2.1.0", payload=b"instalador-fake"):
    priv = Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    meta = {
        "version": version,
        "min_client_version": "2.0.0",
        "published_at": "2026-08-20T12:00:00Z",
        "filename": f"SDC-Client-Update-{version}.exe",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "mandatory": False,
        "notes": "Correções gerais",
    }
    meta["signature"] = priv.sign(canonical_payload(meta)).hex()
    return pub_pem, meta, payload


def publish(client, pub_pem, meta, payload, password="s3nh4"):
    return client.post(
        "/api/admin/updates/publish",
        files={"file": (meta["filename"], io.BytesIO(payload),
                        "application/octet-stream")},
        data={
            "version": meta["version"],
            "sha256": meta["sha256"],
            "signature": meta["signature"],
            "publisher_pubkey": pub_pem,
            "notes": meta["notes"],
            "mandatory": str(meta["mandatory"]).lower(),
            "min_client_version": meta["min_client_version"],
            "published_at": meta["published_at"],
            "password": password,
        },
    )


class TestLatest:
    def test_sem_atualizacao_retorna_204(self, client):
        resp = client.get("/api/updates/latest")
        assert resp.status_code == 204

    def test_apos_publicar_retorna_metadados(self, client):
        pub_pem, meta, payload = make_signed_update()
        assert publish(client, pub_pem, meta, payload).status_code == 200

        resp = client.get("/api/updates/latest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "2.1.0"
        assert data["sha256"] == meta["sha256"]


class TestDownload:
    def test_download_sem_update_404(self, client):
        assert client.get("/api/updates/download").status_code == 404

    def test_download_retorna_arquivo(self, client):
        pub_pem, meta, payload = make_signed_update()
        publish(client, pub_pem, meta, payload)
        resp = client.get("/api/updates/download")
        assert resp.status_code == 200
        assert resp.content == payload


class TestPublishEndpoint:
    def test_publicacao_bem_sucedida(self, client):
        pub_pem, meta, payload = make_signed_update()
        resp = publish(client, pub_pem, meta, payload)
        assert resp.status_code == 200
        assert resp.json()["version"] == "2.1.0"

    def test_senha_errada_403(self, client):
        pub_pem, meta, payload = make_signed_update()
        resp = publish(client, pub_pem, meta, payload, password="errada")
        assert resp.status_code == 403

    def test_assinatura_invalida_422(self, client):
        pub_pem, meta, payload = make_signed_update()
        meta["signature"] = "00" * 64  # assinatura quebrada
        resp = publish(client, pub_pem, meta, payload)
        assert resp.status_code == 422


class TestRetract:
    def test_retrair_apos_publicar(self, client):
        pub_pem, meta, payload = make_signed_update()
        publish(client, pub_pem, meta, payload)

        resp = client.post("/api/admin/updates/retract",
                           json={"pc_number": "", "password": "s3nh4"})
        assert resp.status_code == 200
        assert client.get("/api/updates/latest").status_code == 204

    def test_retrair_sem_nada_404(self, client):
        resp = client.post("/api/admin/updates/retract",
                           json={"pc_number": "", "password": "s3nh4"})
        assert resp.status_code == 404


class TestReport:
    def test_relatorio_registrado(self, client):
        resp = client.post("/api/updates/report", json={
            "version": "2.1.0",
            "result": "downloaded",
            "detail": "",
            "client_version": "2.0.0",
        })
        assert resp.status_code == 200
        assert resp.json()["success"] is True

        resp = client.get("/api/admin/updates/adoption")
        assert resp.status_code == 200
        reports = resp.json()["reports"]
        assert len(reports) == 1
        assert reports[0]["version"] == "2.1.0"
