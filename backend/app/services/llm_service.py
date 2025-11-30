"""LLM service for candidate classification using OpenAI structured output."""

import logging

from openai import AsyncOpenAI
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.models.job import LLMClassificationResponse, TierInfo
from app.services.csv_schema import SchemaType

logger = logging.getLogger(__name__)

# Initialize OpenAI client
openai_client = AsyncOpenAI(api_key=settings.openai_api_key)

# Batch size for LLM processing
LLM_BATCH_SIZE = 5


def create_classification_prompt(
    tier_info: TierInfo,
    candidate: dict,
    schema_type: SchemaType = SchemaType.ORIGINAL,
) -> str:
    """Create detailed prompt for LLM classification using tier rubric."""
    # Extract relevant fields - preserve full text for company description and key fields
    # Note: Candidates are already normalized to standard field names

    # Build candidate summary based on available fields
    candidate_summary_parts = [
        "Candidate Profile:",
        f"- Name: {candidate.get('first_name', '')} {candidate.get('last_name', '')}",
        f"- Headline: {candidate.get('headline', 'N/A')}",
        f"- Current Position: {candidate.get('current_position', 'N/A')} (Started: {candidate.get('current_position_started_on', 'N/A')})",
        f"- Company: {candidate.get('company_name', 'N/A')}",
        f"- Company Description: {candidate.get('company_description', 'N/A')}",
        f"- Company Industry: {candidate.get('company_industry', 'N/A')}",
        f"- Person Industry: {candidate.get('person_industry', 'N/A')}",
    ]

    # Add skills if available (not in Stackadapt schema)
    if candidate.get("person_skills"):
        candidate_summary_parts.append(
            f"- Skills: {candidate.get('person_skills', 'N/A')}"
        )

    candidate_summary_parts.append(f"- About: {candidate.get('about', 'N/A')}")

    # Add position description if available
    if candidate.get("current_position_description"):
        candidate_summary_parts.append(
            f"- Current Position Description: {candidate.get('current_position_description', 'N/A')}"
        )

    # Add position history if available (Original schema only)
    if schema_type == SchemaType.ORIGINAL:
        candidate_summary_parts.extend(
            [
                f"- Previous Position 1: {candidate.get('previous_position_1', 'N/A')} at {candidate.get('previous_company_1', 'N/A')} ({candidate.get('previous_position_1_started_on', '')}-{candidate.get('previous_position_1_ended_on', '')})",
                f"- Previous Position 1 Description: {candidate.get('previous_position_1_description', 'N/A')}",
                f"- Previous Position 2: {candidate.get('previous_position_2', 'N/A')} at {candidate.get('previous_company_2', 'N/A')}",
                f"- Previous Position 3: {candidate.get('previous_position_3', 'N/A')} at {candidate.get('previous_company_3', 'N/A')}",
            ]
        )

    candidate_summary = "\n".join(candidate_summary_parts)

    # Format tier rubric
    tier_rubric = f"""
TIER 1: {tier_info.tier_1.tier_name}
Title Examples: {tier_info.tier_1.title_examples}
Description: {tier_info.tier_1.description}
Key Indicators: {tier_info.tier_1.key_indicators}

TIER 2: {tier_info.tier_2.tier_name}
Title Examples: {tier_info.tier_2.title_examples}
Description: {tier_info.tier_2.description}
Key Indicators: {tier_info.tier_2.key_indicators}

TIER 3: {tier_info.tier_3.tier_name}
Title Examples: {tier_info.tier_3.title_examples}
Description: {tier_info.tier_3.description}
Key Indicators: {tier_info.tier_3.key_indicators}

TIER 4: {tier_info.tier_4.tier_name if tier_info.tier_4 else "Completely irrelevant"}
{f"Description: {tier_info.tier_4.description}" if tier_info.tier_4 else "Completely irrelevant to Tier 1, 2, 3 criteria"}
"""

    prompt = f"""You are an expert recruiter evaluating candidates using a tier-based rubric.

TIER RUBRIC:
{tier_rubric}

{candidate_summary}

CRITICAL EVALUATION INSTRUCTIONS:

1. **Company/Industry Fit is Mandatory**: Pay close attention to the "Key Indicators" section of each tier. Many tiers (especially Tier 1) specify required company types, industries, or target customer personas. These are HARD REQUIREMENTS that must be met for a candidate to qualify for that tier.

2. **Evaluation Order**:
   - FIRST: Check if the candidate's current company description and industry align with the company/industry requirements specified in the tier's Key Indicators
   - If company requirements are NOT met, the candidate CANNOT be placed in that tier regardless of their experience or skills
   - THEN: Evaluate experience level, skills, ACV metrics, and other criteria

3. **Company Description Analysis**: The full company description is provided - use it to determine what the company actually does, what products/platforms they sell, and who their target customers are. This is essential for matching against tier requirements.

4. **Output Requirements**: Provide a JSON object with these exact fields:
   - **tier** (1-4): Which tier best matches this candidate based on the rubric (company fit FIRST, then other criteria)
   - **score** (0-100): Overall fit score for their assigned tier
   - **reasoning**: Brief explanation (2-3 sentences) citing specific evidence, especially company fit
   - **matching_skills**: List of candidate's skills/experience that match the tier criteria
   - **gaps**: List of missing requirements relative to higher tiers

Respond with a JSON object with these exact fields: tier, score, reasoning, matching_skills, gaps
"""
    return prompt


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
)
async def classify_candidate_with_llm(
    tier_info: TierInfo,
    candidate: dict,
    schema_type: SchemaType = SchemaType.ORIGINAL,
) -> LLMClassificationResponse:
    """Classify a single candidate using LLM with structured output."""
    prompt = create_classification_prompt(tier_info, candidate, schema_type)

    logger.debug("Sending classification request for candidate")

    # Use Structured Outputs with strict mode for reliable schema compliance
    response = await openai_client.beta.chat.completions.parse(
        model="gpt-5-mini",
        reasoning_effort="minimal",
        messages=[
            {
                "role": "system",
                "content": "You are an expert recruiter.",
            },
            {"role": "user", "content": prompt},
        ],
        response_format=LLMClassificationResponse,
    )

    # Get parsed response - OpenAI guarantees it matches the schema
    parsed = response.choices[0].message.parsed
    if not parsed:
        msg = "Empty response from LLM"
        raise ValueError(msg)

    return parsed


