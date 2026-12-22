import hashlib
import hmac
import json
import uuid

import pytest
from sqlalchemy import func, select

from app.models import Payment, PaymentOrder


def test_health(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_auth_flow(client):
    data = {"email": "new@example.com", "full_name": "New Customer", "password": "StrongPassword123"}
    created = client.post("/api/v1/auth/signup", json=data)
    assert created.status_code == 201
    pair = created.json()
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"})
    assert me.json()["role"] == "CUSTOMER"
    assert "password_hash" not in me.json()
    login = client.post("/api/v1/auth/login", json={"email": data["email"], "password": data["password"]})
    assert login.status_code == 200
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert refreshed.status_code == 200
    assert client.post("/api/v1/auth/logout", json={"refresh_token": refreshed.json()["refresh_token"]}).status_code == 204


@pytest.mark.parametrize("headers,status", [({}, 401), ({"Authorization": "Bearer broken"}, 401)])
def test_authentication_errors(client, headers, status):
    response = client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == status
    assert response.json()["error"]["request_id"]
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_signup_cannot_elevate_privileges(client):
    response = client.post("/api/v1/auth/signup", json={"email": "new@example.com", "full_name": "New",
        "password": "StrongPassword123", "role": "ADMIN"})
    assert response.status_code == 422
    assert "StrongPassword123" not in response.text


def test_customer_cannot_manage_catalog(client, auth_headers):
    response = client.post("/api/v1/admin/venues", headers=auth_headers,
                           json={"name": "Demo", "city": "Chennai", "address": "Demo"})
    assert response.status_code == 403


def test_booking_http_flow(client, catalog, auth_headers):
    payload = {"show_id": str(catalog["show"].id), "show_seat_ids": [str(catalog["inventory"][0].id)]}
    headers = {**auth_headers, "Idempotency-Key": str(uuid.uuid4())}
    created = client.post("/api/v1/bookings", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    identifier = created.json()["id"]
    repeated = client.post("/api/v1/bookings", json=payload, headers=headers)
    assert repeated.json()["id"] == identifier
    assert client.get(f"/api/v1/bookings/{identifier}", headers=auth_headers).json()["total_paise"] == 20000
    assert len(client.get("/api/v1/bookings", headers=auth_headers).json()) == 1
    assert client.post(f"/api/v1/bookings/{identifier}/cancel", headers=auth_headers).json()["status"] == "CANCELLED"


def test_public_search_and_seat_map(client, catalog, reservation):
    response = client.get("/api/v1/shows", params={"city": "CHENNAI", "genre": "Action", "search": "Demo"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    seats = client.get(f"/api/v1/shows/{catalog['show'].id}/seats").json()["seats"]
    assert sum(seat["availability"] == "HELD" for seat in seats) == 1
    assert client.get("/api/v1/shows?page_size=101").status_code == 422


def test_login_rate_limit(client):
    for _ in range(10):
        response = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
        assert response.status_code == 401
    response = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"


def test_webhook_signature_and_duplicate_delivery(client, db, cache, catalog, reservation, payment_settings):
    db.add(PaymentOrder(booking_id=reservation.id, provider_order_id="order_demo", amount_paise=20000,
                        currency="INR", status="CREATED"))
    db.commit()
    payload = {"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": "pay_demo", "order_id": "order_demo", "amount": 20000,
        "currency": "INR", "status": "captured", "email": "private@example.com"}}}}
    raw = json.dumps(payload).encode()
    signature = hmac.new(b"test-webhook-secret", raw, hashlib.sha256).hexdigest()
    headers = {"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": "evt_http", "Content-Type": "application/json"}
    for _ in range(2):
        response = client.post("/api/v1/webhooks/razorpay", content=raw, headers=headers)
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "PROCESSED"
    assert db.scalar(select(func.count()).select_from(Payment)) == 1
    assert client.post("/api/v1/webhooks/razorpay", content=raw + b" ", headers=headers).status_code == 400


def test_checkout_verifies_provider_capture(client, db, gateway, catalog, reservation, auth_headers, payment_settings):
    created = client.post(f"/api/v1/bookings/{reservation.id}/payment-order", headers=auth_headers)
    assert created.status_code == 201, created.text
    signature = hmac.new(b"test-provider-secret", b"order_demo|pay_demo", hashlib.sha256).hexdigest()
    gateway.remote_payment = {"id": "pay_demo", "order_id": "order_demo", "amount": 20000,
                              "currency": "INR", "status": "captured"}
    response = client.post(f"/api/v1/bookings/{reservation.id}/verify-payment", headers=auth_headers, json={
        "razorpay_order_id": "order_demo", "razorpay_payment_id": "pay_demo", "razorpay_signature": signature})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CONFIRMED"


def test_not_found_errors_are_consistent(client):
    assert client.get("/no-such-route").json()["error"]["code"] == "http_error"
