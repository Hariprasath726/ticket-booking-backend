import hashlib
import hmac
from datetime import timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest
from redis.exceptions import ConnectionError

from app.core.errors import AppError
from app.db.base import utcnow
from app.integrations import redis_client as redis
from app.integrations.email_client import send_confirmation
from app.integrations.razorpay_client import RazorpayGateway, verify_signature


def test_atomic_multiseat_lock_and_owner_checked_release(cache):
    expiry = utcnow() + timedelta(minutes=7)
    redis.acquire_seats(cache, ["seat:1"], "first", expiry)
    with pytest.raises(AppError):
        redis.acquire_seats(cache, ["seat:1", "seat:2"], "second", expiry)
    assert cache.get("seat:2") is None
    redis.release_seats(cache, ["seat:1"], "second")
    assert cache.get("seat:1") == "first"
    redis.release_seats(cache, ["seat:1"], "first")
    assert cache.get("seat:1") is None


def test_lock_ttl(cache):
    redis.acquire_seats(cache, ["seat:ttl"], "owner", utcnow() + timedelta(minutes=7))
    assert 410 <= cache.ttl("seat:ttl") <= 420


def test_rate_limit(cache):
    redis.rate_limit(cache, "login", "identity", 1)
    with pytest.raises(AppError) as error:
        redis.rate_limit(cache, "login", "identity", 1)
    assert error.value.status == 429


def test_cache_and_invalidation(cache):
    assert redis.catalog_version(cache) == "0"
    redis.cache_set(cache, "key", {"items": [1]})
    assert redis.cache_get(cache, "key") == {"items": [1]}
    redis.invalidate_catalog(cache)
    assert redis.catalog_version(cache) == "1"
    cache.set("bad", "invalid json")
    assert redis.cache_get(cache, "bad") is None


def test_redis_outage():
    client = MagicMock()
    client.eval.side_effect = ConnectionError()
    client.get.side_effect = ConnectionError()
    client.setex.side_effect = ConnectionError()
    client.incr.side_effect = ConnectionError()
    with pytest.raises(AppError) as error:
        redis.acquire_seats(client, ["a"], "owner", utcnow())
    assert error.value.status == 503
    with pytest.raises(AppError):
        redis.rate_limit(client, "login", "identity", 1)
    redis.release_seats(client, ["a"], "owner")
    redis.release_seats(client, [], "owner")
    redis.invalidate_catalog(client)
    redis.cache_set(client, "key", {})
    assert redis.cache_get(client, "key") is None
    assert redis.catalog_version(client) is None


def test_signature():
    raw = b'{"amount":20000}'
    signature = hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
    assert verify_signature(raw, signature, "secret")
    assert not verify_signature(raw + b" ", signature, "secret")
    assert not verify_signature(raw, signature, "")


def test_gateway_calls(payment_settings):
    with patch("app.integrations.razorpay_client.httpx.Client") as client:
        request = client.return_value.__enter__.return_value.request
        request.return_value.json.return_value = {"id": "remote"}
        gateway = RazorpayGateway()
        assert gateway.create_order("booking", 20000, "INR")["id"] == "remote"
        gateway.fetch_order("order_demo")
        gateway.fetch_payment("pay_demo")
        gateway.refund("pay_demo", 20000, "same-key")
        assert request.call_args.kwargs["headers"] == {"X-Refund-Idempotency": "same-key"}
        gateway.fetch_refund("rfnd_demo")
        request.side_effect = httpx.ConnectError("offline")
        with pytest.raises(AppError):
            gateway.fetch_order("order_demo")


def test_smtp_delivery(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("SMTP_STARTTLS", "true")
    monkeypatch.setenv("SMTP_USERNAME", "demo")
    monkeypatch.setenv("SMTP_PASSWORD", "not-a-real-password")
    get_settings.cache_clear()
    try:
        with patch("app.integrations.email_client.smtplib.SMTP") as smtp:
            send_confirmation("customer@example.com", "booking-id")
            connection = smtp.return_value.__enter__.return_value
            connection.starttls.assert_called_once()
            connection.login.assert_called_once()
            message = connection.send_message.call_args.args[0]
            assert "booking-id" in message.get_content()
    finally:
        get_settings.cache_clear()
