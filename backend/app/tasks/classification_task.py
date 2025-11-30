"""Celery task for hybrid rule-based + LLM candidate classification."""

import io
import logging
from datetime import datetime
from uuid import UUID

import pandas as pd
from redis import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import async_session_maker
from app.models.job import CandidateClassification, Job, TierInfo
from app.services.candidate_filter import filter_candidates
from app.services.csv_schema import SchemaType, normalize_candidate
from app.services.llm_service import classify_candidates_batch
from app.services.rule_extractor import extract_filtering_rules
from app.services.storage_service import get_file_path, save_results_file

logger = logging.getLogger(__name__)

# Redis client for progress tracking
redis_client = Redis.from_url(settings.redis_url, decode_responses=True)

# Chunk size for reading CSV
CHUNK_SIZE = 1000


def update_progress(
    job_id: UUID,
    percentage: float,
    stage: str,
    processed: int,
    total: int,
    message: str | None = None,
) -> None:
    """Update job progress in Redis."""
    progress_data = {
        "percentage": percentage,
        "stage": stage,
        "processed": processed,
        "total": total,
        "message": message or "",
        "updated_at": datetime.utcnow().isoformat(),
    }

    # Store in Redis with TTL of 1 hour
    redis_client.setex(
        f"job:{job_id}:progress",
        3600,  # 1 hour TTL
        str(progress_data),
    )


async def update_job_status(
    session: AsyncSession,
    job_id: UUID,
    status: str,
    **kwargs,
) -> None:
    """Update job status in database."""
    stmt = select(Job).where(Job.id == job_id)
    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if job:
        job.status = status
        job.updated_at = datetime.utcnow()

        for key, value in kwargs.items():
            setattr(job, key, value)

        await session.commit()


def run_async(coro):
    """Run async function in sync context (for Celery)."""
    import asyncio

    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    return loop.run_until_complete(coro)


async def stage1_rule_filtering(
    session: AsyncSession,
    job_id: UUID,
    job: Job,
    csv_path,
    tier_info: TierInfo,
) -> int:
    """Stage 1: Rule-based filtering to select candidates matching Tier 1/2 criteria."""
    logger.info("Stage 1: Starting rule-based filtering for job %s", job_id)

    # Get schema type (used for both rule extraction and candidate normalization)
    schema_type = (
        SchemaType(job.schema_type) if job.schema_type else SchemaType.ORIGINAL
    )
    logger.info("Using schema type: %s", schema_type)

    # Update progress: Starting Stage 1
    update_progress(
        job_id,
        0.0,
        "rule_filtering",
        0,
        1,
        "Starting rule extraction...",
    )

    # Extract filtering rules from tier information
    logger.info("Extracting filtering rules from tier definitions")
    filter_rules = await extract_filtering_rules(tier_info, schema_type)

    # Store filter rules in job
    job.filter_rules = filter_rules.model_dump()
    await session.commit()

    # Update progress: Rules extracted
    update_progress(
        job_id,
        10.0,
        "rule_filtering",
        1,
        5,
        "Filtering rules extracted, loading candidates...",
    )

    # Read entire CSV (handle multiline fields properly)
    df = pd.read_csv(csv_path, on_bad_lines="skip", encoding="utf-8")
    total_candidates = len(df)

    logger.info("Processing %d candidates", total_candidates)

    # Update progress: CSV loaded
    update_progress(
        job_id,
        20.0,
        "rule_filtering",
        2,
        5,
        f"Loaded {total_candidates} candidates, preparing data...",
    )

    # Replace all NaN/NA values with empty string for JSON compatibility
    df = df.fillna("")

    # Convert to list of dicts
    all_candidates = df.to_dict("records")

    # Normalize all candidates to standard format using detected schema
    logger.info("Normalizing %d candidates to standard format", len(all_candidates))
    all_candidates = [
        normalize_candidate(candidate, schema_type) for candidate in all_candidates
    ]

    # Update job with total candidates
    job.total_candidates = total_candidates
    await session.commit()

    # Update progress: Starting filtering
    update_progress(
        job_id,
        30.0,
        "rule_filtering",
        3,
        5,
        f"Applying filters to {total_candidates} candidates...",
    )

    # Apply filtering rules
    logger.info("Applying filtering rules to candidates")
    passed_candidates, filtered_out = filter_candidates(all_candidates, filter_rules)

    # Store all candidates in database (both passed and filtered)
    logger.info("Storing candidates in database")

    # Update progress: Filtering complete, storing results
    update_progress(
        job_id,
        40.0,
        "rule_filtering",
        4,
        5,
        f"Filtering complete: {len(passed_candidates)}/{total_candidates} passed. Saving to database...",
    )

    # Store passed candidates
    for candidate in passed_candidates:
        classification = CandidateClassification(
            job_id=job_id,
            candidate_data=candidate,
            passed_filter=True,
        )
        session.add(classification)

    # Store filtered out candidates (for completeness)
    for candidate in filtered_out:
        classification = CandidateClassification(
            job_id=job_id,
            candidate_data=candidate,
            passed_filter=False,
            tier="tier_4",  # Automatically assign to tier 4
        )
        session.add(classification)

    await session.commit()

    # Update job with filtered count
    job.filtered_candidates = len(passed_candidates)
    await session.commit()

    # Update progress (50%)
    update_progress(
        job_id,
        50.0,
        "rule_filtering",
        5,
        5,
        f"Stage 1 complete: {len(passed_candidates)}/{total_candidates} candidates passed filter",
    )

    logger.info(
        "Stage 1 complete: %d candidates passed filter (%.1f%% retention)",
        len(passed_candidates),
        (len(passed_candidates) / total_candidates * 100) if total_candidates else 0,
    )

    return len(passed_candidates)


