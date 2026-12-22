import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.core.security import access_token
from app.models import Booking, BookingSeat, User
from app.services import booking

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("redis_enabled", [True, False])
def test_twenty_customers_compete_for_one_seat(client, factory, engine, cache, catalog, monkeypatch, redis_enabled):
    if engine.dialect.name != "postgresql" or os.getenv("RUN_CONCURRENCY_TESTS") != "1":
        pytest.skip("Requires disposable PostgreSQL and RUN_CONCURRENCY_TESTS=1")
    if not os.getenv("TEST_REDIS_URL"):
        pytest.skip("Redis concurrency test requires a real disposable Redis database")
    if not redis_enabled:
        # Prove the database still enforces the invariant without Redis protection.
        monkeypatch.setattr(booking, "acquire_seats", lambda *args: None)
    count = 20
    with factory() as db:
        customers = [User(email=f"concurrent-{number}@example.com", full_name="Concurrent customer",
                          password_hash=catalog["user"].password_hash) for number in range(count)]
        db.add_all(customers)
        db.commit()
        ids = [customer.id for customer in customers]
    barrier = threading.Barrier(count)
    data = {"show_id": str(catalog["show"].id), "show_seat_ids": [str(catalog["inventory"][0].id)]}

    def attempt(user_id):
        headers = {"Authorization": f"Bearer {access_token(str(user_id))}",
                   "Idempotency-Key": str(uuid.uuid4())}
        barrier.wait(timeout=20)
        response = client.post("/api/v1/bookings", json=data, headers=headers)
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=count) as executor:
        outcomes = list(executor.map(attempt, ids))
    assert sum(status == 201 for status, _ in outcomes) == 1, outcomes
    assert sum(status == 409 for status, _ in outcomes) == count - 1, outcomes
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Booking)) == 1
        assert db.scalar(select(func.count()).select_from(BookingSeat).where(BookingSeat.state == "HELD")) == 1
