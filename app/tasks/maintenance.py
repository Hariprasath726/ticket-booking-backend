from datetime import timedelta

from sqlalchemy import select

from app.db.base import utcnow
from app.db.session import get_session_factory
from app.integrations.razorpay_client import RazorpayGateway
from app.integrations.redis_client import get_redis
from app.models import Booking, OutboxEvent, Refund, WebhookEvent
from app.services.booking import expire_booking
from app.services.maintenance import process_refund
from app.services.payment import process_webhook
from app.tasks.celery_app import celery_app
from app.tasks.emails import confirmation_email


@celery_app.task(name="tickets.expire")
def expire_reservations() -> None:
    with get_session_factory()() as db:
        ids = list(db.scalars(select(Booking.id).where(Booking.status == "PENDING_PAYMENT",
                                                      Booking.expires_at <= utcnow()).limit(200)))
    for booking_id in ids:
        with get_session_factory()() as db:
            expire_booking(db, get_redis(), booking_id)


@celery_app.task(name="tickets.dispatch")
def dispatch_emails() -> None:
    with get_session_factory()() as db:
        ids = list(db.scalars(select(OutboxEvent.id).where(OutboxEvent.processed_at.is_(None),
                                                         OutboxEvent.available_at <= utcnow()).limit(200)))
    for event_id in ids:
        confirmation_email.delay(str(event_id))


@celery_app.task(name="tickets.webhooks")
def retry_webhooks() -> None:
    with get_session_factory()() as db:
        ids = list(db.scalars(select(WebhookEvent.id).where(WebhookEvent.status == "PENDING")
                              .order_by(WebhookEvent.received_at).limit(200)))
    for event_id in ids:
        with get_session_factory()() as db:
            process_webhook(db, get_redis(), event_id)


@celery_app.task(name="tickets.refunds")
def process_refunds() -> None:
    with get_session_factory()() as db:
        ids = list(db.scalars(select(Refund.id).where(
            (Refund.status.in_(["PENDING", "SUBMITTED"])) |
            ((Refund.status == "PROCESSING") & (Refund.updated_at < utcnow() - timedelta(minutes=5))))
            .limit(100)))
    for refund_id in ids:
        with get_session_factory()() as db:
            process_refund(db, RazorpayGateway(), refund_id)