async def stage2_llm_classification(
    session: AsyncSession,
    job_id: UUID,
    job: Job,
    tier_info: TierInfo,
    schema_type: SchemaType,
) -> None:
    """Stage 2: LLM-based classification of candidates who passed filtering."""
    logger.info(
        "Stage 2: Starting LLM classification for job %s (schema: %s)",
        job_id,
        schema_type,
    )

    # Get candidates who passed the filter
    stmt = (
        select(CandidateClassification)
        .where(CandidateClassification.job_id == job_id)
        .where(CandidateClassification.passed_filter == True)  # noqa: E712
    )

    result = await session.execute(stmt)
    candidates_to_classify = list(result.scalars().all())

    logger.info("Classifying %d candidates with LLM", len(candidates_to_classify))

    total = len(candidates_to_classify)
    if total == 0:
        logger.warning("No candidates passed filter for LLM classification")
        return

    processed = 0

    # Process in batches
    batch_size = 10
    num_batches = (total + batch_size - 1) // batch_size  # ceiling division

    for batch_idx, i in enumerate(range(0, total, batch_size), start=1):
        batch = candidates_to_classify[i : i + batch_size]
        candidate_dicts = [c.candidate_data for c in batch]

        # Update progress: Starting batch
        batch_start_pct = 50 + (processed / total) * 50
        update_progress(
            job_id,
            batch_start_pct,
            "llm_classification",
            processed,
            total,
            f"Classifying batch {batch_idx}/{num_batches} ({len(batch)} candidates)...",
        )

        logger.info("Classifying %d candidates with LLM", len(batch))

        # Classify batch with LLM
        results = await classify_candidates_batch(
            tier_info,
            candidate_dicts,
            schema_type,
        )

        # Update database with LLM results
        for classification, (_candidate_dict, llm_result) in zip(
            batch, results, strict=False
        ):
            classification.tier = f"tier_{llm_result.tier}"
            classification.llm_score = llm_result.score
            classification.reasoning = llm_result.reasoning
            classification.matching_skills = llm_result.matching_skills
            classification.gaps = llm_result.gaps

        await session.commit()

        # Update progress after batch completion (50-100%)
        processed += len(batch)
        percentage = 50 + (processed / total) * 50
        update_progress(
            job_id,
            percentage,
            "llm_classification",
            processed,
            total,
            f"Classified {processed}/{total} candidates ({int((processed / total) * 100)}%)",
        )

        logger.info("Classified %d/%d candidates", processed, total)

    logger.info("Stage 2 complete: Classified %d candidates", processed)


