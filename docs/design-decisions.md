# Design decisions and failure cases

## Booking transaction

1. Lock the requesting user row to serialize that user's idempotency requests.
2. If the request key exists, compare its fingerprint and return the original booking or reject changed input.
3. Lock the requested `show_seats` rows ordered by UUID.
4. Lock/recheck the show and validate catalog availability, deadline, and seat count.
5. Recheck database allocations; release expired claims for the selected inventory.
6. Acquire all Redis keys atomically, with the booking UUID as owner and an absolute expiry.
7. Save the pending booking and historical seat allocations and commit together.
8. If the database operation fails, roll back and attempt an owner-checked Redis release. TTL remains the fallback.

Redis failures reject new holds with `503`. A Redis restart still cannot bypass existing database claims. Caches fail open to database reads. Rate limits fail closed. These policies are explicit and can later be changed independently.

The application uses PostgreSQL's default READ COMMITTED isolation with explicit inventory locks and a partial unique index. Locking serializes the business check; the index is the final database invariant. Redis is an additional contention barrier, not the uniqueness guarantee.

Transactions lock inventory in sorted order before booking records. Booking creation also locks a show row, which briefly serializes new reservations for one show. This favors an understandable first implementation over maximum throughput. A future optimization can reduce that contention after measuring load and preserving cancellation coordination. Scheduling and layout changes lock the screen record.

Do not hold a transaction for seven minutes. Only the persisted reservation and Redis key have that lifetime. Database locks last for the short request transaction.

## Expiry

Redis deletes expired keys. Beat releases database allocations every 30 seconds. A new booking also releases expired claims on its requested seats. Therefore delayed cleanup does not permanently block resale.

Historical `booking_seats` rows remain after release. The booking's `expires_at` is the fixed deadline; selecting more seats requires a new booking intention. Near the booking cutoff, the hold may be shorter than seven minutes.

A crash after Redis acquisition but before database commit can leave a temporary orphan Redis key. It expires automatically. This sacrifices short-term availability instead of risking a duplicate booking. Clock skew between API/Redis hosts can also cause a temporary conflict; keep clocks synchronized.

## Payment consistency

Creating an external order and committing a local transaction cannot be one atomic operation. We persist `CREATING`, release database locks, then call Razorpay. Timeout means `UNKNOWN`, not safely failed. The administrator reconciles the provider receipt before further action. A process crash can leave `CREATING`, which uses the same reconciliation procedure.

Checkout signatures use the saved order ID and provider key secret. Webhook signatures use raw bytes and a separate webhook secret. A matching captured payment, amount and currency are required. Neither the customer's success screen nor an `authorized` event confirms a ticket.

The webhook inbox commits before HTTP acknowledgment. Processing a known captured payment locks inventory, booking, order, then the inbox event. The payment ID is unique independently of event ID, so different notifications about the same payment do not repeat fulfillment.

Confirmation, seat allocation updates, payment recording, and notification intent commit together. Later authorization or unsupported events are ignored; they cannot regress a captured payment.

The initial expiry policy uses the time confirmation is applied by this backend. Even if the provider captured earlier, a notification arriving after the hold deadline is refunded rather than reclaiming seats. This is intentionally conservative; a production product may add a short reconciliation grace period before reselling inventory.

Unknown order events stay pending, allowing an administrator's reconciliation to unblock them. Invalid amount/currency events become rejected and require investigation. Retained webhook payloads contain only the five fields needed for processing, not customer payment details.

## Cancellation and refunds

Full-booking cancellation is available before the booking deadline. It immediately releases inventory and persists refund intent for captured payments. Show cancellation does the same for affected bookings. A late payment for an already cancelled booking also requests a refund.

Refunds and booking status are separate: cancellation does not pretend money has already returned. Normal refund requests use a stable provider idempotency key. If a response is uncertain, automatic submissions stop and an operator reconciles it. This avoids retrying indefinitely beyond the provider's idempotency retention period.

## Reliable email

An outbox row is written with the confirmation transaction. Beat dispatches due rows to Celery. The worker locks that outbox row, sends mail and marks it processed. Failed deliveries update retry timing and remain pending. Worker delivery retries use exponential backoff and jitter; the dispatcher can recover work even after the task retry limit.

SMTP is not transactional with PostgreSQL. A crash after SMTP acceptance but before marking success can send an email twice. A stable Message-ID helps downstream handling but is not an exactly-once guarantee. A real email provider with supported idempotency would improve this boundary.

## Auth and rate limiting

Access and refresh JWTs have different audiences and token types. Only access tokens authorize routes. Refresh tokens rotate, are stored only as hashes, and belong to a session family. Reusing a revoked token revokes the family. Rotation and logout serialize on the user row. Family revocation does not invalidate already-issued access tokens immediately; their maximum remaining lifetime is 15 minutes.

Signup accepts no role field. Administrator creation requires the management command. Every booking read is filtered by owner. Access checks read the current database role and active status rather than trusting stale role claims in a token.

Redis fixed-window counters are incremented and expired atomically. Login is limited by network address and normalized email; booking/payment writes by authenticated user. Fixed windows permit bursts around window boundaries. For a higher-throughput production service, evaluate a sliding window or token bucket. Trust forwarded client addresses only from a configured reverse proxy; do not blindly trust arbitrary headers.

## Caching and validation

Listings include catalog-version and normalized filter inputs in cache keys. Successful admin changes increment the version after committing. Failed invalidation can leave a cached listing visible until its short TTL; this never overrides transactional seat checks. Seat maps are uncached database snapshots and can change immediately after being read.

Use UTC instants in storage and the venue timezone for local date filtering. Build both local midnight bounds independently to account for daylight-saving transitions. Stable pagination orders by start time and UUID. Offset pagination is intentionally simple; frequently changing or very large datasets would benefit from cursor pagination.

## Primary references

- [PostgreSQL row locking](https://www.postgresql.org/docs/16/explicit-locking.html)
- [PostgreSQL partial indexes](https://www.postgresql.org/docs/16/indexes-partial.html)
- [SQLAlchemy session transactions](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html)
- [FastAPI JWT guidance](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)
- [Razorpay webhook validation](https://razorpay.com/docs/webhooks/validate-test/)
- [Razorpay idempotent normal refunds](https://razorpay.com/docs/api/refunds/normal-refunds-idempotent/)
