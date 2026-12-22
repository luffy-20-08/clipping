import asyncio
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Optional, Dict, Any

import aiofiles
from fastapi import APIRouter, Body, File, Form, HTTPException, Header, Request, UploadFile, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from sse_starlette.sse import EventSourceResponse

from api.schemas import (
    ClipInfo,
    JobStatusResponse,
    ProcessRequest,
    ProcessResponse,
    RegisterPathRequest,
    DownloadUrlRequest,
    ReelsAgentRequest,
    ReelsAnalysisRunRequest,
    RuleActionRequest,
    UploadResponse,
)
from core.config import UPLOADS_DIR, OUTPUT_DIR
from core.hardware import get_system_info
from core.job_manager import job_manager
from core.worker import execute_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["Hookline API"])

# Cache of registered upload files: file_id -> Path
_UPLOADED_FILES: Dict[str, Path] = {}
VALID_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv", ".wmv", ".m4v"}


def _resolve_file_path(file_id: Optional[str], file_path: Optional[str]) -> Path:
    """Finds and validates target video file on local filesystem."""
    # 1. Direct path
    if file_path:
        p = Path(file_path).resolve()
        if p.exists() and p.is_file():
            return p
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Specified file_path does not exist or is not a file: {file_path}",
        )

    # 2. File ID in memory cache
    if file_id and file_id in _UPLOADED_FILES:
        p = _UPLOADED_FILES[file_id]
        if p.exists() and p.is_file():
            return p

    # 3. Search storage/uploads for matching file_id prefix
    if file_id:
        for match in UPLOADS_DIR.glob(f"{file_id}*"):
            if match.is_file():
                _UPLOADED_FILES[file_id] = match
                return match

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Neither a valid file_path nor a recognized file_id was provided.",
    )


# ==============================================================================
# Upload & File Registration
# ==============================================================================


@router.post("/upload", response_model=UploadResponse)
async def upload_video(file: UploadFile = File(...)):
    """
    Receives video file upload and streams it to storage/uploads/{file_id}_{filename}.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="Uploaded file missing filename")

    file_id = str(uuid.uuid4())
    safe_name = Path(file.filename).name
    ext = Path(safe_name).suffix.lower()

    if ext and ext not in VALID_VIDEO_EXTENSIONS:
        logger.warning(f"File {safe_name} extension {ext} not in typical video list, allowing anyway.")

    dest_path = UPLOADS_DIR / f"{file_id}_{safe_name}"
    size_bytes = 0

    try:
        async with aiofiles.open(dest_path, "wb") as out_file:
            while chunk := await file.read(1024 * 1024):  # 1MB chunks
                size_bytes += len(chunk)
                await out_file.write(chunk)
    except Exception as e:
        if dest_path.exists():
            dest_path.unlink(missing_ok=True)
        logger.error(f"Failed to stream upload {file.filename}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to store uploaded file: {str(e)}")
    finally:
        await file.close()

    _UPLOADED_FILES[file_id] = dest_path
    logger.info(f"Uploaded file {safe_name} ({size_bytes} bytes) saved to {dest_path}")

    return UploadResponse(
        file_id=file_id,
        file_path=str(dest_path),
        filename=safe_name,
        size_bytes=size_bytes,
    )


@router.post("/register-path", response_model=UploadResponse)
async def register_local_path(body: RegisterPathRequest):
    """
    Validates that a local disk path exists and is a valid video file,
    registering it for immediate processing without re-uploading.
    """
    path_str = body.file_path.strip().strip('"').strip("'")
    p = Path(path_str).resolve()

    if not p.exists() or not p.is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File does not exist or is not a regular file: {path_str}",
        )

    ext = p.suffix.lower()
    if ext not in VALID_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Must be a video file ({', '.join(VALID_VIDEO_EXTENSIONS)})",
        )

    file_id = str(uuid.uuid4())
    _UPLOADED_FILES[file_id] = p
    size_bytes = p.stat().st_size

    logger.info(f"Registered local path {p} as file_id={file_id} ({size_bytes} bytes)")
    return UploadResponse(
        file_id=file_id,
        file_path=str(p),
        filename=p.name,
        size_bytes=size_bytes,
    )


# ==============================================================================
# Job Processing & Status
# ==============================================================================


@router.post("/download-url", response_model=UploadResponse)
async def download_video_url(body: DownloadUrlRequest):
    """
    Downloads online stream from YouTube, Twitch, or Kick via yt-dlp
    and registers it as a staged video in storage/uploads/.
    """
    url = body.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Please provide a valid video URL")

    try:
        from pipeline.downloader import download_stream_video
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(
            None,
            lambda: download_stream_video(url, output_dir=UPLOADS_DIR)
        )
        file_id = f"url_{uuid.uuid4().hex[:12]}"
        p = Path(res["file_path"])
        _UPLOADED_FILES[file_id] = p
        return UploadResponse(
            file_id=file_id,
            file_path=str(p),
            filename=res.get("title") or p.name,
            size_bytes=res.get("file_size") or p.stat().st_size,
        )
    except Exception as e:
        logger.error(f"Failed to download video from URL '{url}': {e}")
        raise HTTPException(status_code=400, detail=f"Failed to download stream: {str(e)}")


@router.post("/process", response_model=ProcessResponse)
async def process_video(request: ProcessRequest, raw_request: Request):
    """
    Creates a new processing job with the specified configuration,
    launches background worker pipeline, and returns the job_id.
    Accepts either an uploaded file, local file path, or YouTube/Twitch/Kick URL.
    Safeguards against duplicate submissions within the same session.
    """
    url_target = (getattr(request, "url", None) or getattr(request, "video_url", None) or "").strip()

    if url_target:
        # URL ingestion flow: worker will download video if needed
        target_path_str = ""
        target_video = url_target
    else:
        # File / local path flow
        target_path = _resolve_file_path(request.file_id, request.file_path)
        target_path_str = str(target_path)
        target_video = target_path_str or getattr(request, "file_id", "")

    # Extract session ID from request or header or client host
    session_id = request.session_id or raw_request.headers.get("x-session-id")
    if not session_id and raw_request.client:
        session_id = raw_request.client.host
    if session_id:
        request.session_id = session_id

    # Deduplication safeguard: reject duplicate job if identical job is in flight or completed in last 5m
    existing_job = job_manager.find_duplicate_job(
        session_id=session_id,
        target_video=target_video,
        request=request,
        max_age_completed_sec=300.0,
    )
    if existing_job:
        logger.warning(
            f"Rejecting duplicate /api/process submission for session '{session_id}': "
            f"identical job {existing_job.job_id} is already {existing_job.status}. "
            f"Returning existing job_id."
        )
        return ProcessResponse(job_id=existing_job.job_id)

    # Resolve chat log if provided via ID or path
    if request.chat_file_id and not request.chat_log_path:
        for match in UPLOADS_DIR.glob(f"{request.chat_file_id}*"):
            if match.is_file():
                request.chat_log_path = str(match)
                break

    # Create job in JobManager
    job = job_manager.create_job(file_path=target_path_str, request=request)

    # Launch background executor
    task = asyncio.create_task(execute_job(job.job_id))
    _JOB_TASKS[job.job_id] = task
    task.add_done_callback(lambda _t, jid=job.job_id: _JOB_TASKS.pop(jid, None))
    logger.info(f"Queued background processing for job_id={job.job_id} (url={url_target or 'None'}, session={session_id or 'none'})")

    return ProcessResponse(job_id=job.job_id)


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    """Returns current state and generated clips for a given job ID."""
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return job.to_response()


@router.post("/cookies/test")
async def test_cookies(payload: Dict[str, Any] = Body(...)):
    """Settings 'Test' button: can this browser's YouTube sign-in be used? (counts only, no values)"""
    import asyncio
    from pipeline.downloader import test_browser_cookies
    browser = str(payload.get("browser") or "")
    try:
        return await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(
            None, lambda: test_browser_cookies(browser)), timeout=60)
    except asyncio.TimeoutError:
        return {"ok": False, "signed_in": False,
                "message": f"Reading {browser} cookies took too long. Close the browser and test again."}


@router.get("/live")
async def list_live_sessions():
    """
    Live sessions since the backend started, newest first: still recording (status
    live_recording, several can run at once) and finished ones, with their `live` stats.
    """
    from core.clip_library import job_label

    out = []
    for job in sorted(job_manager.list_jobs(), key=lambda j: j.created_at, reverse=True):
        if job.status != "live_recording" and not job.live:
            continue
        req = job.request
        out.append({
            **job.to_response().model_dump(),
            "url": getattr(req, "url", None) or getattr(req, "video_url", None) or "",
            "title": job_label(job.job_id) or "",
            "started_at": job.created_at,
        })
    return {"sessions": out}


@router.get("/videos")
async def list_video_jobs():
    """
    Normal (not live) clipping jobs since the backend started, newest first (Videos page):
    running, waiting in line (status queued; a few run at once, see main.VIDEO_SLOTS),
    finished and failed, with their clips.
    """
    from core.clip_library import job_label

    out = []
    for job in sorted(job_manager.list_jobs(), key=lambda j: j.created_at, reverse=True):
        if job.status == "live_recording" or job.live:
            continue
        req = job.request
        url = getattr(req, "url", None) or getattr(req, "video_url", None) or ""
        name = Path(job.file_path).name if job.file_path else url
        out.append({
            **job.to_response().model_dump(),
            "url": url,
            "file_name": Path(job.file_path).name if job.file_path else "",
            "title": job_label(job.job_id) or name,
            "started_at": job.created_at,
            "updated_at": job.updated_at,
        })
    return {"videos": out}


# Running clipping tasks by job id, so a normal video can be cancelled (Videos page).
_JOB_TASKS: Dict[str, "asyncio.Task[Any]"] = {}


@router.post("/jobs/{job_id}/cancel")
async def cancel_video_job(job_id: str):
    """
    Cancels a normal (not live) video: a waiting one leaves the line at once, a running one
    stops after its current step (an FFmpeg cut or render already running finishes in the
    background, its result is thrown away). Clips finished before stay in the library.
    Live sessions use /stop, which still saves their pending clips.
    """
    from main import mark_cancelled
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    if job.status == "live_recording" or job.live:
        raise HTTPException(status_code=409, detail="This is a live session. Use Stop & finish on the Live Streams page.")
    if job.status in ("completed", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail=f"This video has already {'finished' if job.status == 'completed' else 'failed' if job.status == 'failed' else 'been cancelled'}.")
    mark_cancelled(job_id)
    task = _JOB_TASKS.get(job_id)
    if task and not task.done():
        task.cancel()
    logger.info(f"Cancelled job {job_id} on the user's request")
    return {"job_id": job_id, "cancelled": True}


