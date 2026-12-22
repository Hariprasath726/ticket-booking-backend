import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Entity, UTCDateTime


class Booking(Entity, Base):
    __tablename__ = "bookings"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    show_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shows.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING_PAYMENT")
    total_paise: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    client_request_id: Mapped[uuid.UUID]
    request_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (
        UniqueConstraint("user_id", "client_request_id"),
        UniqueConstraint("id", "show_id"),
        CheckConstraint("status IN ('PENDING_PAYMENT','CONFIRMED','CANCELLED','EXPIRED')", name="status"),
        CheckConstraint("total_paise > 0", name="total"),
        CheckConstraint("currency = 'INR'", name="currency"),
        Index("ix_bookings_history", "user_id", "created_at", "id"),
        Index("ix_bookings_pending_expiry", "expires_at", postgresql_where=text("status = 'PENDING_PAYMENT'"), sqlite_where=text("status = 'PENDING_PAYMENT'")),
    )


class BookingSeat(Entity, Base):
    __tablename__ = "booking_seats"
    booking_id: Mapped[uuid.UUID]
    show_seat_id: Mapped[uuid.UUID]
    show_id: Mapped[uuid.UUID]
    state: Mapped[str] = mapped_column(String(12), default="HELD")
    price_paise: Mapped[int]
    __table_args__ = (
        ForeignKeyConstraint(["booking_id", "show_id"], ["bookings.id", "bookings.show_id"]),
        ForeignKeyConstraint(["show_seat_id", "show_id"], ["show_seats.id", "show_seats.show_id"]),
        UniqueConstraint("booking_id", "show_seat_id"),
        CheckConstraint("state IN ('HELD','CONFIRMED','RELEASED')", name="state"),
        CheckConstraint("price_paise > 0", name="price"),
        Index("ix_booking_seats_booking", "booking_id", "show_id"),
        Index("uq_show_seat_active_allocation", "show_seat_id", unique=True, postgresql_where=text("state IN ('HELD', 'CONFIRMED')"), sqlite_where=text("state IN ('HELD', 'CONFIRMED')")),
    )
