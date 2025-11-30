-- Migration: Add celery_task_id field to job table for task cancellation support
-- Date: 2025-10-24
-- Description: Add celery_task_id column to track Celery tasks for cancellation

-- Add celery_task_id column to job table
ALTER TABLE job ADD COLUMN IF NOT EXISTS celery_task_id VARCHAR(255);

-- Create index for faster lookups by celery_task_id
CREATE INDEX IF NOT EXISTS idx_job_celery_task_id ON job(celery_task_id);

-- Migration complete
