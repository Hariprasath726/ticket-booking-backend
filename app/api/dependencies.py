import uuid
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis import Redis
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import decode_access
from app.db.session import get_db
from app.integrations.razorpay_client import RazorpayGateway, get_gateway
from app.integrations.redis_client import get_redis
from app.models import User

Db = Annotated[Session, Depends(get_db)]
Cache = Annotated[Redis, Depends(get_redis)]
Gateway = Annotated[RazorpayGateway, Depends(get_gateway)]
bearer = HTTPBearer(auto_error=False)


def current_user(db: Db, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> User:
    if not credentials:
        raise AppError(401, "authentication_required", "Sign in to continue")
    try:
        identifier = uuid.UUID(decode_access(credentials.credentials))
    except ValueError as exc:
        raise AppError(401, "invalid_token", "Invalid access token") from exc
    user = db.get(User, identifier)
    if not user or not user.is_active:
        raise AppError(401, "invalid_token", "Account is inactive or missing")
    return user


Customer = Annotated[User, Depends(current_user)]


def admin_user(user: Customer) -> User:
    if user.role != "ADMIN":
        raise AppError(403, "admin_required", "Administrator role required")
    return user


Admin = Annotated[User, Depends(admin_user)]
