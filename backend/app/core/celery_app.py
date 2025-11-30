"""Celery application configuration."""

from celery import Celery

from app.core.config import settings

# Create Celery app instance
celery_app = Celery(
    "pas",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.tasks.classification_task"],
)

# Configure Celery
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=3600,  # 1 hour hard limit
    task_soft_time_limit=3300,  # 55 minutes soft limit
    task_acks_late=False,  # Changed to False: Acknowledge tasks immediately to prevent re-queuing on restart
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=50,  # Restart worker after 50 tasks to prevent memory leaks
    broker_connection_retry_on_startup=True,
)

# Task routes (optional: can route different tasks to different queues)
celery_app.conf.task_routes = {
    "app.tasks.classification_task.*": {"queue": "classification"},
}
