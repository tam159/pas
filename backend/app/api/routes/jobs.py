"""Job management API endpoints."""

import json
import logging
from typing import Annotated
from uuid import UUID

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from redis import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import get_session
from app.models.job import Job, JobResponse, TierInfo
from app.services.csv_schema import detect_schema_from_headers
from app.services.storage_service import get_file_path, save_uploaded_file
from app.tasks.classification_task import classify_candidates_task

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["Jobs"])


@router.post("/upload", response_model=JobResponse)
async def upload_job(
    file: Annotated[UploadFile, File(description="CSV file with candidate data")],
    tier_info: Annotated[
        str,
        Form(description="Tier information as JSON string"),
    ],
    session: AsyncSession = Depends(get_session),
) -> JobResponse:
    """Upload CSV and create a classification job."""
    # Validate file type
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(
            status_code=400,
            detail="Only CSV files are accepted",
        )

    # Parse and validate tier information
    try:
        tier_info_dict = json.loads(tier_info)
        tier_info_obj = TierInfo(**tier_info_dict)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid tier information: {e}",
        ) from e

    # Validate CSV format and detect schema
    try:
        content = await file.read()
        await file.seek(0)  # Reset file pointer
        df_test = pd.read_csv(
            pd.io.common.BytesIO(content), nrows=5
        )  # Test read first 5 rows

        # Detect schema type from headers
        headers = df_test.columns.tolist()
        schema_type = detect_schema_from_headers(headers)
        logger.info("Detected CSV schema type: %s", schema_type)

    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid CSV file: {e}",
        ) from e

    # Create job record
    job = Job(
        status="pending",
        csv_filename=file.filename,
        schema_type=schema_type.value,
        tier_info=tier_info_obj.model_dump(),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Save uploaded file
    saved_filename = await save_uploaded_file(file, job.id)

    # Update job with saved filename
    job.csv_filename = saved_filename
    await session.commit()

    # Trigger Celery task and store task ID
    celery_task = classify_candidates_task.delay(str(job.id))
    job.celery_task_id = celery_task.id
    await session.commit()

    logger.info("Job %s created and task %s triggered", job.id, celery_task.id)

    # Return response
    return JobResponse(
        id=job.id,
        status=job.status,
        created_at=job.created_at,
        updated_at=job.updated_at,
        csv_filename=job.csv_filename,
        total_candidates=job.total_candidates,
        tier_distribution=job.tier_distribution,
        progress=job.progress,
        error_message=job.error_message,
        result_filename=job.result_filename,
    )


@router.get("/{job_id}/status", response_model=JobResponse)
async def get_job_status(
    job_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> JobResponse:
    """Get current status of a job."""
    stmt = select(Job).where(Job.id == job_id)
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    return JobResponse(
        id=job.id,
        status=job.status,
        created_at=job.created_at,
        updated_at=job.updated_at,
        csv_filename=job.csv_filename,
        total_candidates=job.total_candidates,
        tier_distribution=job.tier_distribution,
        progress=job.progress,
        error_message=job.error_message,
        result_filename=job.result_filename,
    )


@router.get("/{job_id}/progress")
async def stream_job_progress(job_id: UUID) -> EventSourceResponse:
    """Stream job progress updates using Server-Sent Events."""

    async def event_generator():
        """Generate SSE events for job progress."""
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
        last_update = None

        try:
            while True:
                # Get progress from Redis
                progress_key = f"job:{job_id}:progress"
                progress_data = redis_client.get(progress_key)

                if progress_data and progress_data != last_update:
                    # Parse progress data
                    try:
                        # Redis stores as string representation of dict
                        progress_dict = eval(progress_data)

                        # Send update
                        yield {
                            "event": "progress",
                            "data": json.dumps(
                                {
                                    "job_id": str(job_id),
                                    "status": "processing",
                                    **progress_dict,
                                }
                            ),
                        }

                        last_update = progress_data

                        # Check if completed
                        if progress_dict.get("stage") == "completed":
                            yield {
                                "event": "completed",
                                "data": json.dumps(
                                    {
                                        "job_id": str(job_id),
                                        "status": "completed",
                                    }
                                ),
                            }
                            break

                    except Exception as e:
                        logger.warning("Error parsing progress data: %s", e)

                # Wait before next check
                import asyncio

                await asyncio.sleep(1)

        except Exception as e:
            logger.exception("Error in progress stream: %s", e)
            yield {
                "event": "error",
                "data": json.dumps(
                    {
                        "job_id": str(job_id),
                        "error": str(e),
                    }
                ),
            }
        finally:
            redis_client.close()

    return EventSourceResponse(event_generator())


@router.get("/{job_id}/download")
async def download_results(
    job_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    """Download classification results CSV."""
    stmt = select(Job).where(Job.id == job_id)
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Job is not completed yet. Current status: {job.status}",
        )

    if not job.result_filename:
        raise HTTPException(status_code=404, detail="Results file not found")

    # Get file path
    file_path = await get_file_path(job.result_filename)

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Results file not found on disk")

    return FileResponse(
        path=str(file_path),
        filename=job.result_filename,
        media_type="text/csv",
    )


@router.get("", response_model=list[JobResponse])
async def list_jobs(
    skip: int = 0,
    limit: int = 10,
    session: AsyncSession = Depends(get_session),
) -> list[JobResponse]:
    """List all jobs with pagination."""
    stmt = select(Job).order_by(Job.created_at.desc()).offset(skip).limit(limit)

    result = await session.execute(stmt)
    jobs = list(result.scalars().all())

    return [
        JobResponse(
            id=job.id,
            status=job.status,
            created_at=job.created_at,
            updated_at=job.updated_at,
            csv_filename=job.csv_filename,
            total_candidates=job.total_candidates,
            tier_distribution=job.tier_distribution,
            progress=job.progress,
            error_message=job.error_message,
            result_filename=job.result_filename,
        )
        for job in jobs
    ]


@router.delete("/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(
    job_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> JobResponse:
    """Cancel a running job."""
    stmt = select(Job).where(Job.id == job_id)
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    # Only allow cancellation of pending or processing jobs
    if job.status not in ("pending", "processing"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel job with status '{job.status}'. Only pending or processing jobs can be cancelled.",
        )

    # Revoke Celery task if task ID is available
    if job.celery_task_id:
        try:
            celery_app.control.revoke(
                job.celery_task_id,
                terminate=True,
                signal="SIGKILL",
            )
            logger.info("Celery task %s revoked for job %s", job.celery_task_id, job_id)
        except Exception as e:
            logger.warning("Failed to revoke Celery task %s: %s", job.celery_task_id, e)

    # Update job status
    from datetime import datetime

    job.status = "cancelled"
    job.error_message = "Cancelled by user"
    job.updated_at = datetime.utcnow()

    await session.commit()
    await session.refresh(job)

    # Clear Redis progress data
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        redis_client.delete(f"job:{job_id}:progress")
    finally:
        redis_client.close()

    logger.info("Job %s cancelled by user", job_id)

    return JobResponse(
        id=job.id,
        status=job.status,
        created_at=job.created_at,
        updated_at=job.updated_at,
        csv_filename=job.csv_filename,
        total_candidates=job.total_candidates,
        tier_distribution=job.tier_distribution,
        progress=job.progress,
        error_message=job.error_message,
        result_filename=job.result_filename,
    )
