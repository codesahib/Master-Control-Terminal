import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Form, HTTPException, Request, Security
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.security import APIKeyHeader

from app.api.routes import router as api_router
from app.core.config import settings
from app.core.access import require_access
from app.core.login_page import login_page
from app.core.owner_auth import (COOKIE_NAME, COOKIE_PATH, SESSION_SECONDS, authenticate_owner,
                                 issue_session, require_owner_session, require_same_origin)
from app.db.session import SessionLocal
from app.services.finance import seed_contribution_limits, seed_reference_data

REQUESTED_WITH = "master-terminal"
api_token_header = APIKeyHeader(name="X-API-Token", auto_error=False)
requested_with_header = APIKeyHeader(name="X-Requested-With", auto_error=False)
access_header = APIKeyHeader(name="Cf-Access-Jwt-Assertion", auto_error=False)


def require_api_client(
    request: Request,
    token: str | None = Security(api_token_header),
    requested_with: str | None = Security(requested_with_header),
    access_assertion: str | None = Security(access_header),
) -> None:
    if settings.auth_mode == "local":
        require_owner_session(request)
        if requested_with != REQUESTED_WITH:
            raise HTTPException(status_code=403, detail="Missing X-Requested-With header")
        return
    if settings.access_required:
        require_access(access_assertion)
        if requested_with != REQUESTED_WITH:
            raise HTTPException(status_code=403, detail="Missing X-Requested-With header")
        return
    # A custom header forces a CORS preflight, which CORS_ORIGINS rejects for other sites.
    if settings.api_token:
        if not token or not secrets.compare_digest(token, settings.api_token):
            raise HTTPException(status_code=401, detail="Missing or invalid X-API-Token header")
        return
    if requested_with != REQUESTED_WITH:
        raise HTTPException(status_code=403, detail=f"Missing X-Requested-With: {REQUESTED_WITH} header")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = SessionLocal()
    try:
        seed_reference_data(db)
        seed_contribution_limits(db)
    finally:
        db.close()
    yield


hosted_auth = settings.access_required or settings.auth_mode == "local"
app = FastAPI(title="Master Terminal API", version="0.1.0", lifespan=lifespan,
              docs_url=None if hosted_auth else "/docs",
              redoc_url=None if hosted_auth else "/redoc",
              openapi_url=None if hosted_auth else "/openapi.json")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-API-Token", "X-Requested-With"],
    expose_headers=["Content-Disposition"],
)
# Added last so it runs first: blocks DNS-rebinding pages (Host: evil.example resolving to 127.0.0.1).
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/internal/access-check", include_in_schema=False)
def access_check(request: Request, assertion: str | None = Security(access_header)):
    if settings.auth_mode == "local":
        require_owner_session(request)
    else:
        require_access(assertion)
    return {"status": "ok"}


@app.get("/internal/auth-required", include_in_schema=False)
def auth_required():
    if settings.auth_mode == "local":
        return RedirectResponse("/login", status_code=302)
    raise HTTPException(status_code=401, detail="Cloudflare Access login required")


@app.get("/login", include_in_schema=False)
def show_login():
    if settings.auth_mode == "local":
        return login_page()
    if settings.access_required:
        return RedirectResponse("/master-control-terminal/", status_code=302)
    raise HTTPException(status_code=404)


@app.post("/login", include_in_schema=False)
def login(request: Request, email: str = Form(max_length=254), password: str = Form(max_length=1024)):
    if settings.auth_mode != "local":
        raise HTTPException(status_code=404)
    require_same_origin(request)
    if not authenticate_owner(email, password):
        return login_page(error=True)
    response = RedirectResponse("/master-control-terminal/", status_code=303)
    response.set_cookie(COOKIE_NAME, issue_session(), max_age=SESSION_SECONDS, path=COOKIE_PATH,
                        secure=True, httponly=True, samesite="lax")
    return response


@app.post("/logout", include_in_schema=False)
def logout(request: Request):
    if settings.auth_mode == "local":
        require_same_origin(request)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, secure=True, httponly=True, samesite="lax")
        return response
    if settings.access_required:
        return RedirectResponse("/cdn-cgi/access/logout", status_code=303)
    raise HTTPException(status_code=404)


app.include_router(api_router, dependencies=[Depends(require_api_client)])
