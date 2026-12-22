"""Initial catalog, auth, inventory, payments, and durable work tables.

This migration is an immutable schema snapshot. It does not import live application models.
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def entity_columns() -> list[sa.Column]:
    return [sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def column(name: str, type_, *, nullable: bool = False, target: str | None = None):
    args = [sa.ForeignKey(target)] if target else []
    return sa.Column(name, type_, *args, nullable=nullable)


def upgrade() -> None:
    op.create_table("users", *entity_columns(),
        column("email", sa.String(320)), column("full_name", sa.String(120)),
        column("password_hash", sa.String(255)), column("role", sa.String(16)),
        column("is_active", sa.Boolean()),
        sa.CheckConstraint("role IN ('CUSTOMER', 'ADMIN')", name="role"))
    op.create_index("uq_users_email", "users", [sa.text("lower(email)")], unique=True)
    op.create_table("refresh_sessions", *entity_columns(),
        column("user_id", sa.Uuid(), target="users.id"), column("token_hash", sa.String(64)),
        column("family_id", sa.Uuid()), column("expires_at", sa.DateTime(timezone=True)),
        column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        column("replaced_by_id", sa.Uuid(), nullable=True, target="refresh_sessions.id"),
        sa.UniqueConstraint("token_hash"))
    for field in ("user_id", "family_id", "expires_at"):
        op.create_index(f"ix_refresh_sessions_{field}", "refresh_sessions", [field])
    op.create_table("events", *entity_columns(),
        column("kind", sa.String(10)), column("title", sa.String(200)),
        column("description", sa.String(5000)), column("genre", sa.String(50)),
        column("language", sa.String(50)), column("duration_minutes", sa.Integer()),
        column("is_active", sa.Boolean()),
        sa.CheckConstraint("kind IN ('MOVIE', 'EVENT')", name="kind"),
        sa.CheckConstraint("duration_minutes > 0", name="duration"))
    op.create_index("ix_events_genre", "events", ["genre"])
    op.create_table("venues", *entity_columns(),
        column("name", sa.String(150)), column("city", sa.String(100)),
        column("address", sa.String(500)), column("timezone", sa.String(64)),
        column("is_active", sa.Boolean()))
    op.create_index("ix_venues_city_normalized", "venues", [sa.text("lower(city)")])
    op.create_table("screens", *entity_columns(),
        column("venue_id", sa.Uuid(), target="venues.id"), column("name", sa.String(100)),
        column("is_active", sa.Boolean()), sa.UniqueConstraint("venue_id", "name"))
    op.create_index("ix_screens_venue_id", "screens", ["venue_id"])
    op.create_table("seats", *entity_columns(),
        column("screen_id", sa.Uuid(), target="screens.id"), column("row_label", sa.String(10)),
        column("seat_number", sa.Integer()), column("category", sa.String(40)),
        column("is_active", sa.Boolean()), sa.UniqueConstraint("screen_id", "row_label", "seat_number"),
        sa.UniqueConstraint("id", "screen_id"), sa.CheckConstraint("seat_number > 0", name="number"))
    op.create_index("ix_seats_screen_id", "seats", ["screen_id"])
    op.create_table("shows", *entity_columns(),
        column("event_id", sa.Uuid(), target="events.id"),
        column("screen_id", sa.Uuid(), target="screens.id"),
        column("starts_at", sa.DateTime(timezone=True)), column("ends_at", sa.DateTime(timezone=True)),
        column("booking_closes_at", sa.DateTime(timezone=True)), column("status", sa.String(16)),
        sa.UniqueConstraint("id", "screen_id"),
        sa.CheckConstraint("ends_at > starts_at", name="time_range"),
        sa.CheckConstraint("booking_closes_at <= starts_at", name="booking_deadline"),
        sa.CheckConstraint("status IN ('SCHEDULED', 'CANCELLED', 'COMPLETED')", name="status"))
    op.create_index("ix_shows_screen_start", "shows", ["screen_id", "starts_at", "id"])
    op.create_index("ix_shows_event_start", "shows", ["event_id", "starts_at", "id"])
    op.create_table("show_seats", *entity_columns(),
        column("show_id", sa.Uuid()), column("seat_id", sa.Uuid()), column("screen_id", sa.Uuid()),
        column("price_paise", sa.Integer()), column("is_bookable", sa.Boolean()),
        sa.ForeignKeyConstraint(["show_id", "screen_id"], ["shows.id", "shows.screen_id"]),
        sa.ForeignKeyConstraint(["seat_id", "screen_id"], ["seats.id", "seats.screen_id"]),
        sa.UniqueConstraint("show_id", "seat_id"), sa.UniqueConstraint("id", "show_id"),
        sa.CheckConstraint("price_paise > 0", name="price"))
    op.create_index("ix_show_seats_physical", "show_seats", ["seat_id", "screen_id"])
    op.create_table("bookings", *entity_columns(),
        column("user_id", sa.Uuid(), target="users.id"), column("show_id", sa.Uuid(), target="shows.id"),
        column("status", sa.String(20)), column("total_paise", sa.Integer()),
        column("currency", sa.String(3)), column("expires_at", sa.DateTime(timezone=True)),
        column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        column("client_request_id", sa.Uuid()), column("request_hash", sa.String(64)),
        sa.UniqueConstraint("user_id", "client_request_id"), sa.UniqueConstraint("id", "show_id"),
        sa.CheckConstraint("status IN ('PENDING_PAYMENT','CONFIRMED','CANCELLED','EXPIRED')", name="status"),
        sa.CheckConstraint("total_paise > 0", name="total"),
        sa.CheckConstraint("currency = 'INR'", name="currency"))
    op.create_index("ix_bookings_show_id", "bookings", ["show_id"])
    op.create_index("ix_bookings_history", "bookings", ["user_id", "created_at", "id"])
    op.create_index("ix_bookings_pending_expiry", "bookings", ["expires_at"],
                    postgresql_where=sa.text("status = 'PENDING_PAYMENT'"),
                    sqlite_where=sa.text("status = 'PENDING_PAYMENT'"))
    op.create_table("booking_seats", *entity_columns(),
        column("booking_id", sa.Uuid()), column("show_seat_id", sa.Uuid()), column("show_id", sa.Uuid()),
        column("state", sa.String(12)), column("price_paise", sa.Integer()),
        sa.ForeignKeyConstraint(["booking_id", "show_id"], ["bookings.id", "bookings.show_id"]),
        sa.ForeignKeyConstraint(["show_seat_id", "show_id"], ["show_seats.id", "show_seats.show_id"]),
        sa.UniqueConstraint("booking_id", "show_seat_id"),
        sa.CheckConstraint("state IN ('HELD','CONFIRMED','RELEASED')", name="state"),
        sa.CheckConstraint("price_paise > 0", name="price"))
    op.create_index("ix_booking_seats_booking", "booking_seats", ["booking_id", "show_id"])
    op.create_index("uq_show_seat_active_allocation", "booking_seats", ["show_seat_id"], unique=True,
                    postgresql_where=sa.text("state IN ('HELD', 'CONFIRMED')"),
                    sqlite_where=sa.text("state IN ('HELD', 'CONFIRMED')"))
    op.create_table("payment_orders", *entity_columns(),
        column("booking_id", sa.Uuid(), target="bookings.id"),
        column("provider_order_id", sa.String(80), nullable=True), column("amount_paise", sa.Integer()),
        column("currency", sa.String(3)), column("status", sa.String(20)),
        sa.UniqueConstraint("booking_id"), sa.UniqueConstraint("provider_order_id"),
        sa.CheckConstraint("amount_paise > 0", name="amount"),
        sa.CheckConstraint("status IN ('CREATING','CREATED','PAID','UNKNOWN')", name="status"))
    op.create_table("payments", *entity_columns(),
        column("payment_order_id", sa.Uuid(), target="payment_orders.id"),
        column("provider_payment_id", sa.String(80)), column("amount_paise", sa.Integer()),
        column("currency", sa.String(3)), column("status", sa.String(20)),
        column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("provider_payment_id"), sa.CheckConstraint("amount_paise > 0", name="amount"),
        sa.CheckConstraint("status IN ('CAPTURED','FAILED','REFUNDED')", name="status"))
    op.create_index("ix_payments_payment_order_id", "payments", ["payment_order_id"])
    op.create_table("webhook_events", *entity_columns(),
        column("provider", sa.String(20)), column("provider_event_id", sa.String(150)),
        column("event_type", sa.String(80)), column("payload", sa.JSON()), column("status", sa.String(20)),
        column("received_at", sa.DateTime(timezone=True)),
        column("processed_at", sa.DateTime(timezone=True), nullable=True),
        column("last_error", sa.String(250), nullable=True), sa.UniqueConstraint("provider", "provider_event_id"))
    op.create_index("ix_webhook_events_status", "webhook_events", ["status"])
    op.create_table("refunds", *entity_columns(),
        column("payment_id", sa.Uuid(), target="payments.id"),
        column("provider_refund_id", sa.String(80), nullable=True), column("amount_paise", sa.Integer()),
        column("reason", sa.String(100)), column("status", sa.String(20)), column("request_key", sa.String(100)),
        sa.UniqueConstraint("payment_id"), sa.UniqueConstraint("provider_refund_id"), sa.UniqueConstraint("request_key"),
        sa.CheckConstraint("amount_paise > 0", name="amount"),
        sa.CheckConstraint("status IN ('PENDING','PROCESSING','SUBMITTED','PROCESSED','UNKNOWN','FAILED')", name="status"))
    op.create_index("ix_refunds_status", "refunds", ["status"])
    op.create_table("outbox_events", *entity_columns(),
        column("event_type", sa.String(40)), column("aggregate_id", sa.Uuid()), column("dedupe_key", sa.String(150)),
        column("payload", sa.JSON()), column("available_at", sa.DateTime(timezone=True)),
        column("attempts", sa.Integer()), column("processed_at", sa.DateTime(timezone=True), nullable=True),
        column("last_error", sa.String(250), nullable=True), sa.UniqueConstraint("dedupe_key"))
    op.create_index("ix_outbox_events_available_at", "outbox_events", ["available_at"])
    op.create_index("ix_outbox_events_processed_at", "outbox_events", ["processed_at"])


def downgrade() -> None:
    for table in ("outbox_events", "refunds", "webhook_events", "payments", "payment_orders",
                  "booking_seats", "bookings", "show_seats", "shows", "seats", "screens",
                  "venues", "events", "refresh_sessions", "users"):
        op.drop_table(table)
