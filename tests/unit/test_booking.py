import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.errors import AppError
from app.db.base import utcnow
from app.models import Booking, BookingSeat, OutboxEvent
from app.schemas.booking import BookingInput
from app.services import booking


def request(catalog, seats=None):
    return BookingInput(show_id=catalog["show"].id,
                        show_seat_ids=seats or [catalog["inventory"][0].id])


def test_price_history_and_idempotency(db, cache, catalog):
    key = uuid.uuid4()
    first = booking.create_booking(db, cache, catalog["user"].id, request(catalog), key)
    assert first.total_paise == 20000
    assert booking.create_booking(db, cache, catalog["user"].id, request(catalog), key).id == first.id
    with pytest.raises(AppError) as error:
        booking.create_booking(db, cache, catalog["user"].id,
                               request(catalog, [catalog["inventory"][1].id]), key)
    assert error.value.code == "idempotency_conflict"
    assert db.scalar(select(func.count()).select_from(Booking)) == 1


def test_all_or_nothing(db, cache, catalog, reservation):
    data = request(catalog, [catalog["inventory"][0].id, catalog["inventory"][1].id])
    with pytest.raises(AppError):
        booking.create_booking(db, cache, catalog["admin"].id, data, uuid.uuid4())
    db.rollback()
    assert db.scalar(select(func.count()).select_from(BookingSeat)) == 1


@pytest.mark.parametrize("state", ["CANCELLED", "COMPLETED"])
def test_closed_show(db, cache, catalog, state):
    catalog["show"].status = state
    db.commit()
    with pytest.raises(AppError):
        booking.create_booking(db, cache, catalog["user"].id, request(catalog), uuid.uuid4())


def test_invalid_and_blocked_seats(db, cache, catalog):
    with pytest.raises(AppError):
        booking.create_booking(db, cache, catalog["user"].id,
                               request(catalog, [uuid.uuid4()]), uuid.uuid4())
    db.rollback()
    catalog["inventory"][0].is_bookable = False
    db.commit()
    with pytest.raises(AppError):
        booking.create_booking(db, cache, catalog["user"].id, request(catalog), uuid.uuid4())


def test_seat_limit(db, cache, catalog):
    with pytest.raises(AppError) as error:
        booking.create_booking(db, cache, catalog["user"].id,
                               request(catalog, [item.id for item in catalog["inventory"]]), uuid.uuid4())
    assert error.value.code == "seat_limit"


def test_cancel_and_rebook(db, cache, catalog, reservation):
    result = booking.cancel_booking(db, cache, reservation.id, catalog["user"].id)
    assert result.status == "CANCELLED"
    assert booking.cancel_booking(db, cache, result.id, catalog["user"].id).id == result.id
    assert booking.create_booking(db, cache, catalog["admin"].id, request(catalog), uuid.uuid4()).id != result.id


def test_expiry_lazy_release_and_cleanup(db, cache, catalog, reservation):
    reservation.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    cache.flushdb()  # Simulate expired Redis keys without waiting seven minutes.
    second = booking.create_booking(db, cache, catalog["admin"].id, request(catalog), uuid.uuid4())
    assert booking.expire_booking(db, cache, reservation.id)
    assert not booking.expire_booking(db, cache, reservation.id)
    assert db.get(Booking, second.id).status == "PENDING_PAYMENT"


def test_unexpired_cleanup_is_noop(db, cache, reservation):
    assert not booking.expire_booking(db, cache, reservation.id)


def test_ownership_and_missing_booking(db, cache, catalog, reservation):
    with pytest.raises(AppError) as error:
        booking.cancel_booking(db, cache, reservation.id, catalog["admin"].id)
    assert error.value.status == 404
    with pytest.raises(AppError):
        booking.owned(db, uuid.uuid4(), catalog["user"].id)


def test_cancel_after_deadline(db, cache, catalog, reservation):
    catalog["show"].booking_closes_at = utcnow() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(AppError):
        booking.cancel_booking(db, cache, reservation.id, catalog["user"].id)


def test_cancel_show_releases_all(db, cache, catalog, reservation):
    show = booking.cancel_show(db, cache, catalog["show"].id)
    assert show.status == "CANCELLED"
    db.refresh(reservation)
    assert reservation.status == "CANCELLED"
    assert db.scalar(select(BookingSeat)).state == "RELEASED"


def test_confirmation_outbox_deduplication(db, catalog, reservation):
    booking.enqueue_confirmation(db, reservation)
    db.flush()
    booking.enqueue_confirmation(db, reservation)
    db.commit()
    assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1


def test_redis_failure_rolls_back_booking(db, cache, catalog, monkeypatch):
    def fail(*args):
        raise AppError(503, "locks_unavailable", "Unavailable")

    monkeypatch.setattr(booking, "acquire_seats", fail)
    with pytest.raises(AppError):
        booking.create_booking(db, cache, catalog["user"].id, request(catalog), uuid.uuid4())
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Booking)) == 0