async def classify_candidates_batch(
    tier_info: TierInfo,
    candidates: list[dict],
    schema_type: SchemaType = SchemaType.ORIGINAL,
) -> list[tuple[dict, LLMClassificationResponse]]:
    """Classify multiple candidates in batches."""
    logger.info(
        "Classifying %d candidates with LLM (schema: %s)", len(candidates), schema_type
    )

    results = []

    # Process in smaller batches to manage API rate limits
    for i in range(0, len(candidates), LLM_BATCH_SIZE):
        batch = candidates[i : i + LLM_BATCH_SIZE]

        # Process batch concurrently
        import asyncio

        tasks = [
            classify_candidate_with_llm(tier_info, candidate, schema_type)
            for candidate in batch
        ]

        batch_results = await asyncio.gather(*tasks, return_exceptions=True)

        # Pair candidates with results, handle exceptions
        for candidate, result in zip(batch, batch_results, strict=False):
            if isinstance(result, Exception):
                logger.warning(
                    "Failed to classify candidate %s %s: %s",
                    candidate.get("first_name"),
                    candidate.get("last_name"),
                    result,
                )
                # Assign to tier 4 (lowest) on failure
                result = LLMClassificationResponse(
                    tier=4,
                    score=0.0,
                    reasoning="Failed to classify due to error",
                    matching_skills=[],
                    gaps=["Error during classification"],
                )

            results.append((candidate, result))

        logger.info(
            "Classified batch %d-%d/%d",
            i,
            min(i + LLM_BATCH_SIZE, len(candidates)),
            len(candidates),
        )

    return results
