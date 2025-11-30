"""Health check endpoints."""

import logging

from fastapi import APIRouter, Depends
from redis import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import get_session

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check(session: AsyncSession = Depends(get_session)) -> dict:
    """Check health status of all services."""
    health_status = {
        "status": "healthy",
        "services": {},
        "app": {
            "name": settings.app_name,
            "version": settings.app_version,
        },
    }

    # Check database
    try:
        await session.execute(text("SELECT 1"))
        health_status["services"]["database"] = "healthy"
    except Exception as e:
        logger.warning("Database health check failed: %s", e)
        health_status["services"]["database"] = "unhealthy"
        health_status["status"] = "degraded"

    # Check Redis
    try:
        redis_client = Redis.from_url(settings.redis_url)
        redis_client.ping()
        redis_client.close()
        health_status["services"]["redis"] = "healthy"
    except Exception as e:
        logger.warning("Redis health check failed: %s", e)
        health_status["services"]["redis"] = "unhealthy"
        health_status["status"] = "degraded"

    # Check Celery workers
    try:
        inspect = celery_app.control.inspect()
        active_workers = inspect.active()
        if active_workers:
            health_status["services"]["celery"] = "healthy"
            health_status["services"]["celery_workers"] = len(active_workers)
        else:
            health_status["services"]["celery"] = "no_workers"
            health_status["status"] = "degraded"
    except Exception as e:
        logger.warning("Celery health check failed: %s", e)
        health_status["services"]["celery"] = "unhealthy"
        health_status["status"] = "degraded"

    # Overall status
    if any(
        status == "unhealthy"
        for status in health_status["services"].values()
        if isinstance(status, str)
    ):
        health_status["status"] = "unhealthy"

    return health_status
