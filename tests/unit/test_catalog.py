import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from app.core.errors import AppError
from app.db.base import utcnow
from app.models import Event, Screen, Show, Venue
from app.schemas.catalog import EventInput, LayoutInput, SeatInput, ShowInput, VenueInput
from app.services import catalog as service


def test_catalog_create_update_and_cache_invalidation(db, cache):
    data = EventInput(kind="MOVIE", title="Demo", genre="Action", language="Tamil", duration_minutes=120)
    event = service.save_catalog(db, cache, Event, data)
    assert cache.get("catalog:version") == "1"
    changed = data.model_copy(update={"title": "Updated"})
    assert service.save_catalog(db, cache, Event, changed, event.id).title == "Updated"


def test_list_filters_pagination_and_cache(db, cache, catalog):
    local_day = catalog["show"].starts_at.astimezone(ZoneInfo("Asia/Kolkata")).date()
    result = service.list_shows(db, cache, "Chennai", local_day, "action", "Demo", 1, 1)
    assert result.total == 1
    assert service.list_shows(db, cache, "Chennai", local_day, "action", "Demo", 1, 1) == result
    assert service.list_shows(db, cache, "Mumbai", None, None, None, 1, 20).total == 0
    assert service.list_shows(db, cache, None, None, None, "%", 1, 20).total == 0


def test_archive_invalidates_listing(db, cache, catalog):
    assert service.list_shows(db, cache, None, None, None, None, 1, 20).total == 1
    data = EventInput.model_validate(catalog["event"], from_attributes=True).model_copy(update={"is_active": False})
    service.save_catalog(db, cache, Event, data, catalog["event"].id)
    assert service.list_shows(db, cache, None, None, None, None, 1, 20).total == 0


def test_layout_cannot_change_for_scheduled_screen(db, cache, catalog):
    with pytest.raises(AppError):
        service.replace_layout(db, cache, catalog["screen"].id, LayoutInput(seats=[SeatInput(row_label="A", seat_number=1)]))


def test_new_screen_layout_and_show(db, cache, catalog):
    screen = Screen(venue_id=catalog["venue"].id, name="Screen 2")
    db.add(screen)
    db.commit()
    seats = service.replace_layout(db, cache, screen.id, LayoutInput(seats=[SeatInput(row_label="a", seat_number=1)]))
    assert seats[0].row_label == "A"
    now = utcnow()
    data = ShowInput(event_id=catalog["event"].id, screen_id=screen.id,
                     starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=1, hours=2),
                     booking_closes_at=now + timedelta(hours=23), price_paise=25000)
    show = service.create_show(db, cache, data)
    assert service.seat_map(db, show.id)["seats"][0]["price_paise"] == 25000
    with pytest.raises(AppError) as error:
        service.create_show(db, cache, data)
    assert error.value.code == "show_overlap"


def test_missing_entity(db):
    with pytest.raises(AppError) as error:
        service.get_entity(db, Show, uuid.uuid4())
    assert error.value.status == 404


def test_venue_timezone_cannot_change_after_show(db, cache, catalog):
    venue = catalog["venue"]
    data = VenueInput(name=venue.name, city=venue.city, address=venue.address, timezone="UTC")
    with pytest.raises(AppError):
        service.save_catalog(db, cache, Venue, data, venue.id)
