import uuid

from app.db.session import get_session_factory
from app.services.maintenance import deliver_outbox
from app.tasks.celery_app import celery_app


@celery_app.task(name="tickets.email", autoretry_for=(OSError,), retry_backoff=True,
                 retry_jitter=True, max_retries=5)
def confirmation_email(event_id: str) -> None:
    with get_session_factory()() as db:
        deliver_outbox(db, uuid.UUID(event_id))
