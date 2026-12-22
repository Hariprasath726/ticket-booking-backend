import uuid
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.db.base import UTCDateTime, utcnow
from app.schemas.auth import Signup
from app.schemas.booking import BookingInput
from app.schemas.catalog import LayoutInput, SeatInput, ShowInput, VenueInput


@pytest.mark.parametrize("overrides", [{"password": "short"}, {"email": "bad"}, {"full_name": "   "}, {"role": "ADMIN"}])
def test_signup_validation(overrides):
    with pytest.raises(ValidationError):
        Signup.model_validate({"email": "hari@example.com", "full_name": "Hari", "password": "StrongPassword123", **overrides})


def test_duplicate_seats():
    seat = uuid.uuid4()
    with pytest.raises(ValidationError):
        BookingInput(show_id=uuid.uuid4(), show_seat_ids=[seat, seat])
    with pytest.raises(ValidationError):
        LayoutInput(seats=[SeatInput(row_label="a", seat_number=1), SeatInput(row_label="A", seat_number=1)])


def test_invalid_timezone():
    with pytest.raises(ValidationError):
        VenueInput(name="Venue", city="Chennai", address="Demo", timezone="Not/AZone")


def test_naive_timestamps_and_bad_ranges():
    now = utcnow()
    data = {"event_id": uuid.uuid4(), "screen_id": uuid.uuid4(), "starts_at": now,
            "ends_at": now + timedelta(hours=2), "booking_closes_at": now, "price_paise": 1}
    for override in ({"starts_at": now.replace(tzinfo=None)}, {"ends_at": now},
                     {"booking_closes_at": now + timedelta(hours=1)}):
        with pytest.raises(ValidationError):
            ShowInput(**{**data, **override})
    with pytest.raises(ValueError):
        UTCDateTime().process_bind_param(now.replace(tzinfo=None), None)


def test_settings_reject_live_keys_and_placeholder_production_secret():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret="x" * 40, razorpay_key_id="rzp_live_something")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", jwt_secret="replace-" + "x" * 40)
