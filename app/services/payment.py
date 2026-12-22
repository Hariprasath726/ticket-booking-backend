import uuid

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.base import utcnow
from app.integrations.razorpay_client import RazorpayGateway, verify_signature
from app.integrations.redis_client import lock_keys, release_seats
from app.models import BookingSeat, Payment, PaymentOrder, Show, WebhookEvent
from app.repositories.bookings import lock_booking
from app.schemas.booking import PaymentVerify
from app.services.booking import enqueue_confirmation, owned, release_allocations, request_refund


def create_order(db: Session, gateway: RazorpayGateway, booking_id: uuid.UUID,
                 user_id: uuid.UUID) -> PaymentOrder:
    owned(db, booking_id, user_id)
    booking = lock_booking(db, booking_id)
    if booking.status != "PENDING_PAYMENT" or booking.expires_at <= utcnow():
        raise AppError(409, "booking_not_payable", "Booking has expired or cannot be paid")
    existing = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id))
    if existing:
        if existing.provider_order_id:
            return existing
        raise AppError(409, "order_reconciliation_required", "Order creation is pending or uncertain; contact the administrator")
    settings = get_settings()
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise AppError(503, "payments_unconfigured", "Configure Razorpay test credentials first")
    order = PaymentOrder(booking_id=booking.id, amount_paise=booking.total_paise, currency=booking.currency)
    db.add(order)
    db.commit()  # Never hold inventory locks across the remote HTTP call.
    try:
        remote = gateway.create_order(str(booking.id), order.amount_paise, order.currency)
        if (remote["amount"] != order.amount_paise or remote["currency"] != order.currency
                or not isinstance(remote.get("id"), str)):
            raise AppError(502, "provider_order_mismatch", "Provider order does not match booking")
    except Exception:
        order.status = "UNKNOWN"
        db.commit()  # A timeout may mean the provider created an order successfully.
        raise
    order = db.scalar(select(PaymentOrder).where(PaymentOrder.id == order.id).with_for_update())
    # A reconciler may have attached the order while the HTTP response was in flight.
    if order.provider_order_id and order.provider_order_id != remote["id"]:
        raise AppError(409, "order_conflict", "Provider order requires administrator review")
    order.provider_order_id = remote["id"]
    if order.status != "PAID":
        order.status = "CREATED"
    db.commit()
    return order


def reconcile_order(db: Session, gateway: RazorpayGateway, local_id: uuid.UUID,
                    provider_id: str) -> PaymentOrder:
    order = db.get(PaymentOrder, local_id)
    if not order:
        raise AppError(404, "order_not_found", "Payment order not found")
    expected = (str(order.booking_id), order.amount_paise, order.currency)
    db.rollback()
    remote = gateway.fetch_order(provider_id)
    if (remote.get("receipt"), remote.get("amount"), remote.get("currency")) != expected:
        raise AppError(409, "provider_order_mismatch", "Receipt, amount or currency does not match")
    order = db.scalar(select(PaymentOrder).where(PaymentOrder.id == local_id).with_for_update())
    if order.provider_order_id and order.provider_order_id != provider_id:
        raise AppError(409, "order_conflict", "A different provider order is already attached")
    order.provider_order_id = provider_id
    if order.status != "PAID":
        order.status = "CREATED"
    db.commit()
    return order


