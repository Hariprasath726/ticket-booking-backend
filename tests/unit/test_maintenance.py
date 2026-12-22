from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.db.base import utcnow
from app.models import OutboxEvent, Payment, Refund
from app.services.booking import enqueue_confirmation, request_refund
from app.services.maintenance import deliver_outbox, process_refund


def test_email_retry_then_success(db, reservation):
    enqueue_confirmation(db, reservation)
    db.commit()
    event = db.scalar(select(OutboxEvent))
    with patch("app.services.maintenance.send_confirmation", side_effect=OSError("SMTP offline")):
        with pytest.raises(OSError):
            deliver_outbox(db, event.id)
    assert event.attempts == 1
    assert event.processed_at is None
    assert not deliver_outbox(db, event.id)
    event.available_at = utcnow() - timedelta(seconds=1)
    db.commit()
    with patch("app.services.maintenance.send_confirmation") as send:
        assert deliver_outbox(db, event.id)
        assert not deliver_outbox(db, event.id)
        send.assert_called_once()


def make_refund(db, order):
    payment = Payment(payment_order_id=order.id, provider_payment_id="pay_demo", amount_paise=20000,
                      currency="INR", status="CAPTURED", captured_at=utcnow())
    db.add(payment)
    db.flush()
    request_refund(db, payment, "test_cancellation")
    db.commit()
    return db.scalar(select(Refund))


@pytest.fixture
def order(db, reservation):
    from app.models import PaymentOrder

    value = PaymentOrder(booking_id=reservation.id, provider_order_id="order_demo",
                         amount_paise=20000, currency="INR", status="CREATED")
    db.add(value)
    db.commit()
    return value


def test_refund_processed(db, gateway, order):
    refund = make_refund(db, order)
    process_refund(db, gateway, refund.id)
    assert refund.status == "PROCESSED"
    assert db.get(Payment, refund.payment_id).status == "REFUNDED"
    process_refund(db, gateway, refund.id)


def test_refund_uncertainty_stops_automatic_resubmission(db, gateway, order):
    refund = make_refund(db, order)
    gateway.fail = True
    with pytest.raises(OSError):
        process_refund(db, gateway, refund.id)
    assert refund.status == "UNKNOWN"
    process_refund(db, gateway, refund.id)
