from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import WebhookEvent


def receive_event(db: Session, event_id: str, event_type: str, payload: dict) -> WebhookEvent:
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    statement = insert(WebhookEvent).values(provider="RAZORPAY", provider_event_id=event_id,
                                            event_type=event_type, payload=payload)
    db.execute(statement.on_conflict_do_nothing(index_elements=["provider", "provider_event_id"]))
    db.commit()  # Acknowledge only after the event is durable.
    return db.scalar(select(WebhookEvent).where(WebhookEvent.provider == "RAZORPAY",
                                               WebhookEvent.provider_event_id == event_id))
