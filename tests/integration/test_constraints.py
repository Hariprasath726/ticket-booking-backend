import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import Booking, BookingSeat, Screen, ShowSeat


def test_database_rejects_second_active_allocation(db, catalog, reservation):
    second = Booking(user_id=catalog["admin"].id, show_id=reservation.show_id,
                      total_paise=20000, currency="INR", expires_at=reservation.expires_at,
                      client_request_id=uuid.uuid4(), request_hash="a" * 64)
    db.add(second)
    db.flush()
    db.add(BookingSeat(booking_id=second.id, show_id=second.show_id,
                       show_seat_id=catalog["inventory"][0].id, price_paise=20000))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert db.scalar(select(BookingSeat)).booking_id == reservation.id


def test_database_rejects_cross_screen_inventory(db, catalog):
    screen = Screen(venue_id=catalog["venue"].id, name="Wrong room")
    db.add(screen)
    db.flush()
    db.add(ShowSeat(show_id=catalog["show"].id, seat_id=catalog["inventory"][0].seat_id,
                    screen_id=screen.id, price_paise=20000))
    with pytest.raises(IntegrityError):
        db.commit()
