import asyncio
import logging
import threading
import time
import uuid
from typing import Dict, List, Optional, Any
from pathlib import Path

from api.schemas import ClipInfo, JobStatusResponse, ProcessRequest
from core.config import OUTPUT_DIR

logger = logging.getLogger(__name__)


class Job:
    """Represents an active or finished processing job."""
    def __init__(
        self,
        job_id: str,
        file_path: str,
        request: ProcessRequest,
    ):
        self.job_id = job_id
        self.file_path = file_path
        self.request = request
        self.session_id: Optional[str] = getattr(request, "session_id", None)
        self.status: str = "queued"
        self.progress: float = 0.0
        self.stage: str = "queued"
        self.clips: List[ClipInfo] = []
        self.tokens_used: int = 0
        self.tokens_remaining: int = 50000
        self.error: Optional[str] = None
        self.error_message: Optional[str] = None
        self.created_at: float = time.time()
        self.updated_at: float = time.time()
        self.live: Optional[Dict[str, Any]] = None

    def to_response(self) -> JobStatusResponse:
        err_msg = self.error_message or self.error
        return JobStatusResponse(
            job_id=self.job_id,
            status=self.status,
            progress=round(self.progress, 1),
            stage=self.stage,
            clips=self.clips,
            tokens_used=self.tokens_used,
            tokens_remaining=self.tokens_remaining,
            error=err_msg,
            error_message=err_msg,
            live=self.live,
        )

    def to_dict(self) -> Dict[str, Any]:
        return self.to_response().model_dump()