def apply_captured_payment(db: Session, redis: Redis, entity: dict,
                           webhook_id: uuid.UUID | None = None):
    order = db.scalar(select(PaymentOrder).where(PaymentOrder.provider_order_id == entity.get("order_id")))
    if not order:
        raise AppError(409, "order_not_ready", "Payment order has not been reconciled yet")
    booking = lock_booking(db, order.booking_id)
    order = db.scalar(select(PaymentOrder).where(PaymentOrder.id == order.id)
                      .with_for_update().execution_options(populate_existing=True))
    event = None
    if webhook_id:
        event = db.scalar(select(WebhookEvent).where(WebhookEvent.id == webhook_id)
                          .with_for_update().execution_options(populate_existing=True))
        if event.status == "PROCESSED":
            return booking
    if (entity.get("status") != "captured" or entity.get("amount") != order.amount_paise
            or entity.get("currency") != order.currency or not entity.get("id")):
        raise AppError(422, "payment_mismatch", "Captured payment, amount and currency must match")
    payment = db.scalar(select(Payment).where(Payment.provider_payment_id == entity["id"]))
    if payment and payment.payment_order_id != order.id:
        raise AppError(409, "payment_order_conflict", "Payment belongs to another order")
    new_payment = payment is None
    if new_payment:
        payment = Payment(payment_order_id=order.id, provider_payment_id=entity["id"],
                          amount_paise=entity["amount"], currency=entity["currency"],
                          status="CAPTURED", captured_at=utcnow())
        db.add(payment)
        db.flush()
    claims = list(db.scalars(select(BookingSeat).where(BookingSeat.booking_id == booking.id)))
    show = db.get(Show, booking.show_id)
    now = utcnow()
    if (booking.status == "PENDING_PAYMENT" and booking.expires_at > now
            and show.status == "SCHEDULED" and show.booking_closes_at > now
            and claims and all(claim.state == "HELD" for claim in claims)):
        booking.status = "CONFIRMED"
        booking.confirmed_at = now
        for claim in claims:
            claim.state = "CONFIRMED"
        enqueue_confirmation(db, booking)
    elif booking.status != "CONFIRMED":
        if booking.status == "PENDING_PAYMENT":
            booking.status = "EXPIRED"
            release_allocations(db, booking)
        request_refund(db, payment, "late_or_cancelled_booking")
    elif new_payment:
        # A second distinct captured payment must never produce a second booking/email.
        previous = db.scalar(select(Payment.id).where(Payment.payment_order_id == order.id,
                                                     Payment.id != payment.id, Payment.status == "CAPTURED"))
        if previous:
            request_refund(db, payment, "duplicate_capture")
    order.status = "PAID"
    if event:
        event.status = "PROCESSED"
        event.processed_at = now
        event.last_error = None
    db.commit()
    release_seats(redis, lock_keys(booking.show_id, [c.show_seat_id for c in claims]), str(booking.id))
    return booking


def verify_checkout(db: Session, redis: Redis, gateway: RazorpayGateway,
                    booking_id: uuid.UUID, user_id: uuid.UUID, data: PaymentVerify):
    booking = owned(db, booking_id, user_id)
    order = db.scalar(select(PaymentOrder).where(PaymentOrder.booking_id == booking.id))
    if not order or order.provider_order_id != data.razorpay_order_id:
        raise AppError(400, "invalid_order", "Order does not match booking")
    message = f"{order.provider_order_id}|{data.razorpay_payment_id}".encode()
    if not verify_signature(message, data.razorpay_signature, get_settings().razorpay_key_secret):
        raise AppError(400, "invalid_signature", "Invalid checkout signature")
    expected_order = order.provider_order_id
    db.rollback()
    remote = gateway.fetch_payment(data.razorpay_payment_id)
    if remote.get("id") != data.razorpay_payment_id or remote.get("order_id") != expected_order:
        raise AppError(400, "invalid_payment", "Payment does not match checkout")
    return apply_captured_payment(db, redis, remote)


def process_webhook(db: Session, redis: Redis, event_id: uuid.UUID) -> str:
    event = db.get(WebhookEvent, event_id)
    if event.status == "PROCESSED":
        return "PROCESSED"
    if event.event_type != "payment.captured":
        event.status = "PROCESSED"
        event.processed_at = utcnow()
        db.commit()
        return "IGNORED"
    try:
        apply_captured_payment(db, redis, event.payload, event.id)
        return "PROCESSED"
    except AppError as exc:
        db.rollback()
        event = db.get(WebhookEvent, event_id)
        event.last_error = exc.code
        # Unknown orders may simply be waiting for provider order reconciliation.
        if exc.code != "order_not_ready":
            event.status = "REJECTED"
        db.commit()
        return event.status
