import hashlib
import json
import uuid
from datetime import timedelta

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.base import utcnow
from app.integrations.redis_client import acquire_seats, invalidate_catalog, lock_keys, release_seats
from app.models import Booking, BookingSeat, Event, OutboxEvent, Payment, PaymentOrder, Refund, Screen, Show, User, Venue
from app.repositories.bookings import lock_booking, lock_inventory, seat_ids_for_booking
from app.schemas.booking import BookingInput, BookingOutput


def output(db: Session, booking: Booking) -> BookingOutput:
    return BookingOutput(id=booking.id, show_id=booking.show_id, status=booking.status,
                         total_paise=booking.total_paise, currency=booking.currency,
                         expires_at=booking.expires_at, created_at=booking.created_at,
                         show_seat_ids=seat_ids_for_booking(db, booking.id))


def owned(db: Session, booking_id: uuid.UUID, user_id: uuid.UUID) -> Booking:
    booking = db.scalar(select(Booking).where(Booking.id == booking_id, Booking.user_id == user_id))
    if not booking:
        raise AppError(404, "booking_not_found", "Booking not found")
    return booking


def create_booking(db: Session, redis: Redis, user_id: uuid.UUID,
                   data: BookingInput, request_id: uuid.UUID) -> Booking:
    settings = get_settings()
    if len(data.show_seat_ids) > settings.max_seats_per_booking:
        raise AppError(422, "seat_limit", f"Select at most {settings.max_seats_per_booking} seats")
    fingerprint = hashlib.sha256(json.dumps([str(data.show_id), sorted(map(str, data.show_seat_ids))]).encode()).hexdigest()
    # Serializes idempotency requests for one customer, before any seat lock.
    db.scalar(select(User).where(User.id == user_id).with_for_update())
    existing = db.scalar(select(Booking).where(Booking.user_id == user_id, Booking.client_request_id == request_id))
    if existing:
        if existing.request_hash != fingerprint:
            raise AppError(409, "idempotency_conflict", "Idempotency key was used for different seats")
        return existing
    inventory = lock_inventory(db, data.show_seat_ids)
    if len(inventory) != len(data.show_seat_ids) or any(item.show_id != data.show_id for item in inventory):
        raise AppError(422, "invalid_seats", "All seats must belong to the selected show")
    # Lock the show after inventory, also used by cancellation and payment confirmation.
    show = db.scalar(select(Show).where(Show.id == data.show_id).with_for_update())
    now = utcnow()
    if not show or show.status != "SCHEDULED" or show.booking_closes_at <= now:
        raise AppError(409, "booking_closed", "This show is not open for booking")
    screen = db.get(Screen, show.screen_id)
    if (not db.get(Event, show.event_id).is_active or not screen.is_active
            or not db.get(Venue, screen.venue_id).is_active):
        raise AppError(409, "inactive_catalog", "This show is not open for booking")
    if any(not item.is_bookable for item in inventory):
        raise AppError(409, "seat_unavailable", "One or more seats are blocked")
    claims = db.execute(select(BookingSeat, Booking).join(Booking, BookingSeat.booking_id == Booking.id)
                        .where(BookingSeat.show_seat_id.in_(data.show_seat_ids),
                               BookingSeat.state.in_(["HELD", "CONFIRMED"]))).all()
    for claim, booking in claims:
        if claim.state == "CONFIRMED" or booking.expires_at > now:
            raise AppError(409, "seat_unavailable", "One or more seats are unavailable")
        claim.state = "RELEASED"  # Lazy expiry; preserve historical allocations.
    db.flush()  # Release expired unique-index entries before creating new allocations.
    booking = Booking(id=uuid.uuid4(), user_id=user_id, show_id=show.id,
                      total_paise=sum(item.price_paise for item in inventory),
                      expires_at=min(now + timedelta(seconds=settings.seat_hold_seconds), show.booking_closes_at),
                      client_request_id=request_id, request_hash=fingerprint)
    keys = lock_keys(show.id, data.show_seat_ids)
    acquire_seats(redis, keys, str(booking.id), booking.expires_at)
    try:
        db.add(booking)
        db.flush()
        db.add_all([BookingSeat(booking_id=booking.id, show_id=show.id, show_seat_id=item.id,
                                price_paise=item.price_paise) for item in inventory])
        db.commit()
    except Exception:
        db.rollback()
        release_seats(redis, keys, str(booking.id))
        raise
    return booking


