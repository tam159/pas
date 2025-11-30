"""Service for extracting filtering rules from tier definitions using LLM."""

import logging

from openai import AsyncOpenAI
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.models.job import FilterRules, TierInfo
from app.services.csv_schema import SchemaType

logger = logging.getLogger(__name__)

# Initialize OpenAI client
openai_client = AsyncOpenAI(api_key=settings.openai_api_key)


def create_rule_extraction_prompt(
    tier_info: TierInfo, schema_type: SchemaType = SchemaType.ORIGINAL
) -> str:
    """Create prompt for extracting filtering rules from tier definitions."""
    # Format tier information
    tier_1 = tier_info.tier_1
    tier_2 = tier_info.tier_2
    tier_3 = tier_info.tier_3

    # Determine available fields based on schema
    if schema_type == SchemaType.STACKADAPT:
        field_context = """
Available candidate fields (Stackadapt schema):
- jobTitle: Current job title
- Headline: LinkedIn headline
- companyIndustry: Company's industry
- companyDescription: Description of the company
- summary: Candidate's about/summary section
- industry: Person's industry

NOTE: Position history is NOT available in this schema. Focus on current role only.
"""
    else:
        field_context = """
Available candidate fields (Original schema):
- current_position: Current job title
- headline: LinkedIn headline
- company_industry: Company's industry
- company_description: Description of the company
- about: Candidate's about section
- person_industry: Person's industry
- person_skills: Listed skills
- previous_position_1-18: Position history with descriptions and dates
"""

    prompt = f"""You are an expert at analyzing job tier descriptions and extracting structured filtering rules.

{field_context}

Given the following tier definitions for a candidate classification system, extract filtering rules that will ONLY filter out completely irrelevant candidates (Tier 4). Candidates who might be Tier 1, Tier 2, OR Tier 3 should ALL pass the filter.

TIER 1: {tier_1.tier_name}
Title Examples: {tier_1.title_examples}
Description: {tier_1.description}
Key Indicators: {tier_1.key_indicators}

TIER 2: {tier_2.tier_name}
Title Examples: {tier_2.title_examples}
Description: {tier_2.description}
Key Indicators: {tier_2.key_indicators}

TIER 3: {tier_3.tier_name}
Title Examples: {tier_3.title_examples}
Description: {tier_3.description}
Key Indicators: {tier_3.key_indicators}

CRITICAL PHILOSOPHY:
- **Filter goal**: Remove ONLY Tier 4 (completely irrelevant) candidates, NOT Tier 3
- **Target retention**: 70-80% (only 20-30% filtered out)
- **Tier 3 candidates MUST pass**: Too junior, too senior, or misaligned roles should still pass the filter so the LLM can classify them as Tier 3
- **LLM does the real work**: The LLM will distinguish between Tier 1, 2, and 3 - the filter just removes garbage

Extract the following filtering rules to achieve this:

1. **min_years_experience**: LEAVE NULL. Don't filter by minimum experience - let LLM decide if they're too junior (Tier 3).
2. **max_years_experience**: LEAVE NULL. Don't filter by maximum experience - let LLM decide if they're too senior (Tier 3).
3. **include_title_keywords**: VERY BROAD list of sales-related titles that cover Tier 1, 2, AND 3. Include variations like:
   - Account Executive, AE, Sales Executive, Sales Rep, Account Manager
   - "Sales" (standalone - captures "Enterprise Sales", "Sr. Sales", "Mid-Market Sales", etc.)
   - SDR, BDR (Tier 3 but should pass filter!)
   - Director, VP, Head of Sales (Tier 3 but should pass filter!)
   - Customer Success Manager (might be Tier 3 but should pass filter!)
   - Include both full titles AND partial matches (e.g., "Account Executive", "Enterprise Account Executive", AND just "Sales")
   Make this list INCLUSIVE not EXCLUSIVE. IMPORTANT: Include "Sales" as a standalone keyword to catch "Enterprise Sales", "Commercial Sales", etc.
4. **exclude_title_keywords**: ONLY exclude titles that are completely non-sales (e.g., ["Engineer", "Developer", "Designer", "Analyst", "Consultant", "Operations", "Marketing Manager", "Product Manager"]). DO NOT exclude SDR, BDR, Director, VP, Account Manager - those are Tier 3 and should pass!
5. **required_keywords**: LEAVE EMPTY []. No keyword requirements.
6. **exclude_keywords**: Keywords that indicate Tier 4 when found in CURRENT or RECENT positions (last 3 years).
   - ⚠️ IMPORTANT: These will be checked against CURRENT position, headline, and recent jobs (last 3 years), NOT entire career history
   - Someone with "Senior AE" current role but "cashiering" in skills from 2015 should PASS (historical noise)
   - Only filter if the keyword appears in their CURRENT or RECENT role context
   - Use job-specific terms that indicate current non-sales roles:
     * Retail/service: ["retail clerk", "store manager", "restaurant server", "bartender", "barista", "cashier"]
     * Manual labor: ["warehouse worker", "driver", "delivery", "construction worker", "manual labor"]
     * Healthcare/education: ["nurse", "teacher", "professor", "instructor"]
     * Non-sales corporate: ["data scientist", "machine learning engineer", "software developer", "product analyst"]
   - DO NOT use broad skill keywords like "cashiering" or "food service" - use specific job titles
   - Examples of what should PASS: "Senior AE with 'Cashiering' skill from college job in 2015"
   - Examples of what should FILTER: "Current position: Retail Store Manager" or "Current: Data Scientist"
7. **target_industries**: LEAVE EMPTY [].
8. **target_buyer_personas**: LEAVE EMPTY [].

EXAMPLES OF WHAT SHOULD PASS THE FILTER:
- SDR with 2 years experience (Tier 3 - too junior, but LLM should classify)
- Director of Sales with 15 years (Tier 3 - too senior, but LLM should classify)
- Account Manager in healthcare (Tier 3 - wrong role, but LLM should classify)
- Account Executive in retail banking (Tier 3 - might be misaligned, but LLM should classify)

EXAMPLES OF WHAT SHOULD BE FILTERED OUT:
- Software Engineer (completely non-sales)
- Retail store clerk (not B2B sales)
- Restaurant server (not sales)
- Teacher (not sales)

Return ONLY a JSON object with these exact fields. No additional text.
"""
    return prompt


@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
)
async def extract_filtering_rules(
    tier_info: TierInfo, schema_type: SchemaType = SchemaType.ORIGINAL
) -> FilterRules:
    """Extract filtering rules from tier definitions using LLM."""
    prompt = create_rule_extraction_prompt(tier_info, schema_type)

    logger.info("Extracting filtering rules from tier definitions")

    # Use Structured Outputs with strict mode for reliable schema compliance
    response = await openai_client.beta.chat.completions.parse(
        model="gpt-5",
        reasoning_effort="minimal",
        messages=[
            {
                "role": "system",
                "content": "You are an expert at extracting structured filtering rules from job descriptions.",
            },
            {"role": "user", "content": prompt},
        ],
        response_format=FilterRules,
    )

    # Get parsed response - OpenAI guarantees it matches the schema
    filter_rules = response.choices[0].message.parsed
    if not filter_rules:
        msg = "Empty response from LLM"
        raise ValueError(msg)

    logger.info("Successfully extracted filtering rules: %s", filter_rules)

    return filter_rules
