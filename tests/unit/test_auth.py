import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.core.security import access_token, decode_access, token_hash
from app.db.base import utcnow
from app.models import RefreshSession
from app.schemas.auth import Signup
from app.services import auth


def test_signup_login_rotation_and_reuse(db):
    first = auth.signup(db, Signup(email="hari@example.com", full_name="Hari", password="StrongPassword123"))
    assert uuid.UUID(decode_access(first.access_token))
    stored = db.scalar(select(RefreshSession))
    assert stored.token_hash == token_hash(first.refresh_token)
    assert stored.token_hash != first.refresh_token
    second = auth.refresh(db, first.refresh_token)
    assert second.refresh_token != first.refresh_token
    with pytest.raises(AppError, match="reused"):
        auth.refresh(db, first.refresh_token)
    with pytest.raises(AppError):
        auth.refresh(db, second.refresh_token)
    assert auth.login(db, "HARI@example.com", "StrongPassword123").access_token


def test_duplicate_signup(db):
    data = Signup(email="hari@example.com", full_name="Hari", password="StrongPassword123")
    auth.signup(db, data)
    with pytest.raises(AppError) as error:
        auth.signup(db, data)
    assert error.value.status == 409


@pytest.mark.parametrize("email,password", [("missing@example.com", "wrong"), ("customer@example.com", "wrong")])
def test_bad_login(db, catalog, email, password):
    with pytest.raises(AppError) as error:
        auth.login(db, email, password)
    assert error.value.status == 401


def test_disabled_account(db, catalog):
    catalog["user"].is_active = False
    db.commit()
    with pytest.raises(AppError):
        auth.login(db, catalog["user"].email, "StrongPassword123")


def test_expired_refresh_and_logout(db, catalog):
    pair = auth.login(db, "customer@example.com", "StrongPassword123")
    session = db.scalar(select(RefreshSession))
    session.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(AppError):
        auth.refresh(db, pair.refresh_token)
    db.rollback()
    pair = auth.login(db, "customer@example.com", "StrongPassword123")
    auth.logout(db, pair.refresh_token)
    with pytest.raises(AppError):
        auth.refresh(db, pair.refresh_token)
    auth.logout(db, "unrecognized-token")


@pytest.mark.parametrize("token", ["garbage", "", "a.b.c"])
def test_invalid_access(token):
    with pytest.raises(AppError):
        decode_access(token)


def test_access_round_trip():
    identifier = str(uuid.uuid4())
    assert decode_access(access_token(identifier)) == identifier


def test_unknown_refresh(db):
    with pytest.raises(AppError):
        auth.refresh(db, "unrecognized-token")
