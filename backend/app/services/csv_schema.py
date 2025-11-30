"""CSV schema detection and field mapping service."""

import logging
from enum import Enum

logger = logging.getLogger(__name__)


class SchemaType(str, Enum):
    """Supported CSV schema types."""

    ORIGINAL = "original"
    STACKADAPT = "stackadapt"


def detect_schema_from_headers(headers: list[str]) -> SchemaType:
    """
    Detect CSV schema type from column headers.

    Args:
        headers: List of column names from CSV

    Returns:
        SchemaType enum value

    """
    headers_lower = [h.lower() for h in headers]

    # Stackadapt schema has distinct fields like firstName (camelCase) and companyTagline
    stackadapt_indicators = ["firstname", "jobtitle", "companytagline", "linkedinurl"]

    # Original schema has distinct fields like first_name (snake_case) and current_position_started_on
    original_indicators = [
        "first_name",
        "current_position_started_on",
        "previous_position_1",
    ]

    # Count matches for each schema
    stackadapt_matches = sum(1 for ind in stackadapt_indicators if ind in headers_lower)
    original_matches = sum(1 for ind in original_indicators if ind in headers_lower)

    if stackadapt_matches > original_matches:
        logger.info("Detected Stackadapt schema (matches: %d)", stackadapt_matches)
        return SchemaType.STACKADAPT

    logger.info("Detected Original schema (matches: %d)", original_matches)
    return SchemaType.ORIGINAL


def normalize_candidate(row: dict, schema_type: SchemaType) -> dict:
    """
    Normalize candidate data from schema-specific format to standard internal format.

    Standard format uses these field names:
    - first_name, last_name
    - headline
    - current_position (job title)
    - company_name
    - company_description
    - company_industry
    - person_industry
    - person_skills
    - about

    Args:
        row: Raw candidate data dictionary from CSV
        schema_type: Schema type of the input data

    Returns:
        Normalized candidate dictionary with standard field names

    """
    if schema_type == SchemaType.STACKADAPT:
        return _normalize_stackadapt(row)
    return _normalize_original(row)


def _normalize_stackadapt(row: dict) -> dict:
    """
    Normalize Stackadapt schema to standard format.

    Stackadapt schema:
    - firstName, lastName, Headline, jobTitle, companyName
    - companyDescription, companyTagline, companyIndustry, industry, summary

    """
    normalized = {
        # Name fields
        "first_name": row.get("firstName", ""),
        "last_name": row.get("lastName", ""),
        # Title and headline
        "headline": row.get("Headline", ""),
        "current_position": row.get(
            "jobTitle", ""
        ),  # jobTitle is the current position title
        # Company information
        "company_name": row.get("companyName", ""),
        "company_description": row.get("companyDescription", ""),
        "company_industry": row.get("companyIndustry", ""),
        # Person information
        "person_industry": row.get("industry", ""),  # Person's industry
        "person_skills": "",  # Not available in Stackadapt schema
        "about": row.get("summary", ""),  # summary is equivalent to about section
        # Additional fields for compatibility
        "current_position_started_on": "",  # Not available
        "current_position_description": row.get(
            "tagline", ""
        ),  # Use tagline if available
        "company_website": "",  # Not available in this schema
        "person_linkedin_url": row.get("linkedinUrl", ""),
    }

    # Keep all original fields for reference
    normalized.update({f"_original_{k}": v for k, v in row.items()})

    return normalized


def _normalize_original(row: dict) -> dict:
    """
    Normalize original schema to standard format.

    Original schema already uses the standard field names, so this is mostly a pass-through.

    """
    # Original schema already uses standard field names
    # Just ensure all expected fields exist
    normalized = {
        "first_name": row.get("first_name", ""),
        "last_name": row.get("last_name", ""),
        "headline": row.get("headline", ""),
        "current_position": row.get("current_position", ""),
        "company_name": row.get("company_name", ""),
        "company_description": row.get("company_description", ""),
        "company_industry": row.get("company_industry", ""),
        "person_industry": row.get("person_industry", ""),
        "person_skills": row.get("person_skills", ""),
        "about": row.get("about", ""),
        "current_position_started_on": row.get("current_position_started_on", ""),
        "current_position_description": row.get("current_position_description", ""),
        "company_website": row.get("company_website", ""),
        "person_linkedin_url": row.get("person_linkedin_url", ""),
    }

    # Keep all original fields (including position history)
    normalized.update(row)

    return normalized
