# Eight-phase learning guide

All implementation source is included in this folder. Work through these phases in order; run each phase's tests before changing the next one. Do not list the project as deployed or claim concurrency/coverage results on a resume until you have measured them.

| Phase | Read the code | Why it matters | Verify | Interview questions |
|---|---|---|---|---|
| 1. Setup and schema | `app/core/config.py`, `app/db/`, `app/models/`, `alembic/` | Validation and constraints make invalid data difficult to persist | Migration upgrade/check; constraint tests | Physical seats vs inventory? Composite FK? Why integer money? |
| 2. Authentication | `core/security.py`, `services/auth.py`, auth router | Separate authentication, authorization, password storage and refresh revocation | Auth unit tests and API auth flow | Why hash passwords? Why rotate refresh tokens? Can JWTs be revoked? |
| 3. Catalog and public API | Catalog schemas/repository/service; admin and shows routers | Model movie/event reuse, immutable layouts, timezone-aware search and bounded pagination | Catalog tests and public API tests | Why archive? How do you avoid overlapping shows? Offset vs cursor pagination? |
| 4. Booking transactions | `repositories/bookings.py`, `services/booking.py` | A read-then-write check is unsafe without transactional protection | Constraint tests and real PostgreSQL concurrency tests | What does FOR UPDATE lock? Why lock existing rows? What causes deadlock? |
| 5. Redis holds | `integrations/redis_client.py` | Atomic multi-seat acquisition, expiry, owner tokens and outage policy | Redis unit tests, TTL assertion, contention with/without Redis | Why is Redis insufficient for uniqueness? Why use Lua? What if Redis restarts? |
| 6. Payments | Payment schemas/models/service, gateway, webhook router | External APIs cannot share a database transaction; retries require reconciliation | Captured-payment, duplicate-event, late-capture and HTTP signature tests | Idempotency vs locking? Can webhooks arrive twice? Why verify amount/currency? |
| 7. Background jobs | `services/maintenance.py`, `tasks/`, email integration | An outbox closes the commit-to-task-publication gap | Mail retry/refund tests; inspect Mailpit during manual demo | Why Celery? What if SMTP succeeds then the worker crashes? At least once vs exactly once? |
| 8. Delivery and operations | Dockerfile, Compose, CI, README, deployment guide | A project must be reproducible and verifiable, not only runnable in an editor | Full disposable test stack, CI and smoke demo | Liveness vs readiness? Why a non-root container? What must be backed up? |

## A short interview explanation

"I built an assigned-seat booking API using FastAPI and PostgreSQL. Reservations use row locks and a partial unique index so two users cannot hold or confirm the same show seat. Redis supplies seven-minute holds and rate limits, while the database remains authoritative. Payment fulfillment is idempotent across retries and duplicate webhooks. Confirmation emails use a database outbox and Celery so a committed booking does not lose its notification intent."

Follow that explanation with your own observed test results, deployment URL if you have one, and the limitations you can explain. Avoid claiming a throughput number you have not load-tested.

## Suggested exercises after the baseline passes

1. Add category-specific show pricing with snapshots and a test proving old booking prices stay unchanged.
2. Add cursor pagination and explain its behavior when shows are inserted between pages.
3. Add a provider-backed email adapter and discuss its idempotency guarantees.
4. Measure booking latency while twenty users request different seats in one show. Decide whether the show-row lock is worth optimizing.
