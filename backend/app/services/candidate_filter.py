"""Service for rule-based candidate filtering."""

import logging
import re
from datetime import datetime

from app.models.job import FilterRules

logger = logging.getLogger(__name__)


def extract_years_of_experience(candidate: dict) -> int | None:
    """Extract years of experience from candidate position dates."""
    try:
        # Try to get current position start date
        current_start = candidate.get("current_position_started_on")
        if current_start:
            # Parse date (format: YYYY-MM-DD or YYYY-MM or YYYY)
            year_match = re.match(r"(\d{4})", str(current_start))
            if year_match:
                start_year = int(year_match.group(1))
                current_year = datetime.utcnow().year
                years = current_year - start_year

                # Add previous experience if available
                for i in range(1, 6):  # Check up to 5 previous positions
                    prev_started = candidate.get(f"previous_position_{i}_started_on")
                    prev_ended = candidate.get(f"previous_position_{i}_ended_on")

                    if prev_started and prev_ended:
                        start_match = re.match(r"(\d{4})", str(prev_started))
                        end_match = re.match(r"(\d{4})", str(prev_ended))

                        if start_match and end_match:
                            prev_years = int(end_match.group(1)) - int(
                                start_match.group(1)
                            )
                            years += prev_years

                return years

        return None

    except Exception as e:
        logger.debug("Error extracting years of experience: %s", e)
        return None


def match_keywords(text: str, keywords: list[str]) -> bool:
    """Check if any keyword matches in the text (case-insensitive)."""
    if not text or not keywords:
        return False

    text_lower = text.lower()
    return any(keyword.lower() in text_lower for keyword in keywords)


def match_any_keywords(text: str, keywords: list[str]) -> bool:
    """Check if at least one keyword matches in the text (case-insensitive)."""
    if not keywords:
        return True  # No requirements means pass

    if not text:
        return False

    text_lower = text.lower()
    return any(keyword.lower() in text_lower for keyword in keywords)


def extract_recent_job_titles(candidate: dict, max_years_ago: int = 3) -> list[str]:
    """
    Extract job titles from positions within the last N years.

    Args:
        candidate: Candidate data dictionary
        max_years_ago: Maximum years ago to consider (default: 3)

    Returns:
        List of recent job titles

    """
    current_year = datetime.utcnow().year
    recent_jobs = []

    for i in range(1, 19):  # Check up to 18 previous positions
        title = candidate.get(f"previous_position_{i}", "")
        ended_on = candidate.get(f"previous_position_{i}_ended_on", "")

        if title and ended_on:
            # Parse year from ended_on (format: YYYY-MM-DD or YYYY-MM or YYYY)
            year_match = re.match(r"(\d{4})", str(ended_on))
            if year_match:
                ended_year = int(year_match.group(1))
                if (current_year - ended_year) <= max_years_ago:
                    recent_jobs.append(str(title))

    return recent_jobs


def is_sales_related_position(text: str) -> bool:
    """
    Check if text contains sales-related keywords.

    Args:
        text: Text to check (typically current_position or headline)

    Returns:
        True if text contains sales keywords, False otherwise

    """
    if not text:
        return False

    text_lower = text.lower()
    sales_keywords = [
        "account executive",
        "ae ",
        " ae",
        "sales",
        "account manager",
        "business development",
        "revenue",
        "sdr",
        "bdr",
        "customer success",
        "enterprise account",
        "commercial account",
        "strategic account",
        "sales development",
        "business development representative",
        "sales representative",
        "sales director",
        "vp of sales",
        "head of sales",
        "chief revenue officer",
        "cro",
    ]

    return any(kw in text_lower for kw in sales_keywords)