@router.post("/jobs/{job_id}/stop")
async def stop_live_job(job_id: str):
    """
    Ends a running live chat-spike session: recording stops, spikes already detected are
    still rendered and saved, the stream recording is deleted, then the job completes.
    """
    from pipeline.live_session import request_stop

    if not job_manager.get_job(job_id):
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    if not request_stop(job_id):
        raise HTTPException(status_code=409, detail="This job is not a running live session.")
    return {"job_id": job_id, "stopping": True}


@router.get("/jobs/{job_id}/events")
async def stream_job_events(job_id: str, request: Request):
    """
    SSE endpoint streaming real-time status updates as JSON until job completes or fails.
    Uses EventSourceResponse from sse-starlette.
    """
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")

    queue = job_manager.subscribe(job_id)

    async def event_generator():
        try:
            # Send initial current status immediately
            current = job_manager.get_job(job_id)
            if current:
                yield {
                    "event": "status",
                    "data": json.dumps(current.to_dict()),
                }
                if current.status in ("completed", "failed", "cancelled"):
                    return

            while True:
                # Check for client disconnect
                if await request.is_disconnected():
                    logger.debug(f"Client disconnected from SSE stream for job {job_id}")
                    break

                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    data_str = json.dumps(payload) if isinstance(payload, dict) else str(payload)
                    yield {
                        "event": "status",
                        "data": data_str,
                    }

                    if isinstance(payload, dict) and payload.get("status") in ("completed", "failed", "cancelled"):
                        break
                except asyncio.TimeoutError:
                    # Send keepalive ping comment to maintain HTTP connection through proxies
                    yield {"comment": "keepalive"}

        finally:
            job_manager.unsubscribe(job_id, queue)

    return EventSourceResponse(event_generator())


# ==============================================================================
# Clip Streaming & Downloading
# ==============================================================================


_POSTER_SLOTS = None


@router.get("/clips/{clip_id}/poster")
async def clip_poster(clip_id: str):
    """
    A small still frame (360 px wide, no text) for the clip's card in the gallery. The gallery
    shows these instead of one <video> per card: hundreds of video elements each opened a stream
    request and the clip being watched stalled behind them. Cached per clip file version.
    """
    import asyncio
    import hashlib
    import subprocess
    from fastapi.responses import FileResponse
    from core.config import STORAGE_DIR
    global _POSTER_SLOTS
    file_path = job_manager.get_clip_path(clip_id)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
    st = file_path.stat()
    folder = STORAGE_DIR / "posters"
    folder.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{file_path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:20]
    out = folder / f"{key}.jpg"
    if not out.exists():
        if _POSTER_SLOTS is None:
            _POSTER_SLOTS = asyncio.Semaphore(2)     # a page of new cards must not hog the CPU
        async with _POSTER_SLOTS:
            if not out.exists():
                def grab(at: float) -> bool:
                    tmp = out.with_suffix(".part.jpg")
                    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", str(file_path),
                                    "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4", str(tmp)],
                                   capture_output=True, timeout=30)
                    if tmp.exists() and tmp.stat().st_size > 0:
                        tmp.replace(out)
                        return True
                    return False
                loop = asyncio.get_running_loop()
                # a frame a little way in (past any opening title), else the very first one
                if not await loop.run_in_executor(None, lambda: grab(2.0)):
                    await loop.run_in_executor(None, lambda: grab(0.0))
    if not out.exists():
        raise HTTPException(status_code=404, detail="Could not read a frame from this clip")
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=604800"})


@router.get("/clips/{clip_id}/stream")
async def stream_clip(clip_id: str, range: Optional[str] = Header(None)):
    """
    Streams video file with HTTP 206 Partial Content (Range header) support
    enabling smooth HTML5 video player scrubbing and instant playback.
    """
    file_path = job_manager.get_clip_path(clip_id)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")

    file_size = file_path.stat().st_size
    if file_size == 0:
        raise HTTPException(status_code=404, detail="Clip file is empty")

    chunk_size = 1024 * 1024  # 1MB chunk

    if range:
        # Parse Range header: e.g. "bytes=0-1048576" or "bytes=1048576-"
        try:
            range_str = range.strip().replace("bytes=", "")
            parts = range_str.split("-")
            start = int(parts[0]) if parts[0] else 0
            end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
            end = min(end, file_size - 1)
        except Exception:
            start = 0
            end = file_size - 1

        content_length = (end - start) + 1

        def range_iter():
            with open(file_path, "rb") as f:
                f.seek(start)
                bytes_remaining = content_length
                while bytes_remaining > 0:
                    read_len = min(chunk_size, bytes_remaining)
                    chunk = f.read(read_len)
                    if not chunk:
                        break
                    bytes_remaining -= len(chunk)
                    yield chunk

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": "video/mp4",
        }
        return StreamingResponse(range_iter(), status_code=206, headers=headers)

    # Full content response
    def full_iter():
        with open(file_path, "rb") as f:
            while chunk := f.read(chunk_size):
                yield chunk

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(file_size),
        "Content-Type": "video/mp4",
    }
    return StreamingResponse(full_iter(), status_code=200, headers=headers)


@router.get("/clips/{clip_id}/download")
async def download_clip(clip_id: str):
    """
    Serves video file as an attachment download: autoshort_{clip_id}.mp4.
    """
    file_path = job_manager.get_clip_path(clip_id)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")

    download_name = f"autoshort_{clip_id}.mp4"
    return FileResponse(
        path=str(file_path),
        media_type="video/mp4",
        filename=download_name,
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )


# ==============================================================================
# System Status & Health
# ==============================================================================


@router.get("/system/status")
async def get_system_status():
    """
    Returns detected hardware capabilities and dependencies:
    - FFmpeg availability and encoders
    - GPU acceleration (CUDA / NVENC)
    - Ollama local LLM service status
    Probing runs FFmpeg / nvidia-smi / Ollama (seconds), so it is cached for a minute and runs
    off the event loop: it must never stall SSE feeds of running live sessions.
    """
    import time as _time

    now = _time.time()
    cached = _SYSTEM_STATUS_CACHE.get("data")
    if cached and now - _SYSTEM_STATUS_CACHE.get("at", 0) < 60:
        return cached
    data = await asyncio.get_running_loop().run_in_executor(None, get_system_info)
    _SYSTEM_STATUS_CACHE.update(data=data, at=now)
    return data


_SYSTEM_STATUS_CACHE: Dict[str, Any] = {}


@router.get("/health")
async def health_check():
    """Simple API health check endpoint."""
    return {"status": "ok", "service": "Hookline API"}


# ==============================================================================
# Simulated SaaS Tokens & Chat Upload Endpoints
# ==============================================================================


@router.get("/tokens", response_model=Dict[str, Any])
async def get_token_status():
    """Returns simulated SaaS token quota and usage statistics."""
    from core.token_tracker import token_tracker
    return token_tracker.get_status()


@router.post("/tokens/refill", response_model=Dict[str, Any])
async def refill_token_status():
    """Refills simulated token quota (+50,000 free tokens)."""
    from core.token_tracker import token_tracker
    return token_tracker.refill(50_000)


@router.post("/upload-chat", response_model=UploadResponse)
async def upload_chat_log(file: UploadFile = File(...)):
    """Uploads an optional Twitch or YouTube chat log file (.json or .txt)."""
    file_id = f"chat_{uuid.uuid4().hex[:12]}"
    safe_name = Path(file.filename or "chat.txt").name
    dest = UPLOADS_DIR / f"{file_id}_{safe_name}"

    size_bytes = 0
    try:
        async with aiofiles.open(dest, "wb") as f_out:
            while chunk := await file.read(1024 * 1024):
                size_bytes += len(chunk)
                await f_out.write(chunk)
    finally:
        await file.close()

    logger.info(f"Saved uploaded chat log: {dest.name} ({size_bytes} bytes)")
    return UploadResponse(
        file_id=file_id,
        file_path=str(dest),
        filename=safe_name,
        size_bytes=size_bytes,
    )


# Screenshots of clip-worthy moments (dashboard "Clip-worthy moments"): the pipeline finds
# each one in the video by frame matching (pipeline/user_moments.py).
MOMENT_SHOTS_DIR = UPLOADS_DIR / "moment_shots"
SHOT_MAX_BYTES = 25 * 1024 * 1024


@router.post("/upload-screenshot", response_model=UploadResponse)
async def upload_moment_screenshot(file: UploadFile = File(...)):
    """Uploads a screenshot of a moment to clip (PNG, JPG, WEBP or BMP)."""
    from pipeline.user_moments import SHOT_EXTS
    safe_name = Path(file.filename or "screenshot.png").name
    ext = Path(safe_name).suffix.lower() or ".png"
    if ext not in SHOT_EXTS:
        await file.close()
        raise HTTPException(status_code=400, detail=f"'{safe_name}' isn't a supported image. Use a PNG, JPG, WEBP or BMP screenshot.")
    MOMENT_SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    file_id = f"shot_{uuid.uuid4().hex[:12]}"
    dest = MOMENT_SHOTS_DIR / f"{file_id}{ext}"
    size_bytes = 0
    try:
        async with aiofiles.open(dest, "wb") as f_out:
            while chunk := await file.read(1024 * 1024):
                size_bytes += len(chunk)
                if size_bytes > SHOT_MAX_BYTES:
                    break
                await f_out.write(chunk)
    finally:
        await file.close()
    if size_bytes > SHOT_MAX_BYTES:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="That screenshot is over 25 MB. Save it as a JPG or PNG screenshot instead.")
    if size_bytes == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="The screenshot file was empty. Pick it again.")
    logger.info(f"Saved moment screenshot: {dest.name} ({size_bytes} bytes)")
    return UploadResponse(file_id=file_id, file_path=str(dest), filename=safe_name, size_bytes=size_bytes)


