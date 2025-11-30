-- Migration: Switch from embedding-based to hybrid rule-based + LLM classification
-- Date: 2025-01-XX
-- Description: Remove embedding fields, add tier_info and filter_rules, rename candidate_vector to candidate_classification

-- Step 1: Drop old candidate_vector table (contains embeddings)
DROP TABLE IF EXISTS candidate_vector CASCADE;

-- Step 2: Create new candidate_classification table (without embeddings)
CREATE TABLE IF NOT EXISTS candidate_classification (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES job(id) ON DELETE CASCADE,
    candidate_data JSONB NOT NULL,
    passed_filter BOOLEAN DEFAULT FALSE,
    tier VARCHAR(20),
    llm_score FLOAT,
    reasoning TEXT,
    matching_skills JSONB,
    gaps JSONB,
    CONSTRAINT fk_job FOREIGN KEY (job_id) REFERENCES job(id) ON DELETE CASCADE
);

-- Create index on job_id for faster queries
CREATE INDEX IF NOT EXISTS idx_candidate_classification_job_id ON candidate_classification(job_id);
CREATE INDEX IF NOT EXISTS idx_candidate_classification_tier ON candidate_classification(tier);
CREATE INDEX IF NOT EXISTS idx_candidate_classification_passed_filter ON candidate_classification(passed_filter);

-- Step 3: Alter job table - remove old columns
ALTER TABLE job DROP COLUMN IF EXISTS job_specs CASCADE;
ALTER TABLE job DROP COLUMN IF EXISTS job_specs_embedding CASCADE;
ALTER TABLE job DROP COLUMN IF EXISTS tier_criteria CASCADE;

-- Step 4: Alter job table - add new columns
ALTER TABLE job ADD COLUMN IF NOT EXISTS tier_info JSONB DEFAULT '{}';
ALTER TABLE job ADD COLUMN IF NOT EXISTS filter_rules JSONB;
ALTER TABLE job ADD COLUMN IF NOT EXISTS filtered_candidates INTEGER;

-- Step 5: Clean up any remaining data
TRUNCATE TABLE job CASCADE;

-- Migration complete