async def generate_results_csv(
    session: AsyncSession,
    job_id: UUID,
    job: Job,
) -> bytes:
    """Generate final results CSV with all classifications."""
    logger.info("Generating results CSV for job %s", job_id)

    # Get all candidates (both passed and filtered)
    stmt = (
        select(CandidateClassification)
        .where(CandidateClassification.job_id == job_id)
        .order_by(
            CandidateClassification.tier, CandidateClassification.llm_score.desc()
        )
    )

    result = await session.execute(stmt)
    candidates = list(result.scalars().all())

    # Prepare data for CSV
    results_data = []
    for candidate in candidates:
        row = candidate.candidate_data.copy()
        row["tier"] = candidate.tier
        row["passed_filter"] = "Yes" if candidate.passed_filter else "No"
        row["llm_score"] = (
            round(candidate.llm_score, 2) if candidate.llm_score else None
        )
        row["reasoning"] = candidate.reasoning or ""
        row["matching_skills"] = (
            ", ".join(candidate.matching_skills) if candidate.matching_skills else ""
        )
        row["gaps"] = ", ".join(candidate.gaps) if candidate.gaps else ""
        results_data.append(row)

    # Create DataFrame and convert to CSV
    df = pd.DataFrame(results_data)

    # Move classification columns to the front
    classification_cols = [
        "tier",
        "passed_filter",
        "llm_score",
        "reasoning",
        "matching_skills",
        "gaps",
    ]
    other_cols = [c for c in df.columns if c not in classification_cols]
    df = df[classification_cols + other_cols]

    # Convert to CSV bytes
    csv_buffer = io.StringIO()
    df.to_csv(csv_buffer, index=False)
    csv_bytes = csv_buffer.getvalue().encode("utf-8")

    # Calculate tier distribution
    tier_distribution = df["tier"].value_counts().to_dict()
    job.tier_distribution = tier_distribution
    await session.commit()

    logger.info("Results CSV generated with %d candidates", len(results_data))

    return csv_bytes


@celery_app.task(bind=True, name="classify_candidates")
def classify_candidates_task(self, job_id_str: str) -> dict:
    """Main Celery task for hybrid rule-based + LLM candidate classification."""
    job_id = UUID(job_id_str)

    logger.info("Starting classification task for job %s", job_id)

    try:
        # Run async code in sync context
        async def run_classification():
            async with async_session_maker() as session:
                # Get job
                stmt = select(Job).where(Job.id == job_id)
                result = await session.execute(stmt)
                job = result.scalar_one_or_none()

                if not job:
                    msg = f"Job {job_id} not found"
                    raise ValueError(msg)

                # Check if job is already completed, failed, or cancelled
                if job.status in ("completed", "failed", "cancelled"):
                    logger.warning(
                        "Job %s is already in '%s' state, skipping processing",
                        job_id,
                        job.status,
                    )
                    return {
                        "job_id": str(job_id),
                        "status": job.status,
                        "message": f"Job already in {job.status} state, skipping",
                    }

                # Update status to processing (only if pending or processing)
                await update_job_status(session, job_id, "processing")

                # Parse tier info
                tier_info = TierInfo(**job.tier_info)

                # Get CSV file path
                csv_path = await get_file_path(job.csv_filename)

                # Get schema type
                schema_type = (
                    SchemaType(job.schema_type)
                    if job.schema_type
                    else SchemaType.ORIGINAL
                )

                # Stage 1: Rule-based filtering
                filtered_count = await stage1_rule_filtering(
                    session,
                    job_id,
                    job,
                    csv_path,
                    tier_info,
                )

                # Stage 2: LLM classification (only for candidates who passed filter)
                await stage2_llm_classification(
                    session,
                    job_id,
                    job,
                    tier_info,
                    schema_type,
                )

                # Generate results CSV
                csv_bytes = await generate_results_csv(session, job_id, job)

                # Save results file
                result_filename = await save_results_file(
                    job_id,
                    csv_bytes,
                    job.csv_filename,
                )

                # Update job as completed
                await update_job_status(
                    session,
                    job_id,
                    "completed",
                    result_filename=result_filename,
                )

                # Update progress to 100%
                update_progress(
                    job_id,
                    100.0,
                    "completed",
                    filtered_count,
                    filtered_count,
                    "Classification complete!",
                )

                logger.info("Classification task completed for job %s", job_id)

                return {
                    "job_id": str(job_id),
                    "status": "completed",
                    "result_filename": result_filename,
                }

        return run_async(run_classification())

    except Exception:
        logger.exception("Classification task failed for job %s", job_id)

        # Update job status to failed
        async def mark_failed(error_msg: str):
            async with async_session_maker() as session:
                await update_job_status(
                    session,
                    job_id,
                    "failed",
                    error_message=error_msg,
                )

        import traceback

        error_msg = traceback.format_exc()
        run_async(mark_failed(error_msg))

        return {
            "job_id": str(job_id),
            "status": "failed",
            "error": error_msg,
        }