def release_allocations(db: Session, booking: Booking) -> list[uuid.UUID]:
    claims = list(db.scalars(select(BookingSeat).where(BookingSeat.booking_id == booking.id)))
    for claim in claims:
        claim.state = "RELEASED"
    return [claim.show_seat_id for claim in claims]


def request_refund(db: Session, payment: Payment, reason: str) -> None:
    if not db.scalar(select(Refund.id).where(Refund.payment_id == payment.id)):
        db.add(Refund(payment_id=payment.id, amount_paise=payment.amount_paise,
                      reason=reason, request_key=f"refund:{payment.id}"))


def cancel_booking(db: Session, redis: Redis, booking_id: uuid.UUID, user_id: uuid.UUID) -> Booking:
    owned(db, booking_id, user_id)
    booking = lock_booking(db, booking_id)
    show = db.get(Show, booking.show_id)
    if booking.status in ("CANCELLED", "EXPIRED"):
        return booking
    if show.booking_closes_at <= utcnow():
        raise AppError(409, "cancellation_closed", "Cancellation deadline has passed")
    booking.status = "CANCELLED"
    booking.cancelled_at = utcnow()
    seats = release_allocations(db, booking)
    payments = db.scalars(select(Payment).join(PaymentOrder).where(
        PaymentOrder.booking_id == booking.id, Payment.status == "CAPTURED"))
    for payment in payments:
        request_refund(db, payment, "customer_cancellation")
    db.commit()
    release_seats(redis, lock_keys(booking.show_id, seats), str(booking.id))
    return booking


def expire_booking(db: Session, redis: Redis, booking_id: uuid.UUID) -> bool:
    booking = lock_booking(db, booking_id)
    if booking.status != "PENDING_PAYMENT" or booking.expires_at > utcnow():
        return False
    booking.status = "EXPIRED"
    seats = release_allocations(db, booking)
    db.commit()
    release_seats(redis, lock_keys(booking.show_id, seats), str(booking.id))
    return True


def enqueue_confirmation(db: Session, booking: Booking) -> None:
    key = f"booking-confirmed:{booking.id}"
    if not db.scalar(select(OutboxEvent.id).where(OutboxEvent.dedupe_key == key)):
        user = db.get(User, booking.user_id)
        db.add(OutboxEvent(event_type="BOOKING_CONFIRMED", aggregate_id=booking.id,
                           dedupe_key=key, payload={"email": user.email, "booking_id": str(booking.id)}))


def cancel_show(db: Session, redis: Redis, show_id: uuid.UUID) -> Show:
    # Lock all show inventory first; no new booking can slip past cancellation.
    from app.models import ShowSeat

    ids = list(db.scalars(select(ShowSeat.id).where(ShowSeat.show_id == show_id)))
    lock_inventory(db, ids)
    show = db.scalar(select(Show).where(Show.id == show_id).with_for_update())
    if not show:
        raise AppError(404, "not_found", "Show not found")
    show.status = "CANCELLED"
    bookings = list(db.scalars(select(Booking).where(Booking.show_id == show_id)
                               .order_by(Booking.id).with_for_update()))
    released = []
    for booking in bookings:
        if booking.status in ("CONFIRMED", "PENDING_PAYMENT"):
            booking.status = "CANCELLED"
            booking.cancelled_at = utcnow()
            released.append((booking, release_allocations(db, booking)))
            for payment in db.scalars(select(Payment).join(PaymentOrder).where(
                    PaymentOrder.booking_id == booking.id, Payment.status == "CAPTURED")):
                request_refund(db, payment, "show_cancellation")
    db.commit()
    for booking, seats in released:
        release_seats(redis, lock_keys(show.id, seats), str(booking.id))
    invalidate_catalog(redis)
    return show
