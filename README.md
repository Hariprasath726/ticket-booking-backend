# Ticket Booking Backend

A Python backend portfolio project for assigned-seat movies and events, with explicit database transactions, Redis holds, Razorpay **test-mode** payments, and durable background email work.

**Validation status:** [GitHub Actions passed](https://github.com/Hariprasath726/ticket-booking-backend/actions/runs/50985075156) Ruff, Alembic migration and drift checks, and 84 tests including PostgreSQL concurrency, with 96.06% coverage on Python 3.12. The local Windows run passed 82 tests with 2 database concurrency tests skipped. Docker Compose builds and a Razorpay test checkout have not been verified. See [verification](docs/verification.md).

## Stack

- Python 3.11+; Docker and CI use Python 3.12.
- FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL 16.
- Redis 7 for seat holds, fixed-window rate limiting, and listing caches.
- Celery worker and Beat scheduler; Redis broker.
- Razorpay REST API through HTTPX; signed checkout verification and webhooks.
- JWT access and refresh tokens, Argon2id passwords, administrator/customer roles.
- pytest, coverage, Ruff, GitHub Actions, Docker Compose, Mailpit.

## Architecture

```mermaid
flowchart TD
    Client["API client / Swagger"] --> Router["FastAPI routers"]
    Router --> Service["Business services"]
    Service --> Repo["Repositories and ORM queries"]
    Repo --> PG[("PostgreSQL")]
    Service --> Redis[("Redis")]
    Service --> Razorpay["Razorpay test API"]
    Razorpay --> Webhook["Signed webhook endpoint"]
    Webhook --> Service
    Beat["Celery Beat"] --> Worker["Celery workers"]
    Worker --> PG
    Worker --> Redis
    Worker --> SMTP["SMTP / Mailpit"]
```

Routers validate HTTP inputs. Services own business decisions and commits. Repositories contain reusable database reads and locks; straightforward catalog ORM writes stay in the catalog service. Models enforce invariants. Integrations isolate network calls. Background tasks call independently testable services.

This is one application with separate worker processes. It does not need microservices to demonstrate concurrency or reliable payments.

## Quick start on Windows

Install Docker Desktop with Linux containers. Docker supplies the correct Python runtime; your host Python can be older if it only runs the environment helper.

Open PowerShell in this project folder:

```powershell
python scripts/init_env.py
docker compose up --build -d
docker compose exec api python -m scripts.create_admin
docker compose exec api python -m scripts.seed_demo
```

The environment helper generates a random JWT secret and never replaces an existing `.env`. The administrator command prompts for a password without echoing it. No default administrator or password is shipped.

- Swagger: http://localhost:8000/docs
- OpenAPI JSON: http://localhost:8000/openapi.json
- Local confirmation emails: http://localhost:8025
- Readiness: http://localhost:8000/health/ready

Compose runs PostgreSQL, Redis, a one-shot migration service, the API, a Celery worker, one Beat scheduler, and Mailpit. The application waits for migrations to complete. Database and mail ports bind to loopback for local development.

```powershell
docker compose logs -f api worker beat
docker compose down
```

Database volumes survive `down`. Do not add `-v` unless you deliberately want to erase local demo data.

## Run Python directly

Use Python 3.11 or later and start PostgreSQL/Redis separately:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
python scripts/init_env.py
docker compose up -d postgres redis mailpit
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

Run the worker and scheduler in Linux/WSL or through Compose; Celery's native Windows worker is not the supported deployment path here. Compose uses container hostnames; direct Python uses the localhost values in `.env`.

## API walkthrough

The examples use `curl`. In Windows PowerShell, use `curl.exe`; alternatively use the Swagger UI so shell quoting is unnecessary. Replace IDs with the responses from your own instance.

Create a customer:

```bash
curl -X POST http://localhost:8000/api/v1/auth/signup \
  -H 'Content-Type: application/json' \
  -d '{"email":"hari@example.com","full_name":"Hari","password":"UseYourOwnLongPassword123"}'
```

Sign in:

```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"hari@example.com","password":"UseYourOwnLongPassword123"}'
```

Copy `access_token` into Swagger's **Authorize** dialog. The login route accepts JSON; it is not the OAuth2 password-form endpoint.

Discover shows and inventory:

```bash
curl 'http://localhost:8000/api/v1/shows?city=Chennai&genre=Action&page=1&page_size=20'
curl 'http://localhost:8000/api/v1/shows/SHOW_UUID/seats'
```

`date=YYYY-MM-DD` is interpreted in each venue's IANA timezone, not UTC. Search matches title text and escapes SQL wildcard characters. Listing pages have a maximum size of 100. Seat maps expose inventory UUIDs used below.

Reserve a seat:

```bash
curl -X POST http://localhost:8000/api/v1/bookings \
  -H 'Authorization: Bearer ACCESS_TOKEN' \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: 2b49a5ec-f4d9-4df1-b2d9-22cfac2e598a' \
  -d '{"show_id":"SHOW_UUID","show_seat_ids":["SHOW_SEAT_UUID"]}'
```

Use a new UUID for each new booking intention. Retry the same intention with its original key. The same key with a different selection returns `409`.

```bash
curl -H 'Authorization: Bearer ACCESS_TOKEN' http://localhost:8000/api/v1/bookings
curl -X POST -H 'Authorization: Bearer ACCESS_TOKEN' \
  http://localhost:8000/api/v1/bookings/BOOKING_UUID/cancel
```

Booking and payment responses use **integer paise**, so `20000` means INR 200. The server reads seat prices and calculates totals; it never accepts the client's total.

## Endpoint map

All application routes have the prefix `/api/v1`.

| Method | Route | Access |
|---|---|---|
| POST | `/auth/signup`, `/auth/login`, `/auth/refresh`, `/auth/logout` | Public; refresh/logout require a refresh token |
| GET | `/auth/me` | Signed-in user |
| POST / PUT | `/admin/events`, `/admin/events/{id}` | Administrator |
| POST / PUT | `/admin/venues`, `/admin/venues/{id}` | Administrator |
| POST / PUT | `/admin/screens`, `/admin/screens/{id}` | Administrator |
| PUT | `/admin/screens/{id}/layout` | Administrator |
| POST | `/admin/shows` | Administrator |
| POST | `/admin/shows/{id}/cancel` | Administrator |
| POST | `/admin/payment-orders/{id}/reconcile` | Administrator |
| GET | `/shows`, `/shows/{id}/seats` | Public |
| POST / GET | `/bookings` | Customer or administrator acting as a customer |
| GET / POST | `/bookings/{id}`, `/bookings/{id}/cancel` | Booking owner |
| POST | `/bookings/{id}/payment-order` | Booking owner |
| POST | `/bookings/{id}/verify-payment` | Booking owner |
| POST | `/webhooks/razorpay` | Valid provider signature |

Catalog PUT routes accept full replacement inputs. Set `is_active=false` to archive an event, venue, or screen. Archiving hides it from discovery and new reservations; cancel a show explicitly to release existing reservations and request refunds. Shows and seat layouts are immutable once referenced; cancel and create a replacement show instead of changing sold inventory.

## Razorpay test mode

Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and a separate `RAZORPAY_WEBHOOK_SECRET` in `.env`, then recreate API/worker/Beat containers. Configuration rejects `rzp_live_` keys. No credentials are included in the source.

1. Create a pending booking.
2. `POST /bookings/{id}/payment-order` returns the provider order ID and server-calculated amount.
3. Use Razorpay Checkout in test mode with that order ID. This repository is a backend; it does not include a frontend or collect card details.
4. Submit Checkout's `razorpay_order_id`, `razorpay_payment_id`, and `razorpay_signature` to `/bookings/{id}/verify-payment`.
5. The backend validates the signature and fetches the payment from Razorpay. Only a matching **captured** payment can confirm a booking.
6. Register a reachable HTTPS webhook URL ending in `/api/v1/webhooks/razorpay` and subscribe to `payment.captured`.

Webhook signatures are checked against the exact request bytes before processing. The event is committed before acknowledgment. Pending unknown-order events are retried by Beat. Duplicate event IDs and distinct event IDs for the same payment do not duplicate confirmation.

If order creation times out, the record becomes `UNKNOWN`; a crash can leave it `CREATING`. Find the order in the provider dashboard using the booking UUID as its receipt. An administrator can attach the verified provider order through the reconciliation route using `{"provider_order_id":"order_..."}`. Do not start another order blindly.

Late captures create full-refund requests and never reclaim another customer's seats. Cancellation of a paid booking also creates a refund request. Beat submits normal test refunds with a stable `X-Refund-Idempotency` header and polls submitted refunds. Uncertain refund responses become `UNKNOWN` for operator review instead of unlimited resubmission. See [operations](docs/deployment.md).

## Design Decisions

| Decision | Reason and tradeoff |
|---|---|
| Modular monolith | Easier to learn, test, and deploy than distributed services; boundaries remain explicit |
| Synchronous SQLAlchemy | Readable transactions; blocking routes run in FastAPI's thread pool |
| PostgreSQL is authoritative | Redis restarts cannot erase confirmed allocations or permit double booking |
| Partial unique active-allocation index | Preserves released booking history while allowing one active claim per show seat |
| Lock existing inventory rows | Locking an absent allocation row would not protect a seat that has never been booked |
| Short transactions | Database locks are released before Checkout, HTTP provider calls, or user interaction |
| Seven-minute fixed holds | Prevents abandoned sessions holding seats indefinitely; no implicit extension on retries |
| Atomic multi-seat Redis script | All seats are acquired together; owner comparison prevents stale unlocks |
| Durable webhook inbox | Unprocessed signed events survive API crashes |
| Transactional email outbox | Committed bookings cannot silently lose their email intent before Celery publication |
| At-least-once email delivery | Retries can still duplicate an email after a crash following SMTP acceptance |
| Listing cache version keys | Catalog changes invalidate cached pages; TTL bounds staleness if invalidation fails |
| JWT refresh rotation plus stored hashes | Detects reuse and revokes its token family; roles are read from the database |
| Integer paise and price snapshots | Avoids floating-point rounding and preserves the agreed historical price |

See [detailed decisions and edge cases](docs/design-decisions.md), [ER diagram](docs/schema.md), and the [eight-phase learning guide](docs/learning-guide.md).

## Tests and quality checks

Install development dependencies first. Fast isolated tests use SQLite and fakeredis. They do **not** establish PostgreSQL locking correctness.

```powershell
python -m ruff check .
python -m pytest --cov --cov-report=term-missing
```

Run the full disposable PostgreSQL/Redis suite:

```powershell
docker compose --profile test run --build --rm test
```

The test services are separate from development data. The concurrency test runs twenty independent sessions, with a start barrier, against one seat. It runs with Redis protection and with Redis acquisition bypassed to verify the database invariant independently. Expected result: one booking succeeds, nineteen return a conflict, and exactly one active allocation exists.

For local non-Docker PostgreSQL tests, set `TEST_DATABASE_URL` to a disposable database whose name ends in `_test`, `TEST_REDIS_URL` to a disposable Redis instance's database `/15`, and `RUN_CONCURRENCY_TESTS=1`. Tests reset those resources; do not point them at application data. Run tests sequentially, without pytest-xdist.

CI runs Ruff, migration upgrade and metadata-drift checking, and pytest with a 70% coverage gate on every push and pull request. Thin Celery scheduling wrappers are excluded from coverage; the booking, payment, email-delivery and refund business services are included. No real provider calls or outgoing emails are made by tests.

## Scope and limitations

This is a portfolio implementation awaiting full runtime verification, not a certified payment platform. It intentionally supports INR, one primary genre, assigned seating, full-booking cancellation and full refunds. It has no frontend, partial cancellation, email verification, password reset, tax calculation, or general-admission inventory.

The deployment guide explains HTTPS, credential configuration, backups, payment reconciliation and testing. Publishing to a cloud account requires a chosen host and that account's credentials; no external deployment has been performed.
