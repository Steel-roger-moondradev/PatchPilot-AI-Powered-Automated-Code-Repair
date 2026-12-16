"""Celery application configured from PatchPilot settings."""

from celery import Celery
from app.config import get_settings

settings = get_settings()
celery_app = Celery(
    "patchpilot",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.workflow_tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 3600},
    result_expires=3600,
    timezone="UTC",
    enable_utc=True,
)
