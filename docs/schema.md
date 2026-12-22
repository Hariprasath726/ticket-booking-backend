# Database schema

All primary keys are UUIDs. Mutable tables have `created_at` and `updated_at`. Timestamps are timezone-aware. Monetary fields contain integer paise. Foreign keys preserve history and do not cascade-delete sold inventory or payments.

```mermaid
erDiagram
    VENUES ||--o{ SCREENS : contains
    SCREENS ||--o{ SEATS : defines
    EVENTS ||--o{ SHOWS : schedules
    SCREENS ||--o{ SHOWS : hosts
    SHOWS ||--o{ SHOW_SEATS : offers
    SEATS ||--o{ SHOW_SEATS : supplies
```

```mermaid
erDiagram
    USERS ||--o{ REFRESH_SESSIONS : authenticates
    USERS ||--o{ BOOKINGS : creates
    SHOWS ||--o{ BOOKINGS : receives
    BOOKINGS ||--|{ BOOKING_SEATS : contains
    SHOW_SEATS ||--o{ BOOKING_SEATS : allocation_history
    BOOKINGS ||--o| PAYMENT_ORDERS : requests
    PAYMENT_ORDERS ||--o{ PAYMENTS : attempts
    PAYMENTS ||--o| REFUNDS : full_refund
```

| Table | Principal fields | Invariants / access paths |
|---|---|---|
| users | email, full_name, password_hash, role, is_active | Unique lower(email); constrained role |
| refresh_sessions | user_id, token_hash, family_id, expires_at, revoked_at, replaced_by_id | Unique hash; indexes for user, family, expiry |
| events | kind, title, description, genre, language, duration_minutes, is_active | Positive duration; genre index |
| venues | name, city, address, timezone, is_active | Normalized city index; IANA timezone validation |
| screens | venue_id, name, is_active | Unique venue/name |
| seats | screen_id, row_label, seat_number, category, is_active | Unique screen/row/number; positive number |
| shows | event_id, screen_id, starts_at, ends_at, booking_closes_at, status | Valid time range; screen/start and event/start indexes |
| show_seats | show_id, seat_id, screen_id, price_paise, is_bookable | Unique show/seat; positive price; composite FKs prevent cross-screen inventory |
| bookings | user_id, show_id, status, total_paise, currency, expires_at, confirmed_at, cancelled_at, client_request_id, request_hash | Unique user/request ID; history and pending-expiry indexes |
| booking_seats | booking_id, show_seat_id, show_id, state, price_paise | Composite FKs prevent cross-show claims; unique active claim per inventory row |
| payment_orders | booking_id, provider_order_id, amount_paise, currency, status | Unique booking and provider order |
| payments | payment_order_id, provider_payment_id, amount_paise, currency, status, captured_at | Unique provider payment |
| webhook_events | provider, provider_event_id, event_type, payload, status, received_at, processed_at, last_error | Unique provider/event ID; pending-status index |
| refunds | payment_id, provider_refund_id, amount_paise, reason, status, request_key | One full refund per payment; unique provider ID and request key |
| outbox_events | event_type, aggregate_id, dedupe_key, payload, available_at, attempts, processed_at, last_error | Unique notification intent; delivery scheduling indexes |

The immutable Alembic migration is `0001_initial.py`. Its upgrade creates the complete schema; downgrade removes it in dependency order. Later changes require a new revision rather than editing this snapshot.

The time-limited nature of a hold cannot be implemented with `WHERE expires_at > now()` in a unique index: index membership does not automatically change as time passes. The unique index instead tests allocation state. Expiry changes state transactionally during cleanup or a new acquisition.