class JobManager:
    """
    In-memory thread-safe JobManager.
    Manages job states, clip tracking, and real-time SSE subscriber queues.
    """
    def __init__(self):
        self._jobs: Dict[str, Job] = {}
        self._clip_paths: Dict[str, Path] = {}
        self._subscribers: Dict[str, List[asyncio.Queue]] = {}
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def get_loop(self) -> Optional[asyncio.AbstractEventLoop]:
        if self._loop and self._loop.is_running():
            return self._loop
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            return None

    def create_job(self, file_path: str, request: ProcessRequest) -> Job:
        """Creates and registers a new job."""
        job_id = str(uuid.uuid4())
        job = Job(job_id=job_id, file_path=file_path, request=request)
        with self._lock:
            self._jobs[job_id] = job
            self._subscribers[job_id] = []
        logger.info(f"Created job {job_id} for file {file_path}")
        return job

    def get_job(self, job_id: str) -> Optional[Job]:
        """Fetches a job by ID."""
        with self._lock:
            return self._jobs.get(job_id)

    def find_duplicate_job(
        self,
        session_id: Optional[str],
        target_video: str,
        request: ProcessRequest,
        max_age_completed_sec: float = 300.0,
    ) -> Optional[Job]:
        """
        Safeguard against duplicate job submissions.
        Returns an existing matching Job if an identical (url/file + settings) job
        for this session is currently running or completed within the last 5 minutes.
        """
        now = time.time()
        with self._lock:
            for job in self._jobs.values():
                # Compare session if provided
                job_session = getattr(job.request, "session_id", None) or getattr(job, "session_id", None)
                if session_id and job_session and session_id != job_session:
                    continue

                # Compare target video (URL or file)
                req_url = (getattr(job.request, "url", None) or getattr(job.request, "video_url", None) or "").strip()
                job_target = req_url or job.file_path or getattr(job.request, "file_id", "")
                if job_target != target_video:
                    continue

                # Compare critical settings
                if (
                    job.request.clip_count == request.clip_count
                    and str(job.request.duration) == str(request.duration)
                    and job.request.template == request.template
                    and job.request.subtitle_style == request.subtitle_style
                    and getattr(job.request, "remove_silence", True) == getattr(request, "remove_silence", True)
                ):
                    # 1. Job is currently running
                    if job.status not in ("completed", "failed", "cancelled"):
                        return job

                    # 2. Job completed within the last 5 minutes
                    if job.status == "completed" and (now - job.updated_at) < max_age_completed_sec:
                        return job

        return None

    def list_jobs(self) -> List[Job]:
        """Returns all registered jobs."""
        with self._lock:
            return list(self._jobs.values())

    def register_clip(self, clip: ClipInfo, disk_path: Path) -> None:
        """Associates a clip ID with its concrete file on disk."""
        with self._lock:
            self._clip_paths[clip.id] = Path(disk_path)

    def get_clip_path(self, clip_id: str) -> Optional[Path]:
        """Resolves file path for a given clip ID."""
        with self._lock:
            if clip_id in self._clip_paths:
                p = self._clip_paths[clip_id]
                if p.exists():
                    return p

        # Fallback check in OUTPUT_DIR
        for candidate in (
            OUTPUT_DIR / f"{clip_id}.mp4",
            OUTPUT_DIR / clip_id,
        ):
            if candidate.exists():
                return candidate

        # Fuzzy check in OUTPUT_DIR (e.g. autoshort_{clip_id}.mp4 or files containing clip_id)
        for item in OUTPUT_DIR.glob(f"*{clip_id}*"):
            if item.is_file():
                return item

        return None

    async def broadcast_event(self, job_id: str, event_data: Dict[str, Any]) -> None:
        """Delivers event payload to all active subscriber queues for a job."""
        queues: List[asyncio.Queue] = []
        with self._lock:
            if job_id in self._subscribers:
                queues = list(self._subscribers[job_id])

        for q in queues:
            try:
                # Non-blocking put; if queue full, drop oldest or ignore
                q.put_nowait(event_data)
            except asyncio.QueueFull:
                logger.warning(f"Subscriber queue for job {job_id} is full. Dropping message.")
            except Exception as e:
                logger.debug(f"Failed to put event into queue for job {job_id}: {e}")

    async def update_job(
        self,
        job_id: str,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        stage: Optional[str] = None,
        error: Optional[str] = None,
        error_message: Optional[str] = None,
        clips: Optional[List[ClipInfo]] = None,
        new_clip: Optional[ClipInfo] = None,
        tokens_used: Optional[int] = None,
        tokens_remaining: Optional[int] = None,
    ) -> Optional[Job]:
        """
        Updates job status, stage, progress, or clips, and broadcasts update to SSE subscribers.
        """
        payload: Optional[Dict[str, Any]] = None
        job: Optional[Job] = None

        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None

            if status is not None:
                job.status = status
            if progress is not None:
                job.progress = max(0.0, min(100.0, float(progress)))
            if stage is not None:
                job.stage = stage
            if error is not None:
                job.error = error
            if error_message is not None:
                job.error_message = error_message
            elif error is not None:
                job.error_message = error
            if clips is not None:
                job.clips = clips
            if tokens_used is not None:
                job.tokens_used = tokens_used
            if tokens_remaining is not None:
                job.tokens_remaining = tokens_remaining
            if live is not None:
                job.live = live
            if new_clip is not None:
                # Add if not duplicate
                if not any(c.id == new_clip.id for c in job.clips):
                    job.clips.append(new_clip)

            job.updated_at = time.time()
            payload = job.to_dict()

        if payload:
            await self.broadcast_event(job_id, payload)

        return job

    def sync_update_job(
        self,
        job_id: str,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        stage: Optional[str] = None,
        error: Optional[str] = None,
        error_message: Optional[str] = None,
        clips: Optional[List[ClipInfo]] = None,
        new_clip: Optional[ClipInfo] = None,
        tokens_used: Optional[int] = None,
        tokens_remaining: Optional[int] = None,
        live: Optional[Dict[str, Any]] = None,
    ) -> Optional[Job]:
        """
        Thread-safe synchronous update method called by worker threads/subprocesses.
        Schedules async broadcast on the main event loop if one is active.
        """
        payload: Optional[Dict[str, Any]] = None
        job: Optional[Job] = None

        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None

            if status is not None:
                job.status = status
            if progress is not None:
                job.progress = max(0.0, min(100.0, float(progress)))
            if stage is not None:
                job.stage = stage
            if error is not None:
                job.error = error
            if error_message is not None:
                job.error_message = error_message
            elif error is not None:
                job.error_message = error
            if clips is not None:
                job.clips = clips
            if tokens_used is not None:
                job.tokens_used = tokens_used
            if tokens_remaining is not None:
                job.tokens_remaining = tokens_remaining
            if new_clip is not None:
                if not any(c.id == new_clip.id for c in job.clips):
                    job.clips.append(new_clip)

            job.updated_at = time.time()
            payload = job.to_dict()

        loop = self.get_loop()
        if loop and loop.is_running() and payload:
            try:
                curr_loop = asyncio.get_running_loop()
            except RuntimeError:
                curr_loop = None

            if curr_loop is loop:
                loop.create_task(self.broadcast_event(job_id, payload))
            else:
                asyncio.run_coroutine_threadsafe(self.broadcast_event(job_id, payload), loop)

        return job

    async def mark_job_failed(self, job_id: str, error_message: str) -> Optional[Job]:
        """
        Anti-hang helper: explicitly marks job as failed with exact error message,
        notifying all SSE subscribers immediately to halt client polling.
        """
        return await self.update_job(
            job_id=job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            error=error_message,
            error_message=error_message,
        )

    def sync_mark_job_failed(self, job_id: str, error_message: str) -> Optional[Job]:
        """Synchronous version of mark_job_failed for worker threads."""
        return self.sync_update_job(
            job_id=job_id,
            status="failed",
            progress=100.0,
            stage="Failed",
            error=error_message,
            error_message=error_message,
        )

    def subscribe(self, job_id: str) -> asyncio.Queue:
        """Registers a new SSE listener queue for a job."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        with self._lock:
            if job_id not in self._subscribers:
                self._subscribers[job_id] = []
            self._subscribers[job_id].append(queue)
        logger.debug(f"Client subscribed to job {job_id}")
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue) -> None:
        """Removes an SSE listener queue."""
        with self._lock:
            if job_id in self._subscribers:
                try:
                    self._subscribers[job_id].remove(queue)
                except ValueError:
                    pass
        logger.debug(f"Client unsubscribed from job {job_id}")


# Global singleton instance
job_manager = JobManager()
