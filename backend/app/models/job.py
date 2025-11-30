"""Database models for jobs and candidate classifications."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


class Job(SQLModel, table=True):
    """Job model for tracking classification jobs."""

    __tablename__ = "job"  # type: ignore[assignment]

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    status: str = Field(
        default="pending"
    )  # pending, processing, completed, failed, cancelled
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    # Celery task tracking
    celery_task_id: str | None = None

    # Job inputs
    csv_filename: str
    schema_type: str | None = None  # CSV schema type: "original" or "stackadapt"
    tier_info: dict[str, Any] = Field(
        default={}, sa_column=Column(JSON)
    )  # Tier definitions with name, title_examples, description, key_indicators
    filter_rules: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON)
    )  # Extracted filtering rules

    # Job outputs
    result_filename: str | None = None
    total_candidates: int | None = None
    filtered_candidates: int | None = None  # Count after rule-based filtering
    tier_distribution: dict[str, int] | None = Field(
        default=None, sa_column=Column(JSON)
    )

    # Progress tracking
    progress: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: str | None = None


class CandidateClassification(SQLModel, table=True):
    """Candidate classification model for storing rule-based filtering and LLM classification results."""

    __tablename__ = "candidate_classification"  # type: ignore[assignment]

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    job_id: UUID = Field(foreign_key="job.id", index=True)

    # Candidate data
    candidate_data: dict[str, Any] = Field(sa_column=Column(JSON))

    # Classification results
    passed_filter: bool = Field(
        default=False
    )  # Whether candidate passed rule-based filtering
    tier: str | None = None  # "tier_1", "tier_2", "tier_3", "tier_4"
    llm_score: float | None = None  # 0-100
    reasoning: str | None = None
    matching_skills: list[str] | None = Field(default=None, sa_column=Column(JSON))
    gaps: list[str] | None = Field(default=None, sa_column=Column(JSON))


# Pydantic models for API validation (without table=True)


class TierDefinition(SQLModel):
    """Definition for a single tier."""

    tier_number: int = Field(ge=1, le=4)
    tier_name: str  # e.g., "Mid-Market Hunters / GTM Builders"
    title_examples: str  # e.g., "Mid-Market AE, Sr. AE"
    description: str
    key_indicators: str  # Pipe-separated list of indicators


class TierInfo(SQLModel):
    """Complete tier information for all 4 tiers."""

    tier_1: TierDefinition
    tier_2: TierDefinition
    tier_3: TierDefinition
    tier_4: TierDefinition | None = (
        None  # Optional, defaults to "Completely irrelevant"
    )


class FilterRules(SQLModel):
    """Extracted filtering rules from tier definitions."""

    # Experience requirements
    min_years_experience: int | None = None
    max_years_experience: int | None = None

    # Title patterns
    include_title_keywords: list[str] = Field(default_factory=list)
    exclude_title_keywords: list[str] = Field(default_factory=list)

    # Skills and keywords
    required_keywords: list[str] = Field(
        default_factory=list
    )  # Must have at least some of these
    exclude_keywords: list[str] = Field(default_factory=list)  # Must not have these

    # Industry/buyer persona
    target_industries: list[str] = Field(default_factory=list)
    target_buyer_personas: list[str] = Field(default_factory=list)


class JobCreate(SQLModel):
    """Schema for creating a new job."""

    csv_filename: str
    tier_info: TierInfo


class JobResponse(SQLModel):
    """Schema for job responses."""

    id: UUID
    status: str
    created_at: datetime
    updated_at: datetime
    csv_filename: str
    total_candidates: int | None = None
    tier_distribution: dict[str, int] | None = None
    progress: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    result_filename: str | None = None


class ProgressUpdate(SQLModel):
    """Schema for progress updates via SSE."""

    job_id: UUID
    status: str
    percentage: float
    stage: str  # "embedding_filtering" or "llm_classification"
    processed: int
    total: int
    message: str | None = None


class LLMClassificationResponse(SQLModel):
    """Schema for LLM classification response."""

    tier: int = Field(ge=1, le=4)
    score: float = Field(ge=0.0, le=100.0)
    reasoning: str
    matching_skills: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
