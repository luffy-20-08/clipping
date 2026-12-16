import asyncio
import logging
import traceback
from pathlib import Path
from typing import List, Dict, Any

from core.job_manager import Job, job_manager
from core.config import OUTPUT_DIR, UPLOADS_DIR
from api.schemas import ClipInfo

logger = logging.getLogger(__name__)


async def execute_job(job_id: str) -> None:
    """
    Main job executor background worker.
    Delegates to execute_background_task in main.py which wraps execution
    inside strict asyncio.wait_for (10-minute timeout) and anti-hang error handlers.
    """
    try:
        from main import execute_background_task
        await execute_background_task(job_id, timeout=None)
    except Exception as e:
        logger.error(f"Top-level failure in execute_job for {job_id}: {e}\n{traceback.format_exc()}")
        from pipeline.downloader import extract_clean_error
        clean_err = extract_clean_error(e)
        from main import update_job_state
        update_job_state(job_id, status="failed", progress=100.0, stage="Failed", error=clean_err, error_message=clean_err)
        await job_manager.update_job(
            job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            error=clean_err,
            error_message=clean_err,
        )
