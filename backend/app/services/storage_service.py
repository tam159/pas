"""Storage service for file operations (local and S3)."""

import asyncio
from pathlib import Path
from uuid import UUID

import aiofiles
from fastapi import UploadFile

from app.core.config import settings

# Thread lock for file operations
_file_lock = asyncio.Lock()


async def save_uploaded_file(file: UploadFile, job_id: UUID) -> str:
    """Save uploaded file to local storage."""
    async with _file_lock:
        upload_dir = Path(settings.upload_dir)
        upload_dir.mkdir(parents=True, exist_ok=True)

        # Generate unique filename
        filename = f"{job_id}_{file.filename}"
        file_path = upload_dir / filename

        # Save file
        async with aiofiles.open(file_path, "wb") as f:
            content = await file.read()
            await f.write(content)

        return filename


async def get_file_path(filename: str) -> Path:
    """Get full path to a stored file."""
    return Path(settings.upload_dir) / filename


async def save_results_file(
    job_id: UUID, content: bytes, original_filename: str
) -> str:
    """Save classification results to local storage."""
    async with _file_lock:
        upload_dir = Path(settings.upload_dir)
        upload_dir.mkdir(parents=True, exist_ok=True)

        # Generate results filename
        result_filename = f"{job_id}_results_{original_filename}"
        file_path = upload_dir / result_filename

        # Save file
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(content)

        return result_filename


async def generate_download_url(filename: str) -> str:
    """Generate download URL for a file (local path for now)."""
    # For POC: return relative path
    # For production: generate S3 pre-signed URL
    return f"/api/jobs/download/{filename}"


# Future S3 support (commented for reference)
# import boto3
# from botocore.config import Config
#
# def get_s3_client():
#     """Get S3 client."""
#     return boto3.client(
#         's3',
#         config=Config(signature_version='s3v4'),
#         region_name=settings.aws_region
#     )
#
# async def save_to_s3(file_path: Path, s3_key: str) -> str:
#     """Upload file to S3."""
#     s3 = get_s3_client()
#     with open(file_path, 'rb') as f:
#         s3.upload_fileobj(f, settings.s3_bucket, s3_key)
#     return s3_key
#
# async def generate_s3_presigned_url(s3_key: str, expiration: int = 3600) -> str:
#     """Generate pre-signed URL for S3 object."""
#     s3 = get_s3_client()
#     url = s3.generate_presigned_url(
#         'get_object',
#         Params={'Bucket': settings.s3_bucket, 'Key': s3_key},
#         ExpiresIn=expiration
#     )
#     return url
