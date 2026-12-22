import uuid
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Entity, UTCDateTime, utcnow


class PaymentOrder(Entity, Base):
    __tablename__ = "payment_orders"
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id"), unique=True)
    provider_order_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    amount_paise: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20), default="CREATING")
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount"),
        CheckConstraint("status IN ('CREATING','CREATED','PAID','UNKNOWN')", name="status"),
    )


class Payment(Entity, Base):
    __tablename__ = "payments"
    payment_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payment_orders.id"), index=True)
    provider_payment_id: Mapped[str] = mapped_column(String(80), unique=True)
    amount_paise: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20))
    captured_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount"),
        CheckConstraint("status IN ('CAPTURED','FAILED','REFUNDED')", name="status"),
    )


class WebhookEvent(Entity, Base):
    __tablename__ = "webhook_events"
    provider: Mapped[str] = mapped_column(String(20), default="RAZORPAY")
    provider_event_id: Mapped[str] = mapped_column(String(150))
    event_type: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(String(250))
    __table_args__ = (UniqueConstraint("provider", "provider_event_id"),)


class Refund(Entity, Base):
    __tablename__ = "refunds"
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"), unique=True)
    provider_refund_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    amount_paise: Mapped[int]
    reason: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    request_key: Mapped[str] = mapped_column(String(100), unique=True)
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount"),
        CheckConstraint("status IN ('PENDING','PROCESSING','SUBMITTED','PROCESSED','UNKNOWN','FAILED')", name="status"),
    )


class OutboxEvent(Entity, Base):
    __tablename__ = "outbox_events"
    event_type: Mapped[str] = mapped_column(String(40))
    aggregate_id: Mapped[uuid.UUID]
    dedupe_key: Mapped[str] = mapped_column(String(150), unique=True)
    payload: Mapped[dict] = mapped_column(JSON)
    available_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    last_error: Mapped[str | None] = mapped_column(String(250))
