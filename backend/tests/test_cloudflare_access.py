from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core import access
from app.core.config import settings
from app.main import app


@pytest.fixture
def access_client(monkeypatch):
    monkeypatch.setattr(settings, "access_required", True)
    monkeypatch.setattr(settings, "access_team_domain", "https://test.cloudflareaccess.com")
    monkeypatch.setattr(settings, "access_audience", "terminal")
    monkeypatch.setattr(settings, "access_email", "owner@example.com")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=private_key.public_key()))
    monkeypatch.setattr(access, "signing_keys", lambda _: keys)

    def token(**overrides):
        now = datetime.now(timezone.utc)
        claims = dict(iss=settings.access_team_domain, aud="terminal", email="owner@example.com",
                      iat=now, exp=now + timedelta(minutes=5))
        claims.update(overrides)
        return jwt.encode(claims, private_key, algorithm="RS256")

    return TestClient(app, base_url="http://localhost"), token


def test_access_assertion_required(access_client):
    client, _ = access_client
    assert client.get("/internal/access-check").status_code == 401
    assert client.get("/platforms", headers={"X-Requested-With": "master-terminal"}).status_code == 401
    assert client.get("/internal/access-check", headers={"Cf-Access-Jwt-Assertion": "forged"}).status_code == 401


def test_valid_access_assertion(access_client):
    client, token = access_client
    headers = {"Cf-Access-Jwt-Assertion": token()}
    assert client.get("/internal/access-check", headers=headers).status_code == 200
    assert client.get("/platforms", headers=headers).status_code == 403


@pytest.mark.parametrize("overrides,status", [
    ({"aud": "other-app"}, 401),
    ({"iss": "https://other.cloudflareaccess.com"}, 401),
    ({"exp": 0}, 401),
    ({"email": "other@example.com"}, 403),
])
def test_reject_invalid_claims(access_client, overrides, status):
    client, token = access_client
    assert client.get("/internal/access-check", headers={"Cf-Access-Jwt-Assertion": token(**overrides)}).status_code == status
