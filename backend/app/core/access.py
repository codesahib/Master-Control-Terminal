import re
from functools import lru_cache

import jwt
from fastapi import HTTPException

from app.core.config import settings


@lru_cache(maxsize=4)
def signing_keys(issuer: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{issuer}/cdn-cgi/access/certs", timeout=5)


def require_access(assertion: str | None) -> None:
    issuer = settings.access_team_domain.rstrip("/")
    if not assertion or not settings.access_required:
        raise HTTPException(status_code=401, detail="Cloudflare Access login required")
    if not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com", issuer) or not settings.access_audience or not settings.access_email:
        raise HTTPException(status_code=503, detail="Cloudflare Access is not configured")
    try:
        key = signing_keys(issuer).get_signing_key_from_jwt(assertion)
        claims = jwt.decode(
            assertion, key.key, algorithms=["RS256"], audience=settings.access_audience,
            issuer=issuer, options={"require": ["exp", "iat", "iss", "aud", "email"]},
        )
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid Cloudflare Access assertion") from None
    email = claims["email"]
    if not isinstance(email, str) or email.casefold() != settings.access_email.casefold():
        raise HTTPException(status_code=403, detail="Account is not authorized")
