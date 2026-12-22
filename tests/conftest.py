import os
import uuid
from datetime import timedelta

import fakeredis
import pytest
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET", "unit-test-only-secret-with-more-than-32-characters")
os.environ.setdefault("APP_ENV", "test")

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.base import Base, utcnow  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.integrations.razorpay_client import get_gateway  # noqa: E402
from app.integrations.redis_client import get_redis  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Event, Screen, Seat, Show, ShowSeat, User, Venue  # noqa: E402


@pytest.fixture
def engine():
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        # Tests deliberately reset schema. Never aim them at an application database.
        if not (make_url(url).database or "").endswith("_test"):
            pytest.fail("TEST_DATABASE_URL database name must end in _test")
        value = create_engine(url, pool_size=25, max_overflow=5)
    else:
        value = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(value, "connect")
        def enable_fks(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.drop_all(value)
    Base.metadata.create_all(value)
    yield value
    Base.metadata.drop_all(value)
    value.dispose()


@pytest.fixture
def factory(engine):
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def db(factory):
    with factory() as session:
        yield session


@pytest.fixture
def cache():
    url = os.getenv("TEST_REDIS_URL")
    if url:
        if make_url(url).database != "15":
            pytest.fail("TEST_REDIS_URL must select disposable Redis database 15")
        client = Redis.from_url(url, decode_responses=True)
        client.flushdb()
    else:
        client = fakeredis.FakeRedis(decode_responses=True)
    yield client
    client.flushdb()
    client.close()


class FakeGateway:
    def __init__(self):
        self.created = 0
        self.remote_payment = {}
        self.remote_order = {}
        self.fail = False

    def create_order(self, booking_id, amount, currency):
        self.created += 1
        if self.fail:
            raise OSError("simulated connection failure")
        return {"id": "order_demo", "receipt": booking_id, "amount": amount, "currency": currency}

    def fetch_payment(self, identifier):
        return self.remote_payment

    def fetch_order(self, identifier):
        return self.remote_order

    def refund(self, payment_id, amount, key):
        if self.fail:
            raise OSError("simulated refund failure")
        return {"id": "rfnd_demo", "payment_id": payment_id, "amount": amount, "status": "processed"}

    def fetch_refund(self, identifier):
        return {"id": "rfnd_demo", "payment_id": "pay_demo", "amount": 20000, "status": "processed"}


@pytest.fixture
def gateway():
    return FakeGateway()


@pytest.fixture
def client(factory, cache, gateway):
    application = create_app()

    def override_db():
        with factory() as session:
            yield session

    application.dependency_overrides[get_db] = override_db
    application.dependency_overrides[get_redis] = lambda: cache
    application.dependency_overrides[get_gateway] = lambda: gateway
    with TestClient(application, raise_server_exceptions=False) as value:
        yield value


@pytest.fixture
def catalog(db):
    password = hash_password("StrongPassword123")
    user = User(email="customer@example.com", full_name="Customer", password_hash=password)
    admin = User(email="admin@example.com", full_name="Administrator", password_hash=password, role="ADMIN")
    venue = Venue(name="Chennai Cinema", city="Chennai", address="Demo address")
    movie = Event(kind="MOVIE", title="Demo Movie", description="A demo", genre="Action",
                  language="Tamil", duration_minutes=120)
    db.add_all([user, admin, venue, movie])
    db.flush()
    screen = Screen(venue_id=venue.id, name="Screen 1")
    db.add(screen)
    db.flush()
    seats = [Seat(screen_id=screen.id, row_label="A", seat_number=n) for n in range(1, 9)]
    db.add_all(seats)
    start = utcnow() + timedelta(days=2)
    show = Show(event_id=movie.id, screen_id=screen.id, starts_at=start,
                ends_at=start + timedelta(hours=2), booking_closes_at=start - timedelta(minutes=5))
    db.add(show)
    db.flush()
    inventory = [ShowSeat(show_id=show.id, seat_id=seat.id, screen_id=screen.id, price_paise=20000) for seat in seats]
    db.add_all(inventory)
    db.commit()
    return {"user": user, "admin": admin, "venue": venue, "event": movie,
            "screen": screen, "show": show, "inventory": inventory}


@pytest.fixture
def auth_headers(catalog):
    from app.core.security import access_token

    return {"Authorization": f"Bearer {access_token(str(catalog['user'].id))}"}


@pytest.fixture
def admin_headers(catalog):
    from app.core.security import access_token

    return {"Authorization": f"Bearer {access_token(str(catalog['admin'].id))}"}


@pytest.fixture
def reservation(db, cache, catalog):
    from app.schemas.booking import BookingInput
    from app.services.booking import create_booking

    return create_booking(db, cache, catalog["user"].id,
                          BookingInput(show_id=catalog["show"].id,
                                       show_seat_ids=[catalog["inventory"][0].id]), uuid.uuid4())


@pytest.fixture
def payment_settings(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_demo")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "test-provider-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "test-webhook-secret")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
