import hashlib
import json
import uuid
from datetime import date

from redis import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.base import utcnow
from app.integrations.redis_client import cache_get, cache_set, catalog_version, invalidate_catalog
from app.models import Booking, BookingSeat, Event, Screen, Seat, Show, ShowSeat, Venue
from app.repositories.catalog import shows_query
from app.schemas.catalog import LayoutInput, ShowInput, ShowOutput, ShowPage


def get_entity(db: Session, model, identifier: uuid.UUID):
    entity = db.get(model, identifier)
    if not entity:
        raise AppError(404, "not_found", f"{model.__name__} not found")
    return entity


def save_catalog(db: Session, redis: Redis, model, data, identifier: uuid.UUID | None = None):
    values = data.model_dump()
    if model is Screen:
        get_entity(db, Venue, values["venue_id"])
        # Moving a screen would silently move published shows between venues.
        if identifier and get_entity(db, Screen, identifier).venue_id != values["venue_id"]:
            raise AppError(409, "screen_venue_fixed", "Create a new screen to change its venue")
    if model is Venue and identifier:
        venue = get_entity(db, Venue, identifier)
        if venue.timezone != values["timezone"]:
            has_shows = db.scalar(select(Show.id).join(Screen).where(Screen.venue_id == identifier).limit(1))
            if has_shows:
                raise AppError(409, "timezone_fixed", "Timezone cannot change after scheduling shows")
    entity = get_entity(db, model, identifier) if identifier else model()
    for key, value in values.items():
        setattr(entity, key, value)
    db.add(entity)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "catalog_conflict", "Catalog record conflicts with an existing record") from exc
    invalidate_catalog(redis)
    return entity


def replace_layout(db: Session, redis: Redis, screen_id: uuid.UUID, data: LayoutInput) -> list[Seat]:
    screen = db.scalar(select(Screen).where(Screen.id == screen_id).with_for_update())
    if not screen:
        raise AppError(404, "not_found", "Screen not found")
    if db.scalar(select(Show.id).where(Show.screen_id == screen_id).limit(1)):
        raise AppError(409, "layout_in_use", "Seat layout is immutable after a show is created")
    for seat in db.scalars(select(Seat).where(Seat.screen_id == screen_id)):
        db.delete(seat)
    db.flush()
    seats = [Seat(screen_id=screen_id, **item.model_dump(exclude={"row_label"}),
                  row_label=item.row_label.upper()) for item in data.seats]
    db.add_all(seats)
    db.commit()
    invalidate_catalog(redis)
    return seats


def create_show(db: Session, redis: Redis, data: ShowInput) -> Show:
    # Screen-level locking serializes scheduling and layout edits for this room.
    screen = db.scalar(select(Screen).where(Screen.id == data.screen_id).with_for_update())
    if not screen:
        raise AppError(404, "not_found", "Screen not found")
    event = get_entity(db, Event, data.event_id)
    venue = get_entity(db, Venue, screen.venue_id)
    if not screen.is_active or not event.is_active or not venue.is_active:
        raise AppError(409, "inactive_catalog", "Event, venue and screen must be active")
    if data.booking_closes_at <= utcnow():
        raise AppError(422, "past_show", "Booking deadline must be in the future")
    overlap = db.scalar(select(Show.id).where(
        Show.screen_id == screen.id, Show.status == "SCHEDULED",
        Show.starts_at < data.ends_at, Show.ends_at > data.starts_at).limit(1))
    if overlap:
        raise AppError(409, "show_overlap", "This screen already has an overlapping show")
    seats = list(db.scalars(select(Seat).where(Seat.screen_id == screen.id, Seat.is_active.is_(True))))
    if not seats:
        raise AppError(409, "empty_layout", "Create the screen seat layout first")
    show = Show(**data.model_dump(exclude={"price_paise"}))
    db.add(show)
    db.flush()
    db.add_all([ShowSeat(show_id=show.id, seat_id=seat.id, screen_id=screen.id,
                         price_paise=data.price_paise) for seat in seats])
    db.commit()
    invalidate_catalog(redis)
    return show


def show_output(row) -> ShowOutput:
    show, event, screen, venue = row
    return ShowOutput(id=show.id, title=event.title, kind=event.kind, genre=event.genre,
                      city=venue.city, venue=venue.name, screen=screen.name,
                      starts_at=show.starts_at, ends_at=show.ends_at,
                      booking_closes_at=show.booking_closes_at, status=show.status,
                      timezone=venue.timezone)


def list_shows(db: Session, redis: Redis, city: str | None, day: date | None,
               genre: str | None, search: str | None, page: int, page_size: int) -> ShowPage:
    version = catalog_version(redis)
    fingerprint = hashlib.sha256(json.dumps([city, str(day), genre, search, page, page_size]).encode()).hexdigest()
    key = f"shows:{version}:{fingerprint}"
    cached = cache_get(redis, key) if version is not None else None
    if cached:
        return ShowPage.model_validate(cached)
    query = shows_query(db, city, day, genre, search)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(Show.starts_at, Show.id).offset((page - 1) * page_size).limit(page_size))
    result = ShowPage(items=[show_output(row) for row in rows], page=page, page_size=page_size, total=total)
    if version is not None:
        cache_set(redis, key, result.model_dump(mode="json"))
    return result


def seat_map(db: Session, show_id: uuid.UUID) -> dict:
    show = get_entity(db, Show, show_id)
    now = utcnow()
    active = select(BookingSeat.show_seat_id, BookingSeat.state).join(
        Booking, BookingSeat.booking_id == Booking.id).where(
        BookingSeat.show_id == show_id,
        ((BookingSeat.state == "CONFIRMED") |
         ((BookingSeat.state == "HELD") & (Booking.expires_at > now))))
    claims = dict(db.execute(active).all())
    rows = db.execute(select(ShowSeat, Seat).join(Seat, ShowSeat.seat_id == Seat.id)
                      .where(ShowSeat.show_id == show_id).order_by(Seat.row_label, Seat.seat_number))
    return {"show_id": show_id, "as_of": now, "seats": [
        {"id": inventory.id, "row": seat.row_label, "number": seat.seat_number,
         "category": seat.category, "price_paise": inventory.price_paise,
         "availability": ("UNAVAILABLE" if not inventory.is_bookable or show.status != "SCHEDULED"
                          or show.booking_closes_at <= now else
                          {"HELD": "HELD", "CONFIRMED": "BOOKED"}.get(claims.get(inventory.id), "AVAILABLE"))}
        for inventory, seat in rows]}
