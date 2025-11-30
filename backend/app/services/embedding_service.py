"""Embedding service using OpenAI for vector generation and similarity search."""

import logging
from uuid import UUID

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.models.job import CandidateVector

logger = logging.getLogger(__name__)

# Initialize OpenAI client
openai_client = AsyncOpenAI(api_key=settings.openai_api_key)

# Batch sizes
EMBEDDING_BATCH_SIZE = 100
CONCURRENT_REQUESTS = 5


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
)
async def generate_embedding(text: str) -> list[float]:
    """Generate embedding for a single text using OpenAI."""
    response = await openai_client.embeddings.create(
        model=settings.embedding_model,
        input=text,
    )
    return response.data[0].embedding


async def generate_job_embedding(job_specs: str) -> list[float]:
    """Generate embedding for job specifications."""
    logger.info("Generating embedding for job specifications")
    return await generate_embedding(job_specs)


def prepare_candidate_text(candidate_data: dict) -> str:
    """Prepare candidate profile text for embedding."""
    # Concatenate key fields with safe access
    parts = []

    # High importance fields
    if headline := candidate_data.get("headline"):
        parts.append(f"Headline: {headline}")

    if about := candidate_data.get("about"):
        parts.append(f"About: {about}")

    if current_position := candidate_data.get("current_position"):
        parts.append(f"Current Position: {current_position}")

    if company_name := candidate_data.get("company_name"):
        parts.append(f"Company: {company_name}")

    if person_skills := candidate_data.get("person_skills"):
        parts.append(f"Skills: {person_skills}")

    if person_industry := candidate_data.get("person_industry"):
        parts.append(f"Industry: {person_industry}")

    # Medium importance fields
    if education := candidate_data.get("education_experience"):
        parts.append(f"Education: {education}")

    if current_desc := candidate_data.get("current_position_description"):
        parts.append(f"Current Role Description: {current_desc}")

    # Previous positions (top 2)
    for i in range(1, 3):
        if prev_pos := candidate_data.get(f"previous_position_{i}"):
            if prev_company := candidate_data.get(f"previous_company_{i}"):
                parts.append(f"Previous: {prev_pos} at {prev_company}")

    return "\n".join(parts)


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
)
async def generate_batch_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate embeddings for a batch of texts using OpenAI."""
    if not texts:
        return []

    response = await openai_client.embeddings.create(
        model=settings.embedding_model,
        input=texts,
    )

    # Sort by index to maintain order
    embeddings = [
        item.embedding for item in sorted(response.data, key=lambda x: x.index)
    ]
    return embeddings


async def generate_candidate_embeddings(
    candidates: list[dict],
) -> list[tuple[dict, list[float]]]:
    """Generate embeddings for multiple candidates with batching."""
    logger.info("Generating embeddings for %d candidates", len(candidates))

    # Prepare all texts
    texts = [prepare_candidate_text(c) for c in candidates]

    # Split into batches
    results = []
    for i in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch_texts = texts[i : i + EMBEDDING_BATCH_SIZE]
        batch_candidates = candidates[i : i + EMBEDDING_BATCH_SIZE]

        # Generate embeddings for batch
        embeddings = await generate_batch_embeddings(batch_texts)

        # Combine candidates with their embeddings
        results.extend(zip(batch_candidates, embeddings, strict=False))

        logger.info(
            "Generated embeddings for batch %d-%d/%d",
            i,
            min(i + EMBEDDING_BATCH_SIZE, len(texts)),
            len(texts),
        )

    return results


async def store_candidate_vectors(
    session: AsyncSession,
    job_id: UUID,
    candidates_with_embeddings: list[tuple[dict, list[float]]],
) -> None:
    """Store candidate vectors in database."""
    logger.info("Storing %d candidate vectors", len(candidates_with_embeddings))

    vectors = [
        CandidateVector(
            job_id=job_id,
            candidate_data=candidate,
            embedding=embedding,
        )
        for candidate, embedding in candidates_with_embeddings
    ]

    session.add_all(vectors)
    await session.commit()


async def similarity_search(
    session: AsyncSession,
    job_id: UUID,
    job_embedding: list[float],
    top_k: int = 1000,
) -> list[CandidateVector]:
    """Perform similarity search using cosine distance with pgvector."""
    logger.info("Performing similarity search for top %d candidates", top_k)

    # Use pgvector cosine distance operator (<=>)
    # Lower distance = higher similarity
    stmt = (
        select(CandidateVector)
        .where(CandidateVector.job_id == job_id)
        .order_by(col(CandidateVector.embedding).cosine_distance(job_embedding))
        .limit(top_k)
    )

    result = await session.execute(stmt)
    candidates = list(result.scalars().all())

    # Calculate and store similarity scores (1 - cosine distance)
    for candidate in candidates:
        # Cosine similarity = 1 - cosine distance
        # pgvector returns distance, so we calculate similarity
        distance = _cosine_distance(candidate.embedding, job_embedding)
        candidate.similarity_score = 1 - distance

    await session.commit()

    logger.info("Found %d similar candidates", len(candidates))
    return candidates


def _cosine_distance(vec1: list[float], vec2: list[float]) -> float:
    """Calculate cosine distance between two vectors."""
    import math

    dot_product = sum(a * b for a, b in zip(vec1, vec2, strict=False))
    magnitude1 = math.sqrt(sum(a * a for a in vec1))
    magnitude2 = math.sqrt(sum(b * b for b in vec2))

    if magnitude1 == 0 or magnitude2 == 0:
        return 1.0

    cosine_similarity = dot_product / (magnitude1 * magnitude2)
    return 1 - cosine_similarity