def apply_filter_rules(candidate: dict, filter_rules: FilterRules) -> bool:
    """
    Apply filtering rules to a candidate.

    Returns:
        True if candidate passes the filter (should be included)
        False if candidate should be filtered out

    """
    # Extract candidate information
    headline = str(candidate.get("headline", ""))
    current_position = str(candidate.get("current_position", ""))
    skills = str(candidate.get("person_skills", ""))
    industry = str(candidate.get("person_industry", ""))
    about = str(candidate.get("about", ""))
    company_industry = str(candidate.get("company_industry", ""))

    # Combine all text fields for comprehensive keyword matching
    combined_text = (
        f"{headline} {current_position} {skills} {industry} {about} {company_industry}"
    )

    # Log candidate being evaluated (for debugging)
    candidate_name = (
        f"{candidate.get('first_name', '')} {candidate.get('last_name', '')}".strip()
    )
    if candidate_name:
        logger.debug(
            "Evaluating candidate: %s | Current: %s | Headline: %s",
            candidate_name,
            current_position[:50] if current_position else "N/A",
            headline[:50] if headline else "N/A",
        )

    # 1. Check years of experience (OPTIONAL - typically should be null)
    # NOTE: We generally don't filter by years - let LLM classify too junior/senior as Tier 3
    years_exp = extract_years_of_experience(candidate)
    if years_exp is not None:
        if (
            filter_rules.min_years_experience
            and years_exp < filter_rules.min_years_experience
        ):
            logger.debug(
                "Filtered out: Too little experience (%d years) - WARNING: This should typically be handled by LLM as Tier 3",
                years_exp,
            )
            return False

        if (
            filter_rules.max_years_experience
            and years_exp > filter_rules.max_years_experience
        ):
            logger.debug(
                "Filtered out: Too much experience (%d years) - WARNING: This should typically be handled by LLM as Tier 3",
                years_exp,
            )
            return False

    # 2. Check excluded title keywords
    if filter_rules.exclude_title_keywords:
        title_text = f"{headline} {current_position}"
        if match_keywords(title_text, filter_rules.exclude_title_keywords):
            logger.debug("Filtered out: Excluded title keyword found")
            return False

    # 3. Check excluded keywords with temporal weighting
    # Strategy: Only filter if exclude_keywords appear in CURRENT/RECENT context,
    # not in historical jobs/skills from 5+ years ago
    if filter_rules.exclude_keywords:
        # PRIMARY FIELDS: Current role context (high signal for filtering)
        primary_text = f"{headline} {current_position}"

        # RECENT JOB HISTORY: Last 3 years (medium signal)
        recent_jobs = extract_recent_job_titles(candidate, max_years_ago=3)
        recent_jobs_text = " ".join(recent_jobs)

        # HISTORICAL FIELDS: Skills and about section (low signal - may contain noise)
        historical_text = f"{skills} {about}"

        # Check if exclude_keywords match in PRIMARY fields (current role/headline)
        if match_keywords(primary_text, filter_rules.exclude_keywords):
            logger.debug(
                "Filtered out: Excluded keyword found in CURRENT position/headline: '%s'",
                primary_text[:100],
            )
            return False

        # Check if exclude_keywords match in RECENT job history (last 3 years)
        if recent_jobs_text and match_keywords(
            recent_jobs_text, filter_rules.exclude_keywords
        ):
            logger.debug(
                "Filtered out: Excluded keyword found in recent job history (last 3 years): %s",
                recent_jobs[:3],
            )
            return False

        # Check HISTORICAL fields ONLY if current position is NOT sales-related
        # Rationale: If someone is currently a "Senior AE", ignore that they had
        # "Cashier" or "Food Server" in their skills from college jobs (2015-2019)
        if not is_sales_related_position(primary_text):
            if match_keywords(historical_text, filter_rules.exclude_keywords):
                logger.debug(
                    "Filtered out: Excluded keyword in skills/about AND current position is NOT sales-related"
                )
                return False
        else:
            # Current role is sales-related - don't filter based on historical keywords
            logger.debug(
                "Current role is sales-related (%s) - ignoring exclude_keywords in historical fields (skills/about)",
                current_position[:50] if current_position else "N/A",
            )

    # 4. Check included title keywords (at least one must match if specified)
    if filter_rules.include_title_keywords:
        title_text = f"{headline} {current_position}"
        if not match_any_keywords(title_text, filter_rules.include_title_keywords):
            logger.debug("Filtered out: No included title keyword found")
            return False

    # 5. Check required keywords (at least one must match if specified)
    # NOTE: This is now optional - only filter if the list is non-empty
    if filter_rules.required_keywords:
        if not match_any_keywords(combined_text, filter_rules.required_keywords):
            logger.debug("Filtered out: No required keyword found")
            return False

    # 6. Check target industries (OPTIONAL - skip if industry fields are empty)
    # Only filter out if we have industry data AND none of it matches
    if filter_rules.target_industries:
        industry_text = f"{industry} {company_industry}".strip()
        # Only apply filter if candidate has industry data
        if industry_text and industry_text != "nan":
            if not match_any_keywords(industry_text, filter_rules.target_industries):
                logger.debug("Filtered out: No target industry match")
                return False
        # If no industry data, we skip this filter (pass by default)

    # 7. Check target buyer personas (OPTIONAL - rarely effective, skip in most cases)
    # This filter is typically not useful since personas aren't in LinkedIn profiles
    # We keep it for backwards compatibility but make it very lenient
    if filter_rules.target_buyer_personas:
        # Look for buyer personas in about section and current position description
        persona_text = (
            f"{about} {candidate.get('current_position_description', '')}".strip()
        )
        # Only apply if we have substantial text to search (>50 chars)
        if persona_text and len(persona_text) > 50:
            if not match_any_keywords(persona_text, filter_rules.target_buyer_personas):
                logger.debug(
                    "Filtered out: No target buyer persona match (optional filter)"
                )
                return False
        # If no sufficient text, skip this filter (pass by default)

    # Passed all filters
    return True


