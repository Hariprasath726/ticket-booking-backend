import hashlib
import secrets
from datetime import timedelta

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.base import utcnow

password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hasher.verify(password, hashed)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_refresh_token() -> str:
    settings = get_settings()
    now = utcnow()
    return jwt.encode({"jti": secrets.token_urlsafe(24), "type": "refresh",
                       "iss": settings.jwt_issuer, "aud": "ticket-refresh", "iat": now,
                       "exp": now + timedelta(days=settings.refresh_token_days)},
                      settings.jwt_secret, algorithm="HS256")


def validate_refresh_token(token: str) -> None:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"],
                             audience="ticket-refresh", issuer=get_settings().jwt_issuer,
                             options={"require": ["jti", "exp", "iat", "iss", "aud"]})
        if payload.get("type") != "refresh":
            raise ValueError("Incorrect token type")
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise AppError(401, "invalid_refresh", "Invalid or expired refresh token") from exc


def access_token(user_id: str) -> str:
    settings = get_settings()
    now = utcnow()
    return jwt.encode({
        "sub": user_id, "type": "access", "iss": settings.jwt_issuer,
        "aud": "ticket-api", "iat": now, "exp": now + timedelta(minutes=settings.access_token_minutes),
    }, settings.jwt_secret, algorithm="HS256")


def decode_access(token: str) -> str:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"],
                             audience="ticket-api", issuer=get_settings().jwt_issuer,
                             options={"require": ["sub", "exp", "iat", "iss", "aud"]})
        if payload.get("type") != "access":
            raise ValueError("Incorrect token type")
        return payload["sub"]
    except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
        raise AppError(401, "invalid_token", "Invalid or expired access token") from exc
