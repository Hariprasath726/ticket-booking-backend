from celery import Celery

from app.core.config import get_settings

celery_app = Celery("tickets", broker=get_settings().celery_broker_url,
                    include=["app.tasks.emails", "app.tasks.maintenance"])
celery_app.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json",
    timezone="UTC", enable_utc=True, task_ignore_result=True,
    task_acks_late=True, task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1, broker_connection_retry_on_startup=True,
    beat_schedule={
        "expire-reservations": {"task": "tickets.expire", "schedule": 30.0},
        "dispatch-emails": {"task": "tickets.dispatch", "schedule": 10.0},
        "retry-webhooks": {"task": "tickets.webhooks", "schedule": 30.0},
        "process-refunds": {"task": "tickets.refunds", "schedule": 30.0},
    },
)
