-- Migration: Add schema_type field to job table
-- Description: Adds schema_type column to support multiple CSV schemas (original, stackadapt)

ALTER TABLE job ADD COLUMN IF NOT EXISTS schema_type VARCHAR(50);

-- Set default value for existing rows
UPDATE job SET schema_type = 'original' WHERE schema_type IS NULL;

COMMENT ON COLUMN job.schema_type IS 'CSV schema type: "original" or "stackadapt"';
