from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models import Event, Screen, Show, Venue


def shows_query(db: Session, city: str | None, day: date | None, genre: str | None,
                search: str | None):
    query = select(Show, Event, Screen, Venue).join(Event, Show.event_id == Event.id) \
        .join(Screen, Show.screen_id == Screen.id).join(Venue, Screen.venue_id == Venue.id) \
        .where(Show.status == "SCHEDULED", Show.starts_at > utcnow(),
               Event.is_active.is_(True), Screen.is_active.is_(True), Venue.is_active.is_(True))
    if city:
        query = query.where(func.lower(Venue.city) == city.lower())
    if genre:
        query = query.where(func.lower(Event.genre) == genre.lower())
    if search:
        # Treat SQL wildcard characters as literal search text.
        query = query.where(Event.title.icontains(search, autoescape=True))
    if day:
        zones = db.scalars(select(Venue.timezone).distinct())
        ranges = []
        for zone in zones:
            local_start = datetime.combine(day, time.min, ZoneInfo(zone))
            local_end = datetime.combine(day + timedelta(days=1), time.min, ZoneInfo(zone))
            ranges.append(and_(Venue.timezone == zone,
                               Show.starts_at >= local_start.astimezone(UTC),
                               Show.starts_at < local_end.astimezone(UTC)))
        query = query.where(or_(*ranges) if ranges else False)
    return query
