from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, Request

from app.core.config import settings
from app.core.owner_password import verify_password

COOKIE_NAME = "master_terminal_session"
COOKIE_PATH = "/master-control-terminal"
SESSION_SECONDS = 8 * 60 * 60


def _configured() -> bool:
    return bool(settings.owner_email and settings.owner_password_hash and len(settings.owner_session_secret) >= 32)


def authenticate_owner(email: str, password: str) -> bool:
    if not _configured():
        raise HTTPException(status_code=503, detail="Owner login is not configured")
    password_valid = verify_password(password, settings.owner_password_hash)
    return password_valid and email.strip().casefold() == settings.owner_email.casefold()


def issue_session() -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": settings.owner_email.casefold(), "iat": now, "exp": now + timedelta(seconds=SESSION_SECONDS),
         "iss": "master-terminal", "aud": "owner-session"},
        settings.owner_session_secret, algorithm="HS256",
    )


def require_owner_session(request: Request) -> None:
    token = request.cookies.get(COOKIE_NAME)
    if not _configured() or not token:
        raise HTTPException(status_code=401, detail="Owner login required")
    try:
        claims = jwt.decode(token, settings.owner_session_secret, algorithms=["HS256"],
                            issuer="master-terminal", audience="owner-session",
                            options={"require": ["sub", "exp", "iat"]})
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid or expired session") from None
    if claims["sub"] != settings.owner_email.casefold():
        raise HTTPException(status_code=401, detail="Invalid session")


def require_same_origin(request: Request) -> None:
    if request.headers.get("origin") != settings.public_origin.rstrip("/"):
        raise HTTPException(status_code=403, detail="Invalid request origin")
