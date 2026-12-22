import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.errors import AppError
from app.db.base import utcnow
from app.models import BookingSeat, OutboxEvent, Payment, PaymentOrder, Refund, WebhookEvent
from app.repositories.payments import receive_event
from app.services import payment
from app.services.booking import cancel_booking


def remote(order_id="order_demo", payment_id="pay_demo", **overrides):
    return {"id": payment_id, "order_id": order_id, "amount": 20000,
            "currency": "INR", "status": "captured", **overrides}


@pytest.fixture
def order(db, reservation):
    order = PaymentOrder(booking_id=reservation.id, provider_order_id="order_demo",
                         amount_paise=20000, currency="INR", status="CREATED")
    db.add(order)
    db.commit()
    return order


def test_capture_confirms_once(db, cache, reservation, order):
    first = payment.apply_captured_payment(db, cache, remote())
    second = payment.apply_captured_payment(db, cache, remote())
    assert first.id == second.id == reservation.id
    assert second.status == "CONFIRMED"
    assert db.scalar(select(BookingSeat)).state == "CONFIRMED"
    assert db.scalar(select(func.count()).select_from(Payment)) == 1
    assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1


def test_distinct_duplicate_capture_is_refunded(db, cache, reservation, order):
    payment.apply_captured_payment(db, cache, remote())
    payment.apply_captured_payment(db, cache, remote(payment_id="pay_second"))
    assert db.scalar(select(Refund)).reason == "duplicate_capture"
    assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1


@pytest.mark.parametrize("overrides", [{"amount": 1}, {"currency": "USD"}, {"status": "authorized"}, {"id": None}])
def test_bad_capture_rejected(db, cache, reservation, order, overrides):
    with pytest.raises(AppError):
        payment.apply_captured_payment(db, cache, remote(**overrides))
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Payment)) == 0


def test_late_capture_does_not_take_new_owner_seat(db, cache, catalog, reservation, order):
    from app.schemas.booking import BookingInput
    from app.services.booking import create_booking

    reservation.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    cache.flushdb()
    replacement = create_booking(db, cache, catalog["admin"].id,
        BookingInput(show_id=reservation.show_id, show_seat_ids=[catalog["inventory"][0].id]), uuid.uuid4())
    result = payment.apply_captured_payment(db, cache, remote())
    assert result.status == "EXPIRED"
    assert db.scalar(select(Refund)).reason == "late_or_cancelled_booking"
    assert db.scalar(select(BookingSeat).where(BookingSeat.booking_id == replacement.id)).state == "HELD"


def test_cancelled_capture_and_paid_cancellation(db, cache, catalog, reservation, order):
    payment.apply_captured_payment(db, cache, remote())
    result = cancel_booking(db, cache, reservation.id, catalog["user"].id)
    assert result.status == "CANCELLED"
    assert db.scalar(select(Refund)).reason == "customer_cancellation"
    payment.apply_captured_payment(db, cache, remote())
    assert db.scalar(select(func.count()).select_from(Refund)) == 1


def test_webhook_deduplication(db, cache, reservation, order):
    event = receive_event(db, "evt_one", "payment.captured", remote())
    assert receive_event(db, "evt_one", "payment.captured", remote()).id == event.id
    assert payment.process_webhook(db, cache, event.id) == "PROCESSED"
    assert payment.process_webhook(db, cache, event.id) == "PROCESSED"
    assert db.scalar(select(func.count()).select_from(WebhookEvent)) == 1


def test_different_event_same_payment(db, cache, reservation, order):
    for event_id in ("evt_one", "evt_two"):
        event = receive_event(db, event_id, "payment.captured", remote())
        payment.process_webhook(db, cache, event.id)
    assert db.scalar(select(func.count()).select_from(Payment)) == 1
    assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1


def test_unknown_order_can_be_retried(db, cache):
    event = receive_event(db, "evt_unknown", "payment.captured", remote())
    assert payment.process_webhook(db, cache, event.id) == "PENDING"
    assert event.last_error == "order_not_ready"


def test_wrong_payment_rejected_and_other_events_ignored(db, cache, reservation, order):
    event = receive_event(db, "evt_bad", "payment.captured", remote(amount=1))
    assert payment.process_webhook(db, cache, event.id) == "REJECTED"
    ignored = receive_event(db, "evt_authorized", "payment.authorized", {})
    assert payment.process_webhook(db, cache, ignored.id) == "IGNORED"


def test_create_order_reuses_provider_order(db, gateway, catalog, reservation, payment_settings):
    first = payment.create_order(db, gateway, reservation.id, catalog["user"].id)
    assert payment.create_order(db, gateway, reservation.id, catalog["user"].id).id == first.id
    assert gateway.created == 1


def test_uncertain_creation_needs_reconciliation(db, gateway, catalog, reservation, payment_settings):
    gateway.fail = True
    with pytest.raises(OSError):
        payment.create_order(db, gateway, reservation.id, catalog["user"].id)
    local = db.scalar(select(PaymentOrder))
    assert local.status == "UNKNOWN"
    with pytest.raises(AppError) as error:
        payment.create_order(db, gateway, reservation.id, catalog["user"].id)
    assert error.value.code == "order_reconciliation_required"
    gateway.remote_order = {"id": "order_demo", "receipt": str(reservation.id), "amount": 20000, "currency": "INR"}
    assert payment.reconcile_order(db, gateway, local.id, "order_demo").status == "CREATED"


def test_reconcile_wrong_receipt(db, gateway, reservation, order):
    gateway.remote_order = {"id": "order_other", "receipt": "wrong", "amount": 20000, "currency": "INR"}
    with pytest.raises(AppError):
        payment.reconcile_order(db, gateway, order.id, "order_other")


def test_expired_booking_cannot_create_order(db, gateway, catalog, reservation):
    reservation.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(AppError):
        payment.create_order(db, gateway, reservation.id, catalog["user"].id)
