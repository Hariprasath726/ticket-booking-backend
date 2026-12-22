from fastapi import APIRouter, Request, Response

from app.api.dependencies import Cache, Customer, Db
from app.core.config import get_settings
from app.integrations.redis_client import rate_limit
from app.schemas.auth import Login, RefreshInput, Signup, TokenPair
from app.services import auth as service

router = APIRouter(prefix="/auth", tags=["Authentication"])


def limit_auth(request: Request, cache: Cache, email: str | None = None) -> None:
    address = request.client.host if request.client else "unknown"
    limit = get_settings().login_rate_limit
    rate_limit(cache, "auth-ip", address, limit)
    if email:
        rate_limit(cache, "auth-email", email.strip().lower(), limit)


@router.post("/signup", response_model=TokenPair, status_code=201)
def signup(data: Signup, request: Request, db: Db, cache: Cache):
    limit_auth(request, cache, str(data.email))
    return service.signup(db, data)


@router.post("/login", response_model=TokenPair)
def login(data: Login, request: Request, db: Db, cache: Cache):
    limit_auth(request, cache, str(data.email))
    return service.login(db, str(data.email), data.password)


@router.post("/refresh", response_model=TokenPair)
def refresh(data: RefreshInput, request: Request, db: Db, cache: Cache):
    limit_auth(request, cache)
    return service.refresh(db, data.refresh_token)


@router.post("/logout", status_code=204)
def logout(data: RefreshInput, db: Db):
    service.logout(db, data.refresh_token)
    return Response(status_code=204)


@router.get("/me")
def me(user: Customer):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}
