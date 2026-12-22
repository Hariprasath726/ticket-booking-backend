"""Create catalog demo data without creating users or storing passwords."""

from datetime import timedelta

from sqlalchemy import select

from app.db.base import utcnow
from app.db.session import get_session_factory
from app.integrations.redis_client import get_redis
from app.models import Event, Screen, Seat, Venue
from app.schemas.catalog import ShowInput
from app.services.catalog import create_show


def main() -> None:
    with get_session_factory()() as db:
        if db.scalar(select(Event.id).where(Event.title == "Chennai Demo Premiere").limit(1)):
            print("Demo catalog already exists")
            return
        event = Event(kind="MOVIE", title="Chennai Demo Premiere", description="Portfolio demo",
                      genre="Action", language="Tamil", duration_minutes=120)
        venue = Venue(name="Demo Cinema", city="Chennai", address="Demo address, Chennai")
        db.add_all([event, venue])
        db.flush()
        screen = Screen(venue_id=venue.id, name="Screen 1")
        db.add(screen)
        db.flush()
        db.add_all([Seat(screen_id=screen.id, row_label=row, seat_number=number)
                    for row in ("A", "B", "C") for number in range(1, 9)])
        db.commit()
        start = utcnow() + timedelta(days=1)
        show = create_show(db, get_redis(), ShowInput(event_id=event.id, screen_id=screen.id,
            starts_at=start, ends_at=start + timedelta(hours=2),
            booking_closes_at=start - timedelta(minutes=5), price_paise=20000))
        print(f"Created 24 seats at INR 200 each. Show ID: {show.id}")


if __name__ == "__main__":
    main()