# Watermark / channel logo images uploaded from the dashboard. Kept in storage/assets/logos
# (not uploads/) so the saved path in the user's settings keeps working across jobs and restarts.
LOGOS_DIR = UPLOADS_DIR.parent / "assets" / "logos"
LOGO_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
LOGO_MAX_BYTES = 20 * 1024 * 1024


@router.post("/upload-logo", response_model=UploadResponse)
async def upload_logo(file: UploadFile = File(...)):
    """Uploads a watermark / channel logo image (PNG with transparency works best)."""
    safe_name = Path(file.filename or "logo.png").name
    ext = Path(safe_name).suffix.lower()
    if ext not in LOGO_EXTS:
        await file.close()
        raise HTTPException(
            status_code=400,
            detail=f"'{safe_name}' isn't a supported image. Use a PNG (best, keeps transparency), JPG, WEBP or BMP.",
        )
    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    file_id = f"logo_{uuid.uuid4().hex[:12]}"
    # Plain characters only: the path ends up inside a quoted FFmpeg movie= filter, where an
    # apostrophe (e.g. "Speed's logo.png") would end the quote early.
    import re
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(safe_name).stem).strip("_")[:40] or "logo"
    dest = LOGOS_DIR / f"{file_id}_{stem}{ext}"

    size_bytes = 0
    try:
        async with aiofiles.open(dest, "wb") as f_out:
            while chunk := await file.read(1024 * 1024):
                size_bytes += len(chunk)
                if size_bytes > LOGO_MAX_BYTES:
                    break
                await f_out.write(chunk)
    finally:
        await file.close()

    if size_bytes > LOGO_MAX_BYTES:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail="That logo is over 20 MB. Use a smaller image (a 512 px PNG is plenty).")
    if size_bytes == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="The logo file was empty. Pick the image again.")

    logger.info(f"Saved uploaded logo: {dest.name} ({size_bytes} bytes)")
    return UploadResponse(
        file_id=file_id,
        file_path=str(dest),
        filename=safe_name,
        size_bytes=size_bytes,
    )


@router.get("/logos/{name}")
async def get_logo(name: str):
    """Serves an uploaded logo back for the dashboard preview (only files inside storage/assets/logos)."""
    path = (LOGOS_DIR / Path(name).name).resolve()
    if path.parent != LOGOS_DIR.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Logo not found")
    return FileResponse(path)


