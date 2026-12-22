import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Entity, UTCDateTime


class Event(Entity, Base):
    __tablename__ = "events"
    kind: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(5000), default="")
    genre: Mapped[str] = mapped_column(String(50), index=True)
    language: Mapped[str] = mapped_column(String(50))
    duration_minutes: Mapped[int]
    is_active: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (
        CheckConstraint("kind IN ('MOVIE', 'EVENT')", name="kind"),
        CheckConstraint("duration_minutes > 0", name="duration"),
    )


class Venue(Entity, Base):
    __tablename__ = "venues"
    name: Mapped[str] = mapped_column(String(150))
    city: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(500))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    is_active: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (Index("ix_venues_city_normalized", func.lower(city)),)


class Screen(Entity, Base):
    __tablename__ = "screens"
    venue_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("venues.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint("venue_id", "name"),)


class Seat(Entity, Base):
    __tablename__ = "seats"
    screen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("screens.id"), index=True)
    row_label: Mapped[str] = mapped_column(String(10))
    seat_number: Mapped[int]
    category: Mapped[str] = mapped_column(String(40), default="STANDARD")
    is_active: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (
        UniqueConstraint("screen_id", "row_label", "seat_number"),
        UniqueConstraint("id", "screen_id"),
        CheckConstraint("seat_number > 0", name="number"),
    )


class Show(Entity, Base):
    __tablename__ = "shows"
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"))
    screen_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("screens.id"))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime)
    booking_closes_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(16), default="SCHEDULED")
    __table_args__ = (
        UniqueConstraint("id", "screen_id"),
        CheckConstraint("ends_at > starts_at", name="time_range"),
        CheckConstraint("booking_closes_at <= starts_at", name="booking_deadline"),
        CheckConstraint("status IN ('SCHEDULED', 'CANCELLED', 'COMPLETED')", name="status"),
        Index("ix_shows_screen_start", "screen_id", "starts_at", "id"),
        Index("ix_shows_event_start", "event_id", "starts_at", "id"),
    )


class ShowSeat(Entity, Base):
    __tablename__ = "show_seats"
    show_id: Mapped[uuid.UUID]
    seat_id: Mapped[uuid.UUID]
    screen_id: Mapped[uuid.UUID]
    price_paise: Mapped[int]
    is_bookable: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (
        ForeignKeyConstraint(["show_id", "screen_id"], ["shows.id", "shows.screen_id"]),
        ForeignKeyConstraint(["seat_id", "screen_id"], ["seats.id", "seats.screen_id"]),
        UniqueConstraint("show_id", "seat_id"),
        UniqueConstraint("id", "show_id"),
        CheckConstraint("price_paise > 0", name="price"),
        Index("ix_show_seats_physical", "seat_id", "screen_id"),
    )
