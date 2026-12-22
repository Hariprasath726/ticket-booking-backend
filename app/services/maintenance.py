import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.integrations.email_client import send_confirmation
from app.integrations.razorpay_client import RazorpayGateway
from app.models import OutboxEvent, Payment, Refund


def deliver_outbox(db: Session, event_id: uuid.UUID) -> bool:
    event = db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update())
    if not event or event.processed_at or event.available_at > utcnow():
        return False
    event.attempts += 1
    try:
        # This locks an outbox record, never seat inventory, during SMTP delivery.
        send_confirmation(event.payload["email"], event.payload["booking_id"])
    except Exception:
        event.last_error = "smtp_delivery_failed"
        event.available_at = utcnow() + timedelta(seconds=min(2 ** min(event.attempts, 10), 900))
        db.commit()
        raise
    event.processed_at = utcnow()
    event.last_error = None
    db.commit()
    return True


def process_refund(db: Session, gateway: RazorpayGateway, refund_id: uuid.UUID) -> None:
    refund = db.scalar(select(Refund).where(Refund.id == refund_id).with_for_update())
    if not refund or refund.status in ("PROCESSED", "UNKNOWN", "FAILED"):
        return
    if refund.status == "PROCESSING" and refund.updated_at > utcnow() - timedelta(minutes=5):
        return
    payment = db.get(Payment, refund.payment_id)
    payment_id, amount, key = payment.provider_payment_id, refund.amount_paise, refund.request_key
    remote_id = refund.provider_refund_id
    refund.status = "PROCESSING"
    db.commit()
    try:
        remote = gateway.fetch_refund(remote_id) if remote_id else gateway.refund(payment_id, amount, key)
    except Exception:
        # Do not blindly resubmit an uncertain refund outside a known provider retention window.
        refund = db.get(Refund, refund_id)
        refund.status = "UNKNOWN"
        db.commit()
        raise
    refund = db.scalar(select(Refund).where(Refund.id == refund_id).with_for_update())
    if remote.get("payment_id") != payment_id or remote.get("amount") != amount:
        refund.status = "UNKNOWN"
        db.commit()
        return
    refund.provider_refund_id = remote["id"]
    refund.status = {"processed": "PROCESSED", "failed": "FAILED"}.get(remote.get("status"), "SUBMITTED")
    if refund.status == "PROCESSED":
        db.get(Payment, refund.payment_id).status = "REFUNDED"
    db.commit()