# ==============================================================================
# Clip library (permanent; only the user deletes)
# ==============================================================================
@router.get("/library/export.csv")
async def export_post_log():
    """
    The clip library as a post log / scoreboard (columns from the user's GTA 6 clipping playbook):
    what the app knows is filled in (id, date, length, opening line, credit); the view and
    engagement columns are left blank for the user to fill in after posting.
    """
    import csv
    import io
    import re as _re
    from datetime import datetime as _dt
    from core.clip_library import list_clips
    cols = ["post_id", "date", "time", "platform", "pillar", "format", "hook", "length_sec", "credit",
            "views_12h", "views_24h", "views_72h", "likes", "reposts_or_shares", "replies_or_comments",
            "saves_or_bookmarks", "followers_at_read", "new_follows", "test_name", "notes"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    for c in sorted(list_clips(), key=lambda m: m.get("created_at", "")):
        try:
            made = _dt.fromisoformat(c.get("created_at", ""))
        except ValueError:
            made = None
        label = str(c.get("job_label") or "")
        if label.startswith(("earlier clips", "recovered clips", "recovered live")):
            label = ""   # placeholder names, not a streamer
        creator = _re.split(r"\s\((?:live)\)|\s\d{4}-\d{2}-\d{2}", label)[0].strip()   # "xQc (live) 2026-..." -> "xQc"
        words = str(c.get("transcript") or "").split()
        w.writerow({
            "post_id": c.get("id", ""),
            "date": made.strftime("%Y-%m-%d") if made else "",
            "time": made.strftime("%H:%M") if made else "",
            "pillar": "streamer reaction" if c.get("source") in ("chat_reaction", "streamer_reaction") else "gameplay clip",
            "format": "vertical 9:16",
            "hook": c.get("hook_caption") or " ".join(words[:12]),
            "length_sec": c.get("duration", ""),
            "credit": f"@{creator}" if creator and " " not in creator else creator,
            "notes": Path(str(c.get("file_path") or "")).name,
        })
    data = "﻿" + buf.getvalue()   # BOM so Excel opens it as UTF-8
    return Response(content=data, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="clip_post_log.csv"'})


@router.get("/library")
async def get_library():
    """Every saved clip in the Clips folder, newest first (survives restarts)."""
    from core.clip_library import list_clips
    from core.config import CLIPS_DIR
    clips = await asyncio.get_running_loop().run_in_executor(None, list_clips)
    for c in clips:   # the edit inputs (whole transcript) stay on disk; the page only needs a flag
        ed = c.pop("edit", None) or {}
        c["editable"] = bool(ed.get("source")) and Path(ed["source"]).exists()
    return {"folder": str(CLIPS_DIR), "count": len(clips), "clips": clips}


@router.post("/library/delete-all")
async def delete_all_library_clips(body: Dict[str, Any] = Body(...)):
    """Permanently deletes every clip in My Clips. Only from the user's twice-confirmed button, which
    sends confirm="DELETE ALL" (so a stray request cannot wipe the library). Clips of live sessions
    still recording stay; full stream recordings stay (delete those under Completed sessions)."""
    from core.clip_library import delete_all_clips
    if body.get("confirm") != "DELETE ALL":
        raise HTTPException(status_code=400, detail='Send {"confirm": "DELETE ALL"} to delete every clip.')
    live = {j.job_id for j in job_manager.list_jobs() if j.status == "live_recording"}
    res = await asyncio.get_running_loop().run_in_executor(None, lambda: delete_all_clips(live))
    # Clips waiting in the post queue are gone now: take them off the queue too.
    try:
        from core.post_queue import drop_clips
        await asyncio.get_running_loop().run_in_executor(None, lambda: drop_clips(set(res["deleted"])))
    except Exception as e:
        logger.warning(f"Could not clear deleted clips from the post queue: {e}")
    return {"deleted": len(res["deleted"]), "kept_live": res["kept_live"], "failed": res["failed"]}


@router.delete("/library/{clip_id}")
async def delete_library_clip(clip_id: str):
    """Permanently deletes one clip (video + info file). Only ever called from the user's delete button."""
    from core.clip_library import delete_clip
    ok = await asyncio.get_running_loop().run_in_executor(None, lambda: delete_clip(clip_id))
    if not ok:
        raise HTTPException(status_code=404, detail=f"Clip not found in the Clips folder: {clip_id}")
    return {"deleted": clip_id}


@router.post("/library/open-folder")
async def open_library_folder(clip_id: Optional[str] = None):
    """Opens the Clips folder (or one clip's job folder) in the file explorer on this PC."""
    import subprocess
    import sys
    from core.clip_library import find
    from core.config import CLIPS_DIR
    target = CLIPS_DIR
    if clip_id:
        meta = find(clip_id)
        if not meta:
            raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
        target = Path(meta["folder"])
    if sys.platform == "win32":
        os.startfile(str(target))  # noqa: S606 - local desktop app opening its own folder
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return {"opened": str(target)}


# ------------------------------------------------------------------------------
# Post title / description / thumbnail
# ------------------------------------------------------------------------------
_post_backfill: Dict[str, Any] = {"running": False, "done": 0, "total": 0}


def _regenerate_post(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Re-transcribes the clip itself and rewrites its title/description/thumbnail."""
    import tempfile
    from pipeline.audio_extractor import extract_audio
    from pipeline.post_writer import create_post_assets
    from pipeline.whisper_client import LocalTranscriber
    clip = Path(meta["file_path"])
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a.wav"
        extract_audio(str(clip), str(wav))
        words = LocalTranscriber(model_size="small").transcribe(str(wav)).get("words", [])
    hl = {"source": meta.get("source", "ai_highlight"), "title": meta.get("title"),
          "chat_label": (meta.get("chat_spike") or {}).get("label"), "chat_reason": (meta.get("chat_spike") or {}).get("reason")}
    return create_post_assets(meta.get("job_id", ""), clip, words, hl, source_label=meta.get("job_label", ""))


@router.get("/library/{clip_id}/thumbnail")
async def get_clip_thumbnail(clip_id: str):
    from core.clip_library import find
    meta = find(clip_id)
    p = Path((meta or {}).get("thumbnail_path") or "")
    if not meta or not p.is_file():
        raise HTTPException(status_code=404, detail=f"No thumbnail for clip {clip_id}")
    return FileResponse(str(p), media_type="image/jpeg",
                        headers={"Content-Disposition": f'inline; filename="{p.name}"'})


@router.post("/library/{clip_id}/post")
async def regenerate_clip_post(clip_id: str):
    """(Re)writes the clip's post title, description, hashtags and thumbnail."""
    from core.clip_library import find
    meta = find(clip_id)
    if not meta:
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
    return await asyncio.get_running_loop().run_in_executor(None, lambda: _regenerate_post(meta))


@router.post("/library/posts/missing")
async def generate_missing_posts():
    """Background: title/description/thumbnail for every library clip that has none yet."""
    from core.clip_library import list_clips
    if _post_backfill["running"]:
        return dict(_post_backfill)
    todo = [m for m in list_clips() if not m.get("post_title") or not m.get("thumbnail_path")]
    _post_backfill.update(running=True, done=0, total=len(todo))

    def work():
        try:
            for m in todo:
                try:
                    _regenerate_post(m)
                except Exception as e:
                    logger.warning(f"Post for {m.get('id')} failed: {e}")
                _post_backfill["done"] += 1
        finally:
            _post_backfill["running"] = False

    asyncio.get_running_loop().run_in_executor(None, work)
    return dict(_post_backfill)


@router.get("/library/posts/missing")
async def generate_missing_posts_status():
    return dict(_post_backfill)


# ------------------------------------------------------------------------------
# Thumbnail Maker: upload any clip -> thumbnails + title / caption / hashtag ideas
# ------------------------------------------------------------------------------
def _public_pack(pack: Dict[str, Any]) -> Dict[str, Any]:
    pack = {k: v for k, v in pack.items() if k != "source_path"}
    for t in pack.get("thumbnails", []):
        t["url"] = f"/api/thumbnails/{pack['pack_id']}/img/{t['name']}"
    return pack


@router.post("/thumbnails")
async def create_thumbnails(
    file: Optional[UploadFile] = File(None),
    clip_id: Optional[str] = Form(None),
    context: str = Form(""),
    ai_provider: Optional[str] = Form(None),
    api_key: Optional[str] = Form(None),
):
    """
    Starts a thumbnail pack for an uploaded clip (or a clip from the library via clip_id).
    Poll GET /api/thumbnails/{pack_id} for progress and results.
    """
    from pipeline.thumbnail_studio import start_pack

    if file is not None and file.filename:
        name = Path(file.filename).name
        ext = Path(name).suffix.lower() or ".mp4"
        if ext not in VALID_VIDEO_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"{ext} is not a video file. Use MP4, MOV, MKV, WEBM or AVI.")
        dest = UPLOADS_DIR / f"thumbsrc_{uuid.uuid4().hex}{ext}"
        try:
            async with aiofiles.open(dest, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    await out.write(chunk)
        finally:
            await file.close()
        pack_id = start_pack(dest, name, context.strip()[:300], ai_provider, api_key, delete_source=True)
    elif clip_id:
        from core.clip_library import find
        meta = find(clip_id)
        if not meta or not Path(meta.get("file_path", "")).exists():
            raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
        pack_id = start_pack(Path(meta["file_path"]), Path(meta["file_path"]).name, context.strip()[:300],
                             ai_provider, api_key, delete_source=False)
    else:
        raise HTTPException(status_code=400, detail="Upload a video clip to make thumbnails for.")
    return {"pack_id": pack_id}


@router.get("/thumbnails/{pack_id}")
async def get_thumbnails(pack_id: str):
    from pipeline.thumbnail_studio import get_pack
    pack = get_pack(pack_id)
    if not pack:
        raise HTTPException(status_code=404, detail="Thumbnail set not found (it is cleared when the backend restarts).")
    return _public_pack(pack)


@router.get("/thumbnails/{pack_id}/img/{name}")
async def get_thumbnail_image(pack_id: str, name: str, download: bool = False):
    from pipeline.thumbnail_studio import thumbnail_path
    p = thumbnail_path(pack_id, name)
    if not p:
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    return FileResponse(str(p), media_type="image/jpeg",
                        filename=f"thumbnail-{name}" if download else None,
                        headers={"Cache-Control": "no-store"})


@router.post("/thumbnails/{pack_id}/redo")
async def redo_thumbnail(pack_id: str, payload: Dict[str, Any] = Body(...)):
    """Redraws one thumbnail with new words: {name, text, style?, time?}."""
    from pipeline.thumbnail_studio import rerender
    try:
        item = await asyncio.get_running_loop().run_in_executor(
            None, lambda: rerender(pack_id, str(payload.get("name", "")), str(payload.get("text", "")),
                                   payload.get("style"), payload.get("time")))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    item["url"] = f"/api/thumbnails/{pack_id}/img/{item['name']}"
    return item


# ------------------------------------------------------------------------------
# Previews: hear a music style, see how a caption style moves (cached after the first time)
# ------------------------------------------------------------------------------
@router.get("/previews/music/{style}")
async def preview_music(style: str):
    from pipeline.previews import music_preview
    path = await asyncio.get_running_loop().run_in_executor(None, lambda: music_preview(style))
    if not path:
        raise HTTPException(status_code=404, detail=f"No music style called '{style}'")
    return FileResponse(str(path), media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/previews/sfx/{kind}")
async def preview_sfx(kind: str, variant: int = 0):
    """One sound effect of the library (Studio: click a sound to hear it)."""
    from pipeline.sound_library import SFX_KINDS, ensure_library, sfx_pool
    if kind not in SFX_KINDS:
        raise HTTPException(status_code=404, detail=f"No sound effect called '{kind}'")
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, ensure_library)
    pool = sfx_pool(kind)
    if not pool:
        raise HTTPException(status_code=404, detail=f"The files for '{kind}' are gone. Restart the backend to refresh the list.")
    path = pool[variant % len(pool)]
    media = {".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".m4a": "audio/mp4"}.get(path.suffix.lower(), "audio/wav")
    return FileResponse(str(path), media_type=media, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/previews/captions/{style}")
async def preview_captions(style: str, text_color: Optional[str] = None, highlight_color: Optional[str] = None):
    from pipeline.previews import caption_preview
    path = await asyncio.get_running_loop().run_in_executor(
        None, lambda: caption_preview(style, text_color, highlight_color))
    if not path:
        raise HTTPException(status_code=404, detail=f"No caption style called '{style}'")
    return FileResponse(str(path), media_type="video/mp4", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/fonts/{name}")
async def get_caption_font(name: str):
    """The caption styles' display fonts, so the settings page can draw its samples in them."""
    import re as _re
    from pipeline.fonts import APP_FONTS_DIR
    if not _re.fullmatch(r"[A-Za-z0-9-]+\.ttf", name) or not (APP_FONTS_DIR / name).is_file():
        raise HTTPException(status_code=404, detail="Font not found")
    return FileResponse(str(APP_FONTS_DIR / name), media_type="font/ttf",
                        headers={"Cache-Control": "public, max-age=604800"})



# ------------------------------------------------------------------------------
# Edit a finished clip: other template, captions, colours, music, effects, hook / CTA text.
# Re-renders from the clip's kept source (storage/edit_sources) and replaces it in place.
# ------------------------------------------------------------------------------
_edit_jobs: Dict[str, Dict[str, Any]] = {}


async def _serve_range(path: Path, request: Request, media_type: str = "video/mp4",
                       download_name: Optional[str] = None) -> Response:
    """A file with Range support, at most 4 MB per answer and the file closed straight after
    (on Windows an open handle stops the user from deleting it)."""
    size = path.stat().st_size
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache"}
    if download_name:
        headers["Content-Disposition"] = f'attachment; filename="{download_name}"'
    rng = request.headers.get("range")
    if not rng or download_name:
        return FileResponse(str(path), media_type=media_type, headers=headers)
    try:
        start_s, end_s = rng.replace("bytes=", "").split("-", 1)
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else size - 1
    except ValueError:
        raise HTTPException(status_code=416, detail="Bad range")
    if start >= size:
        raise HTTPException(status_code=416, detail="Range not satisfiable")
    end = min(end, start + 4 * 1024 * 1024 - 1, size - 1)

    def read_part() -> bytes:
        with open(path, "rb") as fh:
            fh.seek(start)
            return fh.read(end - start + 1)

    data = await asyncio.get_running_loop().run_in_executor(None, read_part)
    headers.update({"Content-Range": f"bytes {start}-{start + len(data) - 1}/{size}", "Content-Length": str(len(data))})
    return Response(content=data, status_code=206, media_type=media_type, headers=headers)


def _source_words(meta: Dict[str, Any], ed: Dict[str, Any]) -> list:
    """
    Words of the clip's whole edit source (source seconds), for trims that make the clip longer.
    The clip's own words are reused; only the padding before and after it is transcribed (once,
    then kept in the sidecar).
    """
    if ed.get("source_words") is not None:
        return ed["source_words"]
    from core.clip_library import update_edit
    pad = float(ed.get("pad_before") or 0.0)
    clip_end = pad + float(ed.get("clip_dur") or 0.0)
    base = [{**w, "start": round(float(w["start"]) + pad, 2), "end": round(float(w["end"]) + pad, 2)}
            for w in (ed.get("words") or []) if "start" in w]
    src_dur = float(ed.get("source_dur") or 0.0)
    words = base
    if pad > 0.3 or (src_dur and src_dur - clip_end > 0.3):
        from core.config import CAPTION_LANGUAGE
        from pipeline.audio_extractor import extract_audio
        from pipeline.whisper_client import LocalTranscriber
        wav = OUTPUT_DIR / f"edit_words_{uuid.uuid4().hex[:8]}.wav"
        try:
            extract_audio(str(ed["source"]), str(wav))
            lang = ((ed.get("settings") or {}).get("render_kwargs") or {}).get("caption_language") or CAPTION_LANGUAGE
            tr = LocalTranscriber(model_size="small").transcribe(str(wav), caption_language=lang)
            extra = [{k: v for k, v in w.items() if k in ("word", "start", "end")} for w in tr.get("words", [])
                     if float(w.get("end", 0)) <= pad + 0.05 or float(w.get("start", 0)) >= clip_end - 0.05]
            words = sorted(base + extra, key=lambda w: float(w["start"]))
        finally:
            wav.unlink(missing_ok=True)
    words = [{k: v for k, v in w.items() if not k.startswith("_")} for w in words]
    update_edit(meta["id"], {"source_words": words})
    return words


def _trim_words(words: list, ts: float, te: float) -> list:
    out = []
    for w in words:
        a, b = float(w.get("start", 0)), float(w.get("end", 0))
        if ts - 0.05 <= a < te - 0.05:
            out.append({**w, "start": round(max(0.0, a - ts), 2), "end": round(min(te - ts, max(a, b) - ts), 2)})
    return out


def _edit_suggestions(meta: Dict[str, Any], ed: Dict[str, Any]) -> Dict[str, Any]:
    """Best-fit templates, caption styles and music for THIS clip, with the reason."""
    from pipeline.sound_library import MOODS, choose_mood
    from pipeline.style_picker import AUTO_STYLES, AUTO_TEMPLATES, _style_score, _template_score, analyze_clip
    from pipeline.subtitle_generator import STYLE_CONFIGS
    from pipeline.template_registry import TEMPLATE_REGISTRY
    words, hl = ed.get("words") or [], ed.get("hl") or {}
    dur = float(ed.get("clip_dur") or meta.get("duration") or 30)
    feats = None
    try:
        feats = analyze_clip(ed["source"], 0.0, dur, words, hl,
                             (ed.get("settings") or {}).get("render_kwargs", {}).get("facecam_position"))
    except Exception as e:
        logger.warning(f"Edit suggestions: clip analysis failed ({e})")
    out: Dict[str, Any] = {"templates": [], "subtitle_styles": [], "music": []}
    if feats is not None:
        why = ", ".join(x for x in [feats.scene_label or feats.scene,
                                    {"talking": "talking head", "facecam": "facecam", "none": "no face"}[feats.face],
                                    "hype moment" if feats.hyped else ("calm" if feats.calm else "")] if x)
        ts = sorted(((_template_score(t, feats), t) for t in AUTO_TEMPLATES if t in TEMPLATE_REGISTRY), reverse=True)[:3]
        ss = sorted(((_style_score(st, feats), st) for st in AUTO_STYLES if st in STYLE_CONFIGS), reverse=True)[:3]
        out["templates"] = [{"id": t, "reason": why} for _, t in ts]
        out["subtitle_styles"] = [{"id": st, "reason": why} for _, st in ss]
    try:
        ranked = choose_mood(words, dur, hl, getattr(feats, "scene", None), [], f"edit_{meta['id']}",
                             meta["id"], ranked=True)
        out["music"] = [{"id": m, "label": MOODS[m], "reason": w} for m, w in ranked[:3]]
    except Exception as e:
        logger.warning(f"Edit suggestions: music ranking failed ({e})")
    return out


@router.get("/library/{clip_id}/edit")
async def get_clip_edit_options(clip_id: str):
    """Current look of a clip, whether it can be edited, and suggestions that fit it."""
    from core.clip_library import edit_info
    info = await asyncio.get_running_loop().run_in_executor(None, lambda: edit_info(clip_id))
    if not info:
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
    meta, ed = info["meta"], info["edit"]
    if not ed:
        return {"clip_id": clip_id, "editable": False,
                "reason": "This clip was made before editing existed, so its original footage was not kept. "
                          "Clips made from now on can be edited."}
    st = ed.get("settings") or {}
    rk = st.get("render_kwargs") or {}
    current = {
        "template": meta.get("template") or st.get("template"),
        "subtitle_style": meta.get("subtitle_style") or st.get("subtitle_style"),
        "text_color": st.get("text_color"), "highlight_color": st.get("highlight_color"),
        "hook_title": st.get("hook_title") or "", "cta_text": st.get("cta_text") or "",
        "remove_silence": bool(st.get("remove_silence")), "enable_progress_bar": bool(st.get("enable_progress_bar")),
        "bg_music": bool(rk.get("bg_music")), "music_mood": rk.get("music_mood") or "auto",
        "sfx_cuts": bool(rk.get("sfx_cuts")), "sfx_level": rk.get("sfx_level") or "normal",
        "profanity_censor": bool(rk.get("profanity_censor")),
        "hook_caption": meta.get("hook_caption") or "",
    }
    suggestions = await asyncio.get_running_loop().run_in_executor(None, lambda: _edit_suggestions(meta, ed))
    from core.clip_library import edit_window
    return {"clip_id": clip_id, "editable": True, "current": current, "suggestions": suggestions,
            "reel": bool(rk.get("reel_format")), "alt_hooks": meta.get("alt_hooks") or [],
            "status": _edit_jobs.get(clip_id),
            "trim": {"window": edit_window(ed), "source_dur": float(ed.get("source_dur") or 0.0),
                     "pad_before": float(ed.get("pad_before") or 0.0),
                     "source_url": f"/api/library/{clip_id}/source"}}


@router.get("/library/{clip_id}/source")
async def stream_edit_source(clip_id: str, request: Request):
    """The clip's kept, unedited footage (with the extra seconds around it) for the trim handles."""
    from core.clip_library import edit_info
    info = await asyncio.get_running_loop().run_in_executor(None, lambda: edit_info(clip_id))
    if not info or not info["edit"]:
        raise HTTPException(status_code=404, detail="This clip has no kept footage to edit.")
    return await _serve_range(Path(info["edit"]["source"]), request)


@router.get("/library/{clip_id}/studio")
async def get_studio(clip_id: str):
    """Everything the Studio editor needs: the footage, its words, the clip's window and layers."""
    from core.clip_library import edit_info, edit_window
    from pipeline.sound_library import MOODS, SFX_KINDS
    from pipeline.studio import fonts
    loop = asyncio.get_running_loop()
    info = await loop.run_in_executor(None, lambda: edit_info(clip_id))
    if not info:
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
    meta, ed = info["meta"], info["edit"]
    if not ed:
        return {"clip_id": clip_id, "editable": False,
                "reason": "This clip was made before editing existed, so its original footage was not kept."}
    try:
        words = await loop.run_in_executor(None, lambda: _source_words(meta, ed))
    except Exception as e:
        logger.warning(f"Studio: transcribing the padding of {clip_id} failed ({e}); using the clip's words")
        pad = float(ed.get("pad_before") or 0.0)
        words = [{**w, "start": float(w["start"]) + pad, "end": float(w["end"]) + pad} for w in ed.get("words") or []]
    st = ed.get("settings") or {}
    rk = st.get("render_kwargs") or {}
    studio = ed.get("studio") or {}
    return {
        "clip_id": clip_id, "editable": True, "title": meta.get("post_title") or meta.get("title") or "",
        "source_url": f"/api/library/{clip_id}/source", "video_url": meta.get("video_url") or f"/api/clips/{clip_id}/stream",
        "source_dur": float(ed.get("source_dur") or 0.0), "pad_before": float(ed.get("pad_before") or 0.0),
        "window": edit_window(ed), "words": studio.get("words") or words, "auto_words": words,
        "current": {
            "template": meta.get("template") or st.get("template"),
            "subtitle_style": meta.get("subtitle_style") or st.get("subtitle_style"),
            "text_color": st.get("text_color") or "", "highlight_color": st.get("highlight_color") or "",
            "bg_music": bool(rk.get("bg_music")), "music_mood": rk.get("music_mood") or "auto",
            "remove_silence": bool(st.get("remove_silence")), "enable_progress_bar": bool(st.get("enable_progress_bar")),
            "profanity_censor": bool(rk.get("profanity_censor")), "zoom_punch": bool(rk.get("zoom_punch")),
            "hook_teaser": bool(rk.get("hook_teaser", False)), "ai_upscale": bool(rk.get("ai_upscale", True)),
            "facecam_position": rk.get("facecam_position") or "auto",
        },
        "studio": studio, "reel": bool(rk.get("reel_format")),
        "sfx_kinds": SFX_KINDS, "music_moods": [{"id": k, "label": v} for k, v in MOODS.items()],
        "fonts": fonts(), "status": _edit_jobs.get(clip_id),
    }


@router.post("/studio/assets")
async def upload_studio_asset(file: UploadFile = File(...)):
    """A picture (logo, meme, sticker) for a Studio picture layer."""
    from pipeline.studio import save_asset
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Pictures can be at most 25 MB")
    try:
        name = await asyncio.get_running_loop().run_in_executor(None, lambda: save_asset(data, file.filename or ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"asset": name, "url": f"/api/studio/assets/{name}"}


@router.get("/studio/assets/{name}")
async def get_studio_asset(name: str):
    from pipeline.studio import asset_path
    p = asset_path(name)
    if not p:
        raise HTTPException(status_code=404, detail="Picture not found")
    return FileResponse(str(p), headers={"Cache-Control": "public, max-age=604800"})


@router.post("/library/{clip_id}/edit")
async def edit_clip(clip_id: str, changes: Dict[str, Any] = Body(...)):
    """Re-renders the clip with the changed choices and replaces it (poll .../edit/status)."""
    from core.clip_library import edit_info
    from core.config import OUTPUT_DIR
    if (_edit_jobs.get(clip_id) or {}).get("status") == "working":
        raise HTTPException(status_code=409, detail="This clip is already being re-made.")
    # Not a render change: add the finished edit to the post queue (YouTube Shorts / Instagram Reels).
    changes = dict(changes)
    queue_post = changes.pop("queue_post", None)
    queue_platforms = changes.pop("queue_platforms", None)
    trim_req = changes.pop("trim", None)
    studio = changes.pop("studio", None)
    info = await asyncio.get_running_loop().run_in_executor(None, lambda: edit_info(clip_id))
    if not info:
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
    meta, ed = info["meta"], info["edit"]
    if not ed:
        raise HTTPException(status_code=400, detail="This clip was made before editing existed and cannot be edited.")
    st = dict(ed.get("settings") or {})
    rk = dict(st.get("render_kwargs") or {})
    pick = lambda k, d=None: changes[k] if k in changes else d  # noqa: E731
    template = pick("template", meta.get("template") or st.get("template"))
    style = pick("subtitle_style", meta.get("subtitle_style") or st.get("subtitle_style"))
    for k in ("bg_music", "music_mood", "sfx_cuts", "sfx_level", "profanity_censor", "zoom_punch",
              "hook_teaser", "ai_upscale", "facecam_position"):
        if k in changes:
            rk[k] = changes[k]
    # Reel format forces its own layout and captions: picking another layout or caption style
    # (or switching it off in the Studio) makes a normal clip again.
    if "reel_format" in changes:
        rk["reel_format"] = bool(changes["reel_format"])
    elif rk.get("reel_format") and (
            ("template" in changes and changes["template"] != meta.get("template"))
            or ("subtitle_style" in changes and changes["subtitle_style"] != meta.get("subtitle_style"))):
        rk["reel_format"] = False
    # Trim (seconds of the kept source) from the handles; an earlier trim stays for later edits.
    src_dur = float(ed.get("source_dur") or 0.0) or 1e9
    trim = None
    if trim_req is not None:
        try:
            ts, te = float(trim_req[0]), float(trim_req[1])
        except (TypeError, ValueError, IndexError):
            raise HTTPException(status_code=400, detail="trim must be [start, end] in seconds")
        ts, te = max(0.0, ts), min(src_dur, te)
        if te - ts < 1.0:
            raise HTTPException(status_code=400, detail="The trimmed clip must be at least 1 second long.")
        trim = [round(ts, 3), round(te, 3)]
    elif ed.get("trim"):
        trim = [float(ed["trim"][0]), float(ed["trim"][1])]
    elif studio:
        from core.clip_library import edit_window
        trim = edit_window(ed)
    if studio is not None and not isinstance(studio, dict):
        raise HTTPException(status_code=400, detail="studio must be an object")
    if studio:
        rk["hook_teaser"] = bool(studio.get("hook_teaser", rk.get("hook_teaser", False)))
        if studio.get("sounds") is not None:
            rk["sfx_cuts"] = False      # the Studio's own sound effects replace the automatic ones
    # Reel format: the edit keeps this clip's hook options, title and hashtags (the edit job has no
    # stream name to write them again from), and uses the user's own hook words when given.
    if rk.get("reel_format"):
        rk["keep_post"] = {"hook": meta.get("hook_caption") or "", "alt_hooks": meta.get("alt_hooks") or [],
                           "title": meta.get("post_title") or "", "hashtags": meta.get("hashtags") or []}
        if "hook_caption" in changes:
            rk["hook_caption_text"] = str(changes["hook_caption"] or "").strip()[:80]
    _edit_jobs[clip_id] = {"status": "working", "stage": "Re-making the clip with your changes...", "error": None}

    async def run():
        import main as app_main
        job = f"edit_{clip_id}"
        job_dir = OUTPUT_DIR / job
        job_dir.mkdir(parents=True, exist_ok=True)
        try:
            loop = asyncio.get_running_loop()
            video, r_start, r_dur = ed["source"], float(ed.get("pad_before") or 0.0), float(ed["clip_dur"])
            words = ed.get("words") or []
            lim = {"max_duration": ed.get("max_duration"), "min_duration": ed.get("min_duration"),
                   "hook_anchor": ed.get("hook_anchor"), "moment_at": ed.get("moment_at")}
            tpl = template
            face = bool(st.get("enable_face_tracking", True))
            if trim:
                _edit_jobs[clip_id]["stage"] = "Getting the words of the trimmed part..."
                if studio and studio.get("words"):
                    src_words = studio["words"]
                else:
                    src_words = await loop.run_in_executor(None, lambda: _source_words(meta, ed))
                r_start, r_dur = trim[0], trim[1] - trim[0]
                words = _trim_words(src_words, trim[0], trim[1])
                lim = {"max_duration": None, "min_duration": None, "hook_anchor": None, "moment_at": None}
                crop = (studio or {}).get("crop")
                if crop and float(crop.get("w") or 1) < 0.999:
                    # the user's own 9:16 box: cut it out first, then fill the frame with it
                    from pipeline.studio import prep_crop
                    _edit_jobs[clip_id]["stage"] = "Cropping to your frame..."
                    cropped = job_dir / "studio_crop.mp4"
                    await loop.run_in_executor(None, lambda: prep_crop(ed["source"], trim[0], r_dur, crop, cropped))
                    video, r_start, tpl, face = str(cropped), 0.0, "blurred_bg", False
            _edit_jobs[clip_id]["stage"] = "Re-making the clip with your changes..."
            await app_main.render_highlight_clip(
                job_id=job, job_dir=job_dir, c_num=1, clip_label="(edit)",
                video_to_render=video, render_start=r_start, clip_dur=r_dur, source_h=0,
                words_for_clip=words, audio_path="", hl=ed.get("hl") or {},
                template=tpl, subtitle_style=style,
                text_color=pick("text_color", st.get("text_color")),
                highlight_color=pick("highlight_color", st.get("highlight_color")),
                enable_face_tracking=face,
                remove_silence=bool(pick("remove_silence", st.get("remove_silence"))),
                enable_progress_bar=bool(pick("enable_progress_bar", st.get("enable_progress_bar"))),
                hook_title=pick("hook_title", st.get("hook_title")) or None,
                cta_text=pick("cta_text", st.get("cta_text")) or None,
                pip_corner=st.get("pip_corner") or "bottom_right", facecam_ratio=float(st.get("facecam_ratio") or 0.4),
                progress=50.0, render_progress=50.0, render_kwargs=rk,
                replace_clip=meta, studio=studio or None, **lim,
            )
            from core.clip_library import update_edit
            keep: Dict[str, Any] = {}
            if trim:
                keep["trim"] = trim
            if studio is not None:
                keep["studio"] = studio
            if keep:
                await loop.run_in_executor(None, lambda: update_edit(clip_id, keep))
            queued = None
            drafted = None
            if queue_post:
                try:
                    from core.post_queue import enqueue, is_draft_mode_enabled
                    plats = list(queue_platforms or [])
                    if is_draft_mode_enabled() and (not plats or "instagram" in plats):
                        from pipeline.reels_publisher import create_draft
                        drafted = await asyncio.get_running_loop().run_in_executor(
                            None, lambda: create_draft(clip_id=clip_id))
                        yt_only = [p for p in plats if p != "instagram"] if plats else ["youtube"]
                        if yt_only:
                            queued = await asyncio.get_running_loop().run_in_executor(
                                None, lambda: enqueue(clip_id, platforms=yt_only))
                    else:
                        queued = await asyncio.get_running_loop().run_in_executor(
                            None, lambda: enqueue(clip_id, platforms=queue_platforms or None))
                except Exception as qe:
                    logger.warning(f"Could not queue {clip_id} for posting: {qe}")
            _edit_jobs[clip_id] = {
                "status": "done",
                "error": None,
                "queued": bool(queued),
                "drafted": bool(drafted),
                "draft_id": (drafted or {}).get("id"),
                "stage": "Your edited clip is ready"
                + (" (Instagram draft awaiting approval)" if drafted else (" and waiting for your approval on the Publish page" if (queued or {}).get("status") == "draft"
                       else " and waiting in the post queue" if queued else "")),
            }
        except Exception as e:
            logger.exception(f"Edit of {clip_id} failed")
            _edit_jobs[clip_id] = {"status": "failed", "stage": "Could not re-make the clip", "error": str(e)[:300]}
        finally:
            import shutil
            shutil.rmtree(job_dir, ignore_errors=True)

    asyncio.get_running_loop().create_task(run())
    return {"clip_id": clip_id, "status": "working"}


@router.get("/library/{clip_id}/edit/status")
async def edit_clip_status(clip_id: str):
    return _edit_jobs.get(clip_id) or {"status": "idle"}


@router.post("/library/{clip_id}/agent")
async def studio_reels_agent(clip_id: str, body: ReelsAgentRequest):
    """
    Reels Editing Agent for Studio: accepts natural-language edit requests (or empty for
    1-click Auto-Edit), inspects audio peaks & transcript timings, and returns a validated
    Studio edit patch ready to apply & preview or render.
    """
    from core.clip_library import edit_info
    from pipeline.reels_agent import run_studio_agent

    loop = asyncio.get_running_loop()
    info = await loop.run_in_executor(None, lambda: edit_info(clip_id))
    if not info:
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
    meta, ed = info["meta"], info["edit"]
    if not ed:
        raise HTTPException(status_code=400, detail="This clip was made before editing existed and cannot be edited by the agent.")

    res = await loop.run_in_executor(
        None,
        lambda: run_studio_agent(
            clip_id=clip_id,
            instruction=body.instruction,
            state=body.state,
            source_video=ed.get("source"),
            pad_before=float(ed.get("pad_before") or 0.0),
            hl=ed.get("hl") or {"title": meta.get("title"), "source": meta.get("source")},
            history=body.history,
            ai_provider=body.ai_provider,
            api_key=body.api_key,
        ),
    )
    return {"clip_id": clip_id, **res}


# ------------------------------------------------------------------------------
# Timeline of a live session's recording: thumbnails, play any part, clip any part by hand.
# Works while the stream is live (recorder segments) and after it (full_recording.mp4).
# ------------------------------------------------------------------------------
def _session_clips(job_id: str) -> list:
    import main as app_main
    from core.clip_library import list_clips
    live = [c for c in (app_main.job_store.get(job_id, {}).get("clips") or []) if isinstance(c, dict)]
    lib = [c for c in list_clips() if c.get("job_id") == job_id]
    seen = {c.get("id") for c in live}
    return live + [c for c in lib if c.get("id") not in seen]


@router.get("/live/{job_id}/timeline")
async def live_timeline(job_id: str):
    from pipeline.live_timeline import TimelineError, timeline
    loop = asyncio.get_running_loop()
    try:
        clips = await loop.run_in_executor(None, lambda: _session_clips(job_id))
        return await loop.run_in_executor(None, lambda: timeline(job_id, clips))
    except TimelineError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/live/{job_id}/frame")
async def live_timeline_frame(job_id: str, t: float = 0.0, w: int = 240):
    from pipeline.live_timeline import TimelineError, frame
    try:
        p = await asyncio.get_running_loop().run_in_executor(None, lambda: frame(job_id, t, max(120, min(480, w))))
    except TimelineError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return FileResponse(str(p), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/live/{job_id}/preview")
async def live_timeline_preview(job_id: str, request: Request, start: float, end: float):
    from pipeline.live_timeline import TimelineError, preview
    try:
        p = await asyncio.get_running_loop().run_in_executor(None, lambda: preview(job_id, start, end))
    except TimelineError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return await _serve_range(p, request)


@router.post("/live/{job_id}/clip")
async def live_timeline_clip(job_id: str, body: Dict[str, Any] = Body(...)):
    """Makes a clip of the picked part of the stream with the chosen layout and caption style."""
    from pipeline.live_timeline import TimelineError, request_clip
    try:
        req = request_clip(
            job_id, float(body.get("start", 0)), float(body.get("end", 0)),
            body.get("template"), body.get("subtitle_style"), body.get("title"))
    except (TimelineError, ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return req



# ------------------------------------------------------------------------------
# Auto-posting: connected accounts (YouTube Shorts, Instagram Reels) and the scheduled post queue.
# Tokens stay in .env; responses never include them.
# ------------------------------------------------------------------------------
def _run_sync(fn):
    return asyncio.get_running_loop().run_in_executor(None, fn)


@router.get("/social/accounts")
async def social_accounts():
    from pipeline.social_post import accounts_status
    return await _run_sync(accounts_status)


@router.post("/social/youtube/auth-url")
async def social_youtube_auth_url(body: Dict[str, Any] = Body(default={})):
    from pipeline.social_post import PostError, youtube_auth_url
    try:
        url = await _run_sync(lambda: youtube_auth_url(str(body.get("client_id") or ""), str(body.get("client_secret") or ""),
                                                       str(body.get("account_id") or "") or None))
    except PostError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"url": url}


@router.get("/social/youtube/callback")
async def social_youtube_callback(code: str = "", state: str = "", error: str = ""):
    from html import escape
    from fastapi.responses import HTMLResponse
    from pipeline.social_post import PostError, youtube_finish_auth
    if error:
        msg, ok = f"Google sign-in was cancelled ({error}).", False
    else:
        try:
            name = await _run_sync(lambda: youtube_finish_auth(code, state))
            msg, ok = f"Connected to {name}. You can close this tab and go back to Hookline.", True
        except PostError as e:
            msg, ok = str(e), False
    color = "#10b981" if ok else "#f43f5e"
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><title>YouTube sign-in</title>
<body style="font-family:system-ui;background:#0b1530;color:#e6ecff;display:grid;place-items:center;height:100vh;margin:0">
<div style="max-width:480px;padding:24px;border:1px solid {color};border-radius:12px">
<h2 style="margin:0 0 8px;color:{color}">{'YouTube connected' if ok else 'Could not connect YouTube'}</h2>
<p>{escape(msg)}</p></div><script>try{{window.opener&&window.opener.postMessage('autoshorts-social','*')}}catch(e){{}}</script>""")


@router.post("/social/instagram/connect")
async def social_instagram_connect(body: Dict[str, Any] = Body(...)):
    from pipeline.social_post import PostError, accounts_status, instagram_connect
    try:
        name = await _run_sync(lambda: instagram_connect(str(body.get("access_token") or ""),
                                                         str(body.get("business_id") or "")))
    except PostError as e:
        raise HTTPException(status_code=400, detail=str(e))
    st = await _run_sync(accounts_status)
    return {"connected": True, "name": name, "token_health": st["instagram"].get("token_health")}


@router.post("/social/instagram/refresh")
async def social_instagram_refresh(body: Dict[str, Any] = Body(default={})):
    """Refreshes the 60-day Instagram Login token (graph.instagram.com) and updates .env. Never returns tokens."""
    from pipeline.social_post import PostError, refresh_instagram_token
    try:
        health = await _run_sync(lambda: refresh_instagram_token(body.get("account_id")))
    except PostError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"refreshed": True, "token_health": health}


@router.post("/social/instagram/exchange")
async def social_instagram_exchange(body: Dict[str, Any] = Body(...)):
    """Exchanges a short-lived Instagram token using META_APP_SECRET in .env and saves the 60-day token to .env."""
    from pipeline.social_post import PostError, exchange_instagram_short_lived_token
    try:
        return await _run_sync(lambda: exchange_instagram_short_lived_token(
            str(body.get("short_lived_token") or body.get("access_token") or ""),
        ))
    except PostError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/social/accounts/{account_id}")
async def social_remove_account(account_id: str):
    """Disconnects one YouTube channel / Instagram account (the others stay connected)."""
    from pipeline.social_post import remove_account
    if not await _run_sync(lambda: remove_account(account_id)):
        raise HTTPException(status_code=404, detail="That account is not connected.")
    return {"disconnected": account_id}


@router.delete("/social/{platform}")
async def social_disconnect(platform: str):
    from pipeline.social_post import PLATFORMS, disconnect
    if platform not in PLATFORMS:
        raise HTTPException(status_code=404, detail=f"Unknown platform: {platform}")
    await _run_sync(lambda: disconnect(platform))
    return {"disconnected": platform}


@router.get("/social/insights")
async def social_insights(refresh: bool = False):
    """YouTube + Instagram numbers for the Insights page (cached a few minutes; no tokens in the answer)."""
    from pipeline.social_insights import get_insights
    return await _run_sync(lambda: get_insights(force=refresh))


@router.get("/post-queue")
async def post_queue_state():
    from core.post_queue import get_state
    return await _run_sync(get_state)


@router.put("/post-queue/schedule")
async def post_queue_schedule(body: Dict[str, Any] = Body(...)):
    from core.post_queue import get_state, set_schedule
    await _run_sync(lambda: set_schedule(body))
    return await _run_sync(get_state)


@router.post("/post-queue")
async def post_queue_add(body: Dict[str, Any] = Body(...)):
    from core.clip_library import find as find_clip
    from core.post_queue import _platforms_of, enqueue, get_state, is_draft_mode_enabled
    from pipeline.reels_publisher import create_draft, get_draft

    clip_id = str(body.get("clip_id") or "")
    approved_draft_id = str(body.get("approved_draft_id") or "").strip() or None
    req_platforms = body.get("platforms")
    req_accounts = body.get("accounts")

    if req_accounts:
        eff_platforms = _platforms_of([str(a) for a in req_accounts])
    elif req_platforms is not None:
        eff_platforms = [p for p in req_platforms if p in ("youtube", "instagram")]
    else:
        st = await _run_sync(get_state)
        eff_platforms = [p for p in (st.get("schedule") or {}).get("platforms", []) if p in ("youtube", "instagram")]
        if not eff_platforms:
            eff_platforms = ["youtube", "instagram"]

    has_valid_approved = False
    if approved_draft_id:
        d_obj = await _run_sync(lambda: get_draft(approved_draft_id))
        if d_obj and d_obj.get("status") in ("approved", "publishing") and (
            not d_obj.get("clip_id") or d_obj.get("clip_id") == clip_id
        ):
            has_valid_approved = True

    if is_draft_mode_enabled() and "instagram" in eff_platforms and not has_valid_approved:
        meta = await _run_sync(lambda: find_clip(clip_id))
        if not meta:
            raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")
        try:
            draft = await _run_sync(lambda: create_draft(clip_id=clip_id))
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(status_code=400, detail=str(e))

        other_plats = [p for p in eff_platforms if p != "instagram"]
        queue_item = None
        if other_plats:
            other_accounts = None
            if req_accounts:
                from pipeline.social_post import list_accounts
                plat_map = {a["id"]: a.get("platform") for a in list_accounts()}
                other_accounts = [str(a) for a in req_accounts if plat_map.get(str(a)) != "instagram"]
            queue_item = await _run_sync(
                lambda: enqueue(
                    clip_id,
                    platforms=other_plats,
                    title=body.get("title"),
                    caption=body.get("caption"),
                    hashtags=body.get("hashtags"),
                    accounts=other_accounts,
                )
            )
        return {
            "id": (queue_item or draft)["id"],
            "draft_mode": True,
            "draft": draft,
            "queue_item": queue_item,
        }

    try:
        return await _run_sync(
            lambda: enqueue(
                clip_id,
                platforms=req_platforms,
                title=body.get("title"),
                caption=body.get("caption"),
                hashtags=body.get("hashtags"),
                accounts=req_accounts,
                approved_draft_id=approved_draft_id,
            )
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Clip not found: {clip_id}")


@router.patch("/post-queue/{item_id}")
async def post_queue_update(item_id: str, body: Dict[str, Any] = Body(...)):
    from core.post_queue import move_item, update_item
    if "move" in body:
        if not await _run_sync(lambda: move_item(item_id, -1 if int(body["move"]) < 0 else 1)):
            raise HTTPException(status_code=404, detail="That clip is not waiting in the queue.")
    item = await _run_sync(lambda: update_item(item_id, body))
    if not item:
        raise HTTPException(status_code=404, detail="That clip is not in the post queue.")
    return item


@router.delete("/post-queue/{item_id}")
async def post_queue_remove(item_id: str):
    from core.post_queue import remove_item
    if not await _run_sync(lambda: remove_item(item_id)):
        raise HTTPException(status_code=409, detail="Not removed: it is not in the queue or is being posted right now.")
    return {"removed": item_id}


@router.post("/post-queue/{item_id}/approve")
async def post_queue_approve(item_id: str):
    """The user's OK for a draft post: it goes out at the next time slot (or with post-now)."""
    from core.post_queue import approve_item
    try:
        item = await _run_sync(lambda: approve_item(item_id))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not item:
        raise HTTPException(status_code=404, detail="This post is not waiting for approval.")
    return item


@router.post("/post-queue/{item_id}/post-now")
async def post_queue_post_now(item_id: str):
    """Posts this clip right away (also retries a failed post) without waiting for its time slot."""
    from core.post_queue import _has_approved_draft, _is_approved, get_state, is_draft_mode_enabled, post_now
    state = await _run_sync(get_state)
    item = next((i for i in state.get("items") or [] if i.get("id") == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail=f"Queue item not found: {item_id}")
    if item.get("status") == "draft" or (is_draft_mode_enabled(state.get("schedule")) and not _is_approved(item)):
        raise HTTPException(status_code=409, detail="This post is a draft. Approve it before posting.")
    if (
        "instagram" in (item.get("platforms") or [])
        and is_draft_mode_enabled(state.get("schedule"))
        and not _has_approved_draft(item)
    ):
        raise HTTPException(
            status_code=409,
            detail="Instagram publishing requires an approved draft. Approve the draft first.",
        )
    asyncio.get_running_loop().create_task(post_now(item_id))
    return {"posting": item_id}


# ------------------------------------------------------------------------------
# Phase 1 & Phase 2: Reels Analytics, Local Analysis, Readiness, RULES.md & Drafts
# ------------------------------------------------------------------------------
@router.post("/reels/analytics/sync")
async def reels_analytics_sync(
    refresh: bool = True,
    analyze_local: bool = False,
    body: Optional[Dict[str, Any]] = Body(default=None),
):
    """Pulls IG Reels insights (views, reach, watch time, shares, saves, comments), saves SQLite+CSV,
    optionally runs local content analysis, generates report, and updates RULES.md Suggested section."""
    from pipeline.reels_analytics import sync_and_analyze
    if isinstance(body, dict) and "analyze_local" in body:
        analyze_local = bool(body["analyze_local"])
    if isinstance(body, dict) and "refresh" in body:
        refresh = bool(body["refresh"])
    return await _run_sync(lambda: sync_and_analyze(force_refresh=refresh, analyze_local=analyze_local))


@router.get("/reels/analytics/report")
async def reels_analytics_report():
    """Returns the persisted SQLite Reels analytics report, feature_insights, and 48h+/10-reel gate status."""
    from pipeline.reels_analytics import generate_report
    return await _run_sync(generate_report)


@router.get("/reels/analytics/export.csv")
async def reels_analytics_csv():
    from pipeline.reels_analytics import export_csv, load_saved_reels
    rows = await _run_sync(load_saved_reels)
    p = await _run_sync(lambda: export_csv(rows))
    return FileResponse(str(p), media_type="text/csv", filename="reels_analytics.csv")


@router.post("/reels/analysis/run")
async def reels_analysis_run(body: Optional[ReelsAnalysisRunRequest] = Body(default=None)):
    """Runs local FFmpeg + Whisper content analysis on posted reels and/or samples/exports/."""
    from pipeline.reels_content_analyzer import run_analysis
    req = body or ReelsAnalysisRunRequest()
    return await _run_sync(
        lambda: run_analysis(
            post_ids=req.post_ids,
            download_missing=req.download_missing,
            force=req.force,
            model_size=req.model_size,
        )
    )


@router.get("/reels/analysis")
async def reels_analysis_list():
    """Returns persisted reels_content_analysis joined with reels_metrics, plus feature_insights."""
    from pipeline.reels_analytics import generate_report, list_analysis_joined
    items = await _run_sync(list_analysis_joined)
    rep = await _run_sync(generate_report)
    return {
        "count": len(items),
        "items": items,
        "feature_insights": rep.get("feature_insights"),
    }


@router.get("/reels/training-readiness")
async def reels_training_readiness():
    """Returns exact 5 training readiness counts, targets checklist, progress meter (0-100), and samples/ layout."""
    from pipeline.reels_analytics import get_training_readiness
    return await _run_sync(get_training_readiness)


@router.get("/reels/rules")
async def reels_rules_get():
    from pipeline.reels_analytics import _rules_path, generate_report, load_approved_rules, parse_rules_sections
    p = _rules_path()
    content = p.read_text(encoding="utf-8") if p.exists() else ""
    rep = await _run_sync(generate_report)
    sections = parse_rules_sections(p)
    return {
        "rules_path": str(p),
        "exists": p.exists(),
        "content": content,
        "approved_rules": load_approved_rules(),
        "approved_list": sections["approved_list"],
        "suggested_list": sections["suggested_list"],
        "rule_gate": rep["rule_gate"],
    }


@router.post("/reels/rules/approve")
async def reels_rules_approve(body: RuleActionRequest):
    """Promotes a suggested rule from Suggested (needs approval) to Approved Rules in RULES.md."""
    from pipeline.reels_analytics import approve_suggested_rule
    target = (body.rule or body.id or "").strip()
    try:
        return await _run_sync(lambda: approve_suggested_rule(target))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/reels/rules/reject")
async def reels_rules_reject(body: RuleActionRequest):
    """Removes a suggested rule from Suggested (needs approval) in RULES.md."""
    from pipeline.reels_analytics import reject_suggested_rule
    target = (body.rule or body.id or "").strip()
    try:
        return await _run_sync(lambda: reject_suggested_rule(target))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/reels/drafts")
async def reels_drafts_list(status: Optional[str] = None):
    from pipeline.reels_publisher import get_quota_status, list_drafts, list_publish_logs
    drafts = await _run_sync(lambda: list_drafts(status=status))
    quota = await _run_sync(get_quota_status)
    logs = await _run_sync(lambda: list_publish_logs(limit=25))
    return {"drafts": drafts, "quota": quota, "logs": logs}


@router.post("/reels/drafts")
async def reels_drafts_create(body: Dict[str, Any] = Body(...)):
    """Generates 3 caption+hashtag options and a suggested posting time, saved in draft mode awaiting approval."""
    from pipeline.reels_publisher import create_draft
    try:
        return await _run_sync(lambda: create_draft(
            clip_id=body.get("clip_id"),
            reel_path=body.get("reel_path"),
            account_id=body.get("account_id"),
            ai_provider=body.get("ai_provider"),
            api_key=body.get("api_key"),
        ))
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/reels/drafts/{draft_id}/approve")
async def reels_drafts_approve(draft_id: str, body: Dict[str, Any] = Body(default={})):
    """Approves a draft and publishes via Instagram Graph API (media_type=REELS), enforcing 2/day cap."""
    from pipeline.reels_publisher import approve_and_publish_draft
    from pipeline.social_post import PostError
    try:
        return await _run_sync(lambda: approve_and_publish_draft(
            draft_id,
            option_index=body.get("option_index"),
            custom_caption=body.get("custom_caption"),
            approved_time=body.get("approved_time"),
            publish_now=bool(body.get("publish_now", True)),
            account_id=body.get("account_id"),
        ))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Draft not found: {draft_id}")
    except PostError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/reels/drafts/{draft_id}/reject")
async def reels_drafts_reject(draft_id: str):
    from pipeline.reels_publisher import reject_draft
    res = await _run_sync(lambda: reject_draft(draft_id))
    if not res:
        raise HTTPException(status_code=404, detail=f"Draft not found or already published: {draft_id}")
    return res


@router.get("/reels/publish-log")
async def reels_publish_log(limit: int = 50):
    from pipeline.reels_publisher import _log_csv_path, list_publish_logs
    logs = await _run_sync(lambda: list_publish_logs(limit=limit))
    return {"logs": logs, "csv_path": str(_log_csv_path())}



# ------------------------------------------------------------------------------
# Clipping campaigns (Campaigns page): live lists from Content Rewards and Vyro, campaigns added
# from any other site by link / pasted rules, and the rules each campaign's clips follow.
# ------------------------------------------------------------------------------
@router.get("/campaigns")
async def campaigns_browse(refresh: bool = False):
    from pipeline.campaigns import browse
    return await _run_sync(lambda: browse(force=refresh))


@router.get("/campaigns/saved")
async def campaigns_saved():
    from pipeline.campaigns import list_saved
    return {"campaigns": await _run_sync(list_saved)}


@router.post("/campaigns/import")
async def campaigns_import(body: Dict[str, Any] = Body(...)):
    from pipeline.campaigns import import_link
    try:
        return await _run_sync(lambda: import_link(str(body.get("url") or ""), str(body.get("rules_text") or ""),
                                                   str(body.get("title") or "")))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/campaigns/{campaign_id}")
async def campaigns_details(campaign_id: str):
    from pipeline.campaigns import details
    c = await _run_sync(lambda: details(campaign_id))
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found. Press Refresh on the Campaigns page; it may have ended.")
    return c


@router.post("/campaigns/{campaign_id}/save")
async def campaigns_save(campaign_id: str):
    from pipeline.campaigns import save_campaign
    c = await _run_sync(lambda: save_campaign(campaign_id))
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found. Press Refresh on the Campaigns page; it may have ended.")
    return c


@router.patch("/campaigns/{campaign_id}")
async def campaigns_update(campaign_id: str, body: Dict[str, Any] = Body(...)):
    """Changes a saved campaign's rules ({"rules": {...}}, null drops a rule), pasted rules text or title."""
    from pipeline.campaigns import save_campaign, update_campaign
    c = await _run_sync(lambda: update_campaign(campaign_id, body))
    if c is None:  # editing rules of a browsed campaign saves it first
        if await _run_sync(lambda: save_campaign(campaign_id)):
            c = await _run_sync(lambda: update_campaign(campaign_id, body))
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return c


@router.delete("/campaigns/{campaign_id}")
async def campaigns_remove(campaign_id: str):
    """Takes a campaign off My campaigns (clips made for it keep their campaign info)."""
    from pipeline.campaigns import remove_campaign
    if not await _run_sync(lambda: remove_campaign(campaign_id)):
        raise HTTPException(status_code=404, detail="That campaign is not saved.")
    return {"removed": campaign_id}


# ------------------------------------------------------------------------------
# Completed live sessions: clips + full stream recording, deleted only by the user.
# ------------------------------------------------------------------------------
@router.get("/sessions")
async def get_completed_sessions():
    from core.clip_library import list_sessions
    sessions = await asyncio.get_running_loop().run_in_executor(None, list_sessions)
    running = {j.job_id for j in job_manager.list_jobs() if j.status == "live_recording"}
    return {"sessions": [s for s in sessions if s["job_id"] not in running]}


@router.get("/sessions/{job_id}/recording")
async def stream_session_recording(job_id: str, request: Request, download: bool = False):
    """The full stream recording, with Range support so the player can seek in hours of video."""
    from core.clip_library import session_recording
    rec = await asyncio.get_running_loop().run_in_executor(None, lambda: session_recording(job_id))
    if not rec:
        raise HTTPException(status_code=404, detail="This session has no stream recording (it was deleted or never kept).")
    size = rec.stat().st_size
    headers = {"Accept-Ranges": "bytes"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{rec.parent.name} - full stream.mp4"'
    rng = request.headers.get("range")
    if not rng or download:
        return FileResponse(str(rec), media_type="video/mp4", headers=headers)
    try:
        start_s, end_s = rng.replace("bytes=", "").split("-", 1)
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else size - 1
    except ValueError:
        raise HTTPException(status_code=416, detail="Bad range")
    if start >= size:
        raise HTTPException(status_code=416, detail="Range not satisfiable")
    # Serve at most 4 MB per request and close the file right away: on Windows an open handle
    # (a player paused mid-stream) would stop the user from deleting the recording.
    end = min(end, start + 4 * 1024 * 1024 - 1, size - 1)

    def read_part() -> bytes:
        with open(rec, "rb") as fh:
            fh.seek(start)
            return fh.read(end - start + 1)

    data = await asyncio.get_running_loop().run_in_executor(None, read_part)
    headers.update({"Content-Range": f"bytes {start}-{start + len(data) - 1}/{size}", "Content-Length": str(len(data))})
    return Response(content=data, status_code=206, media_type="video/mp4", headers=headers)


@router.delete("/sessions/{job_id}/recording")
async def delete_session_recording_route(job_id: str):
    """Deletes only the full stream recording (the clips stay). Called from the user's delete button."""
    from core.clip_library import delete_session_recording
    try:
        ok = await asyncio.get_running_loop().run_in_executor(None, lambda: delete_session_recording(job_id))
    except PermissionError:
        raise HTTPException(status_code=409, detail="The recording is still open somewhere (a video player or another "
                                                    "app). Close it and press Delete again.")
    if not ok:
        raise HTTPException(status_code=404, detail="No stream recording found for this session.")
    return {"deleted": "recording", "job_id": job_id}


@router.delete("/sessions/{job_id}")
async def delete_session_route(job_id: str):
    """Deletes a whole completed session: its clips and its recording. Only from the user's delete button."""
    from core.clip_library import delete_session
    if any(j.job_id == job_id and j.status == "live_recording" for j in job_manager.list_jobs()):
        raise HTTPException(status_code=409, detail="This session is still recording. Stop it first.")
    try:
        res = await asyncio.get_running_loop().run_in_executor(None, lambda: delete_session(job_id))
    except PermissionError:
        raise HTTPException(status_code=409, detail="A file of this session is still open somewhere (a video player or "
                                                    "another app). Close it and press Delete again.")
    if not res.pop("found", 0):
        raise HTTPException(status_code=404, detail="Session not found in the Clips folder.")
    return {"deleted": "session", "job_id": job_id, **res}
