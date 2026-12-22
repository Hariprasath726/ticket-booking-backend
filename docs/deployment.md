# Deployment and operations

No cloud deployment has been made. First run the complete PostgreSQL/Redis test suite and obtain a passing CI run. This guide describes the work needed to turn a local demo into a privately operated test deployment.

## Local acceptance demo

1. Initialize `.env`, build the stack, create an administrator, and seed the catalog.
2. Sign up two customers and inspect the seat map.
3. Hold A1 as the first customer. Verify the second customer receives `409` for A1.
4. Cancel the first hold and verify the second customer can acquire A1.
5. Configure only Razorpay test credentials. Complete a test Checkout payment.
6. Inspect the confirmed booking and Mailpit email.
7. Deliver the same signed webhook twice. Inspect that payment and notification counts remain unchanged.
8. Cancel the paid booking before the deadline and inspect the persisted refund status.
9. Run the concurrency suite against disposable PostgreSQL/Redis. Record measured results and coverage.

## Host configuration

Use a Linux host or a container platform that can run the API, one migration job, a worker, and exactly one Beat scheduler. Supply managed PostgreSQL and Redis URLs or persistent local volumes. Publish only the API through an HTTPS reverse proxy. Do not expose PostgreSQL, Redis or Mailpit publicly.

Compose is configured for local demonstration: it uses development database credentials, loopback ports and Mailpit. For a hosted deployment, create a separate environment-specific Compose file or platform services. Replace database credentials/URLs and configure:

- `APP_ENV=production` and a generated JWT secret from a secret manager.
- Razorpay **test** credentials and a distinct webhook secret.
- Durable PostgreSQL backups and restore testing.
- Redis authentication/TLS, persistence, and an eviction policy that does not discard broker messages. Consider separate instances for cache and broker under real load.
- A real SMTP host, credentials and TLS; replace Compose's `SMTP_HOST=mailpit` override.
- Container health checks, worker restarts, log retention, resource limits and alerts.
- Trusted proxy addresses and forwarded-header handling restricted to that proxy.
- A public HTTPS webhook URL and a `payment.captured` subscription.

For a host-managed reverse proxy, the API can remain bound to `127.0.0.1:8000`. A minimal Caddy site definition is:

```caddyfile
your-test-domain.example {
    reverse_proxy 127.0.0.1:8000
}
```

Use your real owned hostname and configure its DNS before enabling HTTPS. Provider keys stay server-side except the public Checkout key ID. Never commit `.env` or paste secrets into logs.

Apply `alembic upgrade head` as one release job before starting the new application version. Do not let every API replica independently run migrations. Backward-incompatible schema changes need a staged release plan and a verified backup.

## Payment reconciliation

Find `CREATING`/`UNKNOWN` payment orders and `PENDING`/`REJECTED` webhook records using a restricted database administration connection. Match provider orders by the booking UUID receipt. Attach a verified order using the administrator reconciliation API; the service verifies receipt, amount and currency through Razorpay before saving it. Pending captured-payment webhooks can then be replayed by Beat.

`UNKNOWN` or `FAILED` refunds require operator review. In the test provider dashboard, find the refund by payment ID and stable request key. Do not submit another refund until you have established whether the first request succeeded. This baseline does not include an operator UI or a refund-reconciliation API. Keep the audit trail when repairing a record through a restricted management procedure.

Payment records, inbox/outbox rows, and refresh sessions need retention policies before a public launch. Do not delete unresolved payment or refund records during routine cleanup.

## Checks worth monitoring

| Signal | Meaning |
|---|---|
| `/health/live` failure | API process or HTTP server problem |
| `/health/ready` failure | PostgreSQL or Redis dependency problem |
| Old pending outbox rows | Email publication/delivery is falling behind |
| Old pending webhooks | Provider order reconciliation or worker failure |
| Unknown orders/refunds | Network uncertainty requiring operator review |
| Booking lock wait time | Contention, long transactions, or overloaded database |
| Repeated 503 lock/rate errors | Redis availability problem |
| Expired bookings still pending after several cleanup intervals | Beat/worker backlog |

The project logs request IDs but does not yet export these as metrics. A full production rollout also needs load tests, observability, recovery drills and a security review of the chosen hosting configuration.
