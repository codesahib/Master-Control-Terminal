import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.owner_auth import COOKIE_NAME, COOKIE_PATH
from app.core.owner_password import hash_password
from app.main import app


@pytest.fixture
def owner_client(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "local")
    monkeypatch.setattr(settings, "owner_email", "owner@example.com")
    monkeypatch.setattr(settings, "owner_password_hash", hash_password("correct-test-password"))
    monkeypatch.setattr(settings, "owner_session_secret", "test-secret-" * 8)
    monkeypatch.setattr(settings, "public_origin", "https://localhost")
    return TestClient(app, base_url="https://localhost", follow_redirects=False)


def sign_in(client, email="owner@example.com", password="correct-test-password", origin="https://localhost"):
    return client.post("/login", data={"email": email, "password": password}, headers={"Origin": origin})


def test_private_session_required(owner_client):
    assert owner_client.get("/internal/access-check").status_code == 401
    assert owner_client.get("/platforms", headers={"X-Requested-With": "master-terminal"}).status_code == 401
    assert owner_client.get("/internal/auth-required").headers["location"] == "/login"


def test_login_only_owner(owner_client):
    assert owner_client.get("/login").status_code == 200
    assert sign_in(owner_client, email="stranger@example.com").status_code == 401
    assert sign_in(owner_client, password="bad-password").status_code == 401
    assert sign_in(owner_client, origin="https://evil.example").status_code == 403
    response = sign_in(owner_client, email="OWNER@example.com")
    assert response.status_code == 303
    cookie = response.headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert f"Path={COOKIE_PATH}" in cookie
    token = response.cookies[COOKIE_NAME]
    # The gateway forwards the path-scoped browser cookie to the internal check.
    owner_client.cookies.clear()
    headers = {"Cookie": f"{COOKIE_NAME}={token}"}
    assert owner_client.get("/internal/access-check", headers=headers).status_code == 200
    assert owner_client.get("/platforms", headers=headers).status_code == 403
    assert owner_client.get("/internal/access-check", headers={"Cookie": f"{COOKIE_NAME}=forged"}).status_code == 401


def test_logout_clears_session(owner_client):
    assert sign_in(owner_client).status_code == 303
    assert owner_client.post("/logout", headers={"Origin": "https://evil.example"}).status_code == 403
    response = owner_client.post("/logout", headers={"Origin": "https://localhost"})
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert "Max-Age=0" in response.headers["set-cookie"]
