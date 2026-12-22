import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import access_token, hash_password, new_refresh_token, token_hash, validate_refresh_token, verify_password
from app.db.base import utcnow
from app.models import RefreshSession, User
from app.repositories.users import by_email
from app.schemas.auth import Signup, TokenPair

# Avoid skipping the expensive password check for unknown email addresses.
DUMMY_PASSWORD_HASH = hash_password("dummy-password-for-timing-only")


def issue_pair(db: Session, user: User, family_id: uuid.UUID | None = None) -> tuple[TokenPair, RefreshSession]:
    raw = new_refresh_token()
    session = RefreshSession(user_id=user.id, token_hash=token_hash(raw),
                             family_id=family_id or uuid.uuid4(),
                             expires_at=utcnow() + timedelta(days=get_settings().refresh_token_days))
    db.add(session)
    db.flush()
    return TokenPair(access_token=access_token(str(user.id)), refresh_token=raw), session


def signup(db: Session, data: Signup) -> TokenPair:
    user = User(email=str(data.email).lower(), full_name=data.full_name,
                password_hash=hash_password(data.password), role="CUSTOMER")
    db.add(user)
    try:
        db.flush()
        pair, _ = issue_pair(db, user)
        db.commit()
        return pair
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "email_exists", "An account with this email already exists") from exc


def login(db: Session, email: str, password: str) -> TokenPair:
    user = by_email(db, email)
    valid = verify_password(password, user.password_hash if user else DUMMY_PASSWORD_HASH)
    if not user or not valid or not user.is_active:
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    pair, _ = issue_pair(db, user)
    db.commit()
    return pair


def refresh(db: Session, raw_token: str) -> TokenPair:
    validate_refresh_token(raw_token)
    session = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == token_hash(raw_token)))
    if not session:
        raise AppError(401, "invalid_refresh", "Invalid refresh token")
    # Lock the user first: refresh rotation and family revocation share the same order.
    user = db.scalar(select(User).where(User.id == session.user_id).with_for_update())
    db.refresh(session, with_for_update=True)
    if session.revoked_at:
        db.execute(update(RefreshSession).where(RefreshSession.family_id == session.family_id)
                   .values(revoked_at=utcnow()))
        db.commit()  # Persist reuse revocation even though the response is an error.
        raise AppError(401, "refresh_reused", "Refresh token reused; sign in again")
    if session.expires_at <= utcnow() or not user or not user.is_active:
        raise AppError(401, "invalid_refresh", "Expired or invalid refresh token")
    pair, replacement = issue_pair(db, user, session.family_id)
    session.revoked_at = utcnow()
    session.replaced_by_id = replacement.id
    db.commit()
    return pair


def logout(db: Session, raw_token: str) -> None:
    session = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == token_hash(raw_token)))
    if session:
        db.scalar(select(User).where(User.id == session.user_id).with_for_update())
        db.execute(update(RefreshSession).where(RefreshSession.family_id == session.family_id)
                   .values(revoked_at=utcnow()))
        db.commit()
