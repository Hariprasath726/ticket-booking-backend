import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Booking, BookingSeat, ShowSeat


def lock_inventory(db: Session, seat_ids: list[uuid.UUID]) -> list[ShowSeat]:
    # Every booking mutation locks inventory first, then the booking record.
    return list(db.scalars(select(ShowSeat).where(ShowSeat.id.in_(seat_ids))
                           .order_by(ShowSeat.id).with_for_update()))


def seat_ids_for_booking(db: Session, booking_id: uuid.UUID) -> list[uuid.UUID]:
    return list(db.scalars(select(BookingSeat.show_seat_id)
                           .where(BookingSeat.booking_id == booking_id)))


def lock_booking(db: Session, booking_id: uuid.UUID) -> Booking:
    lock_inventory(db, seat_ids_for_booking(db, booking_id))
    booking = db.scalar(select(Booking).where(Booking.id == booking_id)
                        .with_for_update().execution_options(populate_existing=True))
    if not booking:
        raise AppError(404, "booking_not_found", "Booking not found")
    return booking