def filter_candidates(
    candidates: list[dict],
    filter_rules: FilterRules,
) -> tuple[list[dict], list[dict]]:
    """
    Filter candidates based on rules.

    Returns:
        Tuple of (passed_candidates, filtered_out_candidates)

    """
    passed = []
    filtered_out = []

    for candidate in candidates:
        if apply_filter_rules(candidate, filter_rules):
            passed.append(candidate)
        else:
            filtered_out.append(candidate)

    retention_pct = (len(passed) / len(candidates) * 100) if candidates else 0

    logger.info(
        "Filtering complete: %d passed, %d filtered out (%.1f%% retention)",
        len(passed),
        len(filtered_out),
        retention_pct,
    )

    # Warn if retention is outside expected range
    # Target: 70-80% retention (filter out only ~20-30% Tier 4 candidates)
    if retention_pct < 60:
        logger.warning(
            "⚠️  LOW RETENTION RATE (%.1f%%)! Filter may be too strict - you're likely filtering out Tier 3 candidates.\n"
            "Remember: Filter should ONLY remove Tier 4 (completely irrelevant). Target retention: 70-80%%.\n"
            "Consider:\n"
            "  - Setting min_years_experience and max_years_experience to null (let LLM handle)\n"
            "  - Setting required_keywords to [] (empty)\n"
            "  - Setting target_industries to [] (empty)\n"
            "  - Setting target_buyer_personas to [] (empty)\n"
            "  - Expanding include_title_keywords to include SDR, BDR, Director, VP, Account Manager\n"
            "  - Only excluding truly non-sales roles (Engineer, Designer, etc.)\n"
            "Current rules: %s",
            retention_pct,
            filter_rules,
        )
    elif retention_pct > 90:
        logger.warning(
            "⚠️  HIGH RETENTION RATE (%.1f%%)! Filter may be too lenient - not filtering enough Tier 4.\n"
            "Target retention: 70-80%%. You're currently passing too many irrelevant candidates.\n"
            "Consider:\n"
            "  - Adding more exclude_title_keywords for completely non-sales roles\n"
            "  - Adding exclude_keywords for clearly irrelevant industries\n"
            "Current rules: %s",
            retention_pct,
            filter_rules,
        )
    else:
        logger.info(
            "✅ GOOD RETENTION RATE (%.1f%%)! Within target range of 70-80%%.",
            retention_pct,
        )

    return passed, filtered_out
