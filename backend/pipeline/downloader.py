"""
Video & Audio Downloader Module for AutoShorts.
Implements Two-Stage Ingestion:
Stage 1: Audio-Only Ingestion (format='bestaudio') for fast virality analysis without downloading video pixels.
Stage 2: Targeted Video Ingestion (using yt-dlp download_ranges / --download-sections) to fetch only 30-60s viral segments.
Includes standard headers for anti-bot protection on YouTube, Twitch, and Kick.
"""

import copy
import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, Callable, Tuple, List, Union
import yt_dlp
import yt_dlp.utils
import yt_dlp.version

from core.config import UPLOADS_DIR, COOKIES_FROM_BROWSER, MAX_DOWNLOAD_QUALITY, COOKIES_FILE, LIVE_CAPTURE_SECONDS
from core.hardware import check_ffmpeg

logger = logging.getLogger("autoshorts.downloader")


def detect_js_runtimes() -> Optional[Dict[str, Dict]]:
    """
    Detects deno or node on PATH at startup.
    Returns e.g. {'deno': {}} or {'node': {}} for yt-dlp js_runtimes parameter.
    Logs which runtime is used, and warns if none is found.
    """
    if shutil.which("deno"):
        logger.info("Found JavaScript runtime for yt-dlp: deno")
        return {"deno": {}}
    elif shutil.which("node"):
        logger.info("Found JavaScript runtime for yt-dlp: node")
        return {"node": {}}
    else:
        logger.warning(
            "No JavaScript runtime (deno or node) found on PATH. "
            "YouTube formats may be skipped or restricted."
        )
        return None


DETECTED_JS_RUNTIMES = detect_js_runtimes()


_CACHED_NVENC_AVAILABLE: Optional[bool] = None
_CACHED_NVDEC_AVAILABLE: Optional[bool] = None

# Codecs supported by NVIDIA NVDEC (RTX 2050 / Ampere GA107 hardware decoders)
NVDEC_SUPPORTED_CODECS = {
    "h264", "avc", "avc1",
    "hevc", "h265", "hev1", "hvc1",
    "vp8", "vp9",
    "av1", "av01",
    "mjpeg", "mpeg1video", "mpeg2video", "mpeg4", "vc1"
}


def _codec_family(codec: str) -> str:
    """'avc1.640028' -> 'avc1', 'vp09.00.40.08' -> 'vp09', 'H264' -> 'h264'."""
    fam = str(codec).lower().strip().split(".", 1)[0]
    return {"vp09": "vp9", "vp08": "vp8"}.get(fam, fam)


def is_nvdec_available(codec: Optional[str] = None) -> bool:
    """
    Checks if NVIDIA NVDEC (cuda hwaccel) hardware decoding is available and functional.
    Probes ffmpeg with a minimal dummy decode to ensure NVDEC actually works on this GPU.
    If a specific codec is passed, also checks whether the codec is supported by NVDEC.
    """
    global _CACHED_NVDEC_AVAILABLE

    if codec:
        if _codec_family(codec) not in NVDEC_SUPPORTED_CODECS:
            return False

    if _CACHED_NVDEC_AVAILABLE is not None:
        return _CACHED_NVDEC_AVAILABLE

    try:
        ffmpeg_bin = get_ffmpeg_binary_path() or "ffmpeg"
        test_cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-hwaccel", "cuda", "-hwaccel_output_format", "cuda",
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
            "-f", "null", "-"
        ]
        res = subprocess.run(
            test_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        _CACHED_NVDEC_AVAILABLE = (res.returncode == 0)
    except Exception as e:
        logger.debug(f"NVDEC probe error: {e}")
        _CACHED_NVDEC_AVAILABLE = False

    return _CACHED_NVDEC_AVAILABLE


def get_live_decode_args(
    codec: Optional[str] = None,
    log_decision: bool = True
) -> Tuple[List[str], str]:
    """
    Returns hardware-accelerated decode arguments for live stream capture.
    Passes '-hwaccel cuda -hwaccel_output_format cuda' before the '-i' input flag
    when NVDEC is available on this GPU.
    Falls back to CPU decode (software) if NVDEC is unavailable or codec is unsupported.
    Logs the exact decode path and reason at the start of capture.
    """
    if codec:
        if _codec_family(codec) not in NVDEC_SUPPORTED_CODECS:
            reason = f"codec '{codec}' not supported by NVDEC"
            if log_decision:
                logger.warning(f"Live stream decode: CPU (software) (reason: {reason})")
            return [], reason

    if is_nvdec_available(codec):
        msg = "Live stream decode: NVDEC (cuda) on NVIDIA GPU"
        if log_decision:
            logger.info(msg)
        return ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"], msg
    else:
        reason = "NVDEC unavailable"
        if log_decision:
            logger.warning(f"Live stream decode: CPU (software) (reason: {reason})")
        return [], reason


def is_nvenc_available() -> bool:
    """
    Checks if NVIDIA NVENC (h264_nvenc) hardware acceleration is available and functional.
    Probes ffmpeg with a minimal dummy encode to ensure NVENC actually works on this GPU.
    """
    global _CACHED_NVENC_AVAILABLE
    if _CACHED_NVENC_AVAILABLE is not None:
        return _CACHED_NVENC_AVAILABLE

    try:
        _, encoders, _ = check_ffmpeg()
        if "h264_nvenc" not in encoders:
            _CACHED_NVENC_AVAILABLE = False
            return False

        ffmpeg_bin = get_ffmpeg_binary_path() or "ffmpeg"
        test_cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
            "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19",
            "-f", "null", "-"
        ]
        res = subprocess.run(
            test_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        _CACHED_NVENC_AVAILABLE = (res.returncode == 0)
    except Exception as e:
        logger.debug(f"NVENC probe error: {e}")
        _CACHED_NVENC_AVAILABLE = False

    return _CACHED_NVENC_AVAILABLE


def get_reencode_cut_args() -> List[str]:
    """
    Returns re-encode arguments for targeted section cuts:
    h264_nvenc (-preset p5 -cq 19) when available, else libx264 -preset veryfast -crf 18.
    Note: Does not log encoder execution here; the confirmation log is printed
    after confirming the encoder actually ran on the output stream.
    """
    if is_nvenc_available():
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]


def probe_video_stream_encoder(file_path: str) -> Optional[str]:
    """
    Runs ffprobe to detect the exact video encoder tag/codec used in the output stream
    (e.g., 'Lavc63.1.102 h264_nvenc', 'h264_nvenc', 'libx264').
    """
    try:
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream_tags=encoder:format_tags=encoder:stream=codec_name",
            "-of", "json",
            str(file_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout)
            streams = data.get("streams", [])
            if streams:
                v_stream = streams[0]
                tags = v_stream.get("tags", {})
                encoder = tags.get("encoder") or tags.get("ENCODER")
                if encoder:
                    return str(encoder).strip()
                codec_name = v_stream.get("codec_name")
                if codec_name:
                    return str(codec_name).strip()
            fmt = data.get("format", {})
            fmt_tags = fmt.get("tags", {})
            encoder = fmt_tags.get("encoder") or fmt_tags.get("ENCODER")
            if encoder:
                return str(encoder).strip()
    except Exception as e:
        logger.debug(f"Could not probe stream encoder for {file_path}: {e}")
    return None


class StderrCaptureLogger:
    """
    Logger wrapper for yt-dlp to capture FFmpeg output/stderr while passing through to application logger.
    Supports deepcopy preserving the shared line buffer across ladder rungs.
    """
    def __init__(self, forward_logger: logging.Logger, shared_lines: Optional[List[str]] = None):
        self.forward = forward_logger
        self.lines: List[str] = shared_lines if shared_lines is not None else []

    def __deepcopy__(self, memo):
        return StderrCaptureLogger(self.forward, self.lines)

    def debug(self, msg: str):
        self.lines.append(str(msg))
        self.forward.debug(msg)

    def info(self, msg: str):
        self.lines.append(str(msg))
        self.forward.info(msg)

    def warning(self, msg: str):
        self.lines.append(str(msg))
        self.forward.warning(msg)

    def error(self, msg: str):
        self.lines.append(str(msg))
        self.forward.error(msg)



def check_ytdlp_version() -> str:
    """
    Logs the yt-dlp version at startup.
    If it is older than 30 days, logs a warning to run: pip install -U yt-dlp
    """
    try:
        ver = getattr(yt_dlp.version, "__version__", "unknown")
        logger.info(f"yt-dlp version: {ver}")
        digits = [int(x) for x in re.findall(r"\d+", str(ver))[:3]]
        if len(digits) == 3:
            ver_date = datetime(digits[0], digits[1], digits[2])
            age_days = (datetime.now() - ver_date).days
            if age_days > 30:
                logger.warning(
                    f"Installed yt-dlp version ({ver}) is {age_days} days old (> 30 days). "
                    "YouTube frequently changes player signatures and anti-bot measures. "
                    "Run: pip install -U yt-dlp"
                )
        return str(ver)
    except Exception as e:
        logger.debug(f"Could not verify yt-dlp version: {e}")
        return "unknown"


# Check yt-dlp version on module startup
check_ytdlp_version()


def get_requested_min_height(max_quality: Optional[str] = None, is_audio: bool = False) -> int:
    """
    Computes requested minimum height:
    720 for 720p, 1080p, and Best settings; otherwise the selected max (e.g. 480 for 480p).
    For audio-only downloads, returns 0.
    """
    if is_audio:
        return 0
    q = (max_quality or MAX_DOWNLOAD_QUALITY or "1080p").lower().strip()
    if q in ("720", "720p", "1080", "1080p", "best", "max", "highest", "4k", "2160p", "1440p"):
        return 720
    digits = re.findall(r"\d+", q)
    if digits:
        return int(digits[0])
    return 720


def get_format_selector(max_quality: Optional[str] = None) -> str:
    """
    Returns optimal yt-dlp format selector based on Max download quality setting.
    Stops using format 18 (legacy 360p).
    Prefers H.264 (avc1) over AV1.
    Defaults to 1080p: 'bv*[height<=1080][vcodec^=avc1]+ba/bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b'.
    """
    q = (max_quality or MAX_DOWNLOAD_QUALITY or "1080p").lower().strip()
    if q in ("720", "720p"):
        return "bv*[height<=720][vcodec^=avc1]+ba/bv*[height<=720]+ba/b[height<=720]/bv*+ba/b"
    elif q in ("best", "max", "highest", "4k", "2160p", "1440p"):
        return "bv*[vcodec^=avc1]+ba/bv*+ba/b"
    else:
        # Default 1080p (prefers H.264/avc1 over AV1)
        return "bv*[height<=1080][vcodec^=avc1]+ba/bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b"


def extract_media_specs(info: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extracts resolution (width, height), fps, and format string from yt-dlp metadata.
    """
    width = int(info.get("width") or 0)
    height = int(info.get("height") or 0)
    fps = float(info.get("fps") or 30.0)
    fmt = info.get("format") or info.get("format_id") or "unknown"

    if (width <= 0 or height <= 0) and "requested_downloads" in info and info["requested_downloads"]:
        req = info["requested_downloads"][0]
        width = int(req.get("width") or width)
        height = int(req.get("height") or height)
        fps = float(req.get("fps") or fps)
        if fmt == "unknown":
            fmt = req.get("format") or req.get("format_id") or "unknown"

    if (width <= 0 or height <= 0) and "requested_formats" in info and info["requested_formats"]:
        for f in info["requested_formats"]:
            if f.get("vcodec") and f.get("vcodec") != "none":
                width = int(f.get("width") or width)
                height = int(f.get("height") or height)
                fps = float(f.get("fps") or fps)
                if fmt == "unknown":
                    fmt = f.get("format") or f.get("format_id") or "unknown"
                break

    return {
        "width": width,
        "height": height,
        "fps": round(fps, 2),
        "format": str(fmt),
    }


def configure_cookies(ydl_opts: Dict[str, Any], browser: Optional[str] = None, cookies_file: Optional[str] = None):
    """
    Configures cookie sources for yt-dlp:
    1. Netscape-format cookies.txt file takes precedence if provided and valid.
    2. Browser cookie extraction fallback if browser specified and not 'none'.
    Wrapped in try/except so cookie setup never crashes the pipeline.
    """
    try:
        # 1. cookies.txt file takes priority
        chosen_file = cookies_file or COOKIES_FILE
        if chosen_file and str(chosen_file).strip():
            c_path = Path(str(chosen_file).strip())
            if c_path.is_file():
                ydl_opts["cookiefile"] = str(c_path.resolve())
                logger.info(f"Using cookies file: {c_path.resolve()}")
                return
            else:
                logger.warning(f"Configured cookies file not found: {chosen_file}")

        # 2. Browser cookies fallback
        chosen_browser = browser if browser is not None else COOKIES_FROM_BROWSER
        if chosen_browser and str(chosen_browser).lower().strip() not in ("none", "false", "", "off"):
            ydl_opts["cookiesfrombrowser"] = (str(chosen_browser).strip(), None, None, None)
            logger.info(f"Configured cookies from browser: {chosen_browser}")
    except Exception as e:
        logger.warning(f"Failed to configure cookies: {e}. Proceeding without cookies.")
        ydl_opts.pop("cookiesfrombrowser", None)
        ydl_opts.pop("cookiefile", None)

# Standard headers to prevent Kick / Twitch / YouTube bot-protection blocks
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Ch-Ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}


def get_ffmpeg_binary_path() -> str:
    """
    Resolves the system FFmpeg binary executable path.
    Checks FFMPEG_PATH first, then PATH via shutil.which("ffmpeg").
    """
    env_path = os.getenv("FFMPEG_PATH", "").strip()
    if env_path:
        p = Path(env_path)
        if p.exists():
            return str(p.resolve())
        resolved = shutil.which(env_path)
        if resolved:
            return str(Path(resolved).resolve())
        raise FileNotFoundError(
            f"FFMPEG_PATH is set to '{env_path}', but the executable was not found."
        )
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        return str(Path(ffmpeg_path).resolve())
    raise FileNotFoundError(
        "FFmpeg executable not found. Install FFmpeg and add it to PATH, or set FFMPEG_PATH."
    )


def extract_clean_error(err: Exception) -> str:
    """
    Extracts the exact, user-readable error string from yt-dlp / FFmpeg exceptions.
    Strips internal module prefixes, ANSI escape codes, and traceback jargon so the UI displays
    clean notices like 'Video unavailable', 'Sign in to confirm your age', etc.
    """
    raw = str(err).strip()
    # Strip ANSI color/control codes (e.g., \x1b[0;31m, \x1b[0m, [0;31m)
    raw = re.sub(r'(?:\x1b|\x1B)\[[0-9;]*[a-zA-Z]', '', raw)
    raw = re.sub(r'\[[0-9]{1,2}(?:;[0-9]{1,2})*m', '', raw)
    # Strip "ERROR: "
    if raw.startswith("ERROR:"):
        raw = raw[6:].strip()
    # Strip "[extractor] id:" e.g. "[youtube] xxxxx: "
    clean = re.sub(r"^\[[\w\s-]+\]\s*[\w\-_]+:\s*", "", raw)
    # Strip common yt-dlp report issue notices
    clean = re.sub(r";\s*please report this issue.*$", "", clean, flags=re.IGNORECASE)
    # Strip multiple lines / traceback tail
    clean = clean.split("\n")[0].strip()
    low = clean.lower()
    if "not a bot" in low or "bot verification" in low:
        return BOT_CHECK_MESSAGE
    if "no video formats found" in low:
        return NO_FORMATS_MESSAGE
    return clean if clean else str(err)


# Signed-in YouTube only serves formats to its web player, whose JavaScript challenge yt-dlp solves
# with Deno/Node plus the yt-dlp-ejs scripts. Without the scripts every format is dropped.
NO_FORMATS_MESSAGE = (
    "YouTube didn't hand over any video for this link. yt-dlp needs its challenge solver for "
    "signed-in YouTube: in backend\\ run .\\venv\\Scripts\\pip.exe install -U yt-dlp yt-dlp-ejs, "
    "restart the backend and try again."
)


# YouTube's "Sign in to confirm you're not a bot": every client in the retry ladder gets it, so
# only signing in helps (cookies from a browser where the user is logged in to YouTube).
BOT_CHECK_MESSAGE = (
    "YouTube wants to check you're not a bot. Fix: open Settings, under 'YouTube sign-in' pick a "
    "browser where you're signed in to YouTube (Firefox works best), press Test, then try again. "
    "Without it, YouTube usually lifts the block within an hour."
)

_LOGIN_COOKIES = {"SAPISID", "__Secure-3PAPISID", "__Secure-1PSID", "__Secure-3PSID", "LOGIN_INFO", "SID"}


def test_browser_cookies(browser: str) -> Dict[str, Any]:
    """
    Can yt-dlp read this browser's cookies, and is it signed in to YouTube? Reads the cookie store
    locally (nothing is sent anywhere) and returns only counts, never cookie values.
    """
    from yt_dlp.cookies import SUPPORTED_BROWSERS, extract_cookies_from_browser
    name = (browser or "").strip().lower()
    if name not in SUPPORTED_BROWSERS:
        return {"ok": False, "signed_in": False, "message": f"'{browser}' is not a browser yt-dlp can read."}
    try:
        jar = extract_cookies_from_browser(name)
    except Exception as e:
        msg = extract_clean_error(e)
        low = msg.lower()
        if "could not copy" in low or "permission" in low or "locked" in low:
            hint = (f"{name.title()} is open and keeps its cookies locked. Close it completely (also from "
                    f"the taskbar tray) and press Test again, or use Firefox.")
        elif "dpapi" in low or "decrypt" in low or "app-bound" in low or "app_bound" in low:
            hint = (f"{name.title()} encrypts its cookies so other apps can't read them. Use Firefox "
                    f"instead (sign in to YouTube there once), or export a cookies.txt file.")
        elif "could not find" in low or "no such" in low or "not find" in low:
            hint = f"No {name.title()} profile was found on this PC."
        else:
            hint = f"Could not read {name.title()} cookies: {msg}"
        return {"ok": False, "signed_in": False, "message": hint}
    yt = [c for c in jar if c.domain.endswith("youtube.com") or c.domain.endswith("google.com")]
    signed_in = any(c.name in _LOGIN_COOKIES for c in yt)
    if signed_in:
        message = f"{name.title()} works and is signed in to YouTube. Clips will use it."
    elif yt:
        message = (f"{name.title()} cookies can be read, but you're not signed in to YouTube there. "
                   f"Sign in on youtube.com in {name.title()}, then test again.")
    else:
        message = f"{name.title()} cookies can be read, but it has never visited YouTube. Sign in on youtube.com there first."
    return {"ok": True, "signed_in": signed_in, "youtube_cookies": len(yt), "message": message}


def sanitize_filename_title(title: str, max_len: int = 50) -> str:
    """Removes special characters to produce a clean filename."""
    clean = re.sub(r'[\\/*?:"<>|]', "", title)
    clean = re.sub(r"\s+", "_", clean).strip("_")
    return clean[:max_len] if clean else "stream"


RETRY_LADDER_RUNGS: List[Tuple[str, str, Optional[List[str]]]] = [
    ("default", "default yt-dlp settings with no extractor_args", None),
    ("web_safari", "player_client ['web_safari', 'web'] with no cookies", ["web_safari", "web"]),
    ("ios", "player_client ['ios'] with no cookies", ["ios"]),
    ("tv", "player_client ['tv'] with no cookies", ["tv"]),
    ("android", "player_client ['android'] with no cookies", ["android"]),
]

# Cache winning rung per job so later downloads in the same job try it first
_JOB_WINNING_RUNG_CACHE: Dict[str, str] = {}


def is_ladder_retryable_error(e: Exception) -> bool:
    """
    Checks if an exception warrants retrying via the retry ladder:
    'page needs to be reloaded', 'Sign in', '403', 'SABR', or any extractor error.
    """
    raw = str(e).lower()
    trigger_words = (
        "page needs to be reloaded",
        "the page needs to be reloaded",
        "reloaded",
        "sign in",
        "403",
        "sabr",
        "extractor",
        "confirm you're not a bot",
        "confirm youâ€™re not a bot",
        "bot verification",
    )
    if any(w in raw for w in trigger_words):
        return True
    if isinstance(e, (yt_dlp.utils.ExtractorError, yt_dlp.utils.DownloadError)):
        return True
    return False


def download_with_retry_ladder(
    url: str,
    base_ydl_opts: Dict[str, Any],
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    min_height: int = 720,
    is_audio: bool = False,
    uid: Optional[str] = None,
    job_id: Optional[str] = None,
    log_prefix: str = "[Downloader]",
) -> Tuple[Dict[str, Any], str, str]:
    """
    Executes yt-dlp download with the required retry ladder and quality enforcement:
    1. A rung only counts as success if downloaded height >= requested minimum (720 for 720p/1080p/Best).
    2. If a rung succeeds but height < 720, remembers it as best-so-far, continues to next rung, keeping highest res.
    3. If all rungs finish, uses best-so-far result and logs warning that source is low quality.
    4. Logs each attempt: client, success/fail, and resolution as WIDTHxHEIGHT (landscape = 1920x1080, not swapped).
    5. Enforces total ladder time cap of 90s per download.
    6. Caches winning rung per job and tries it first for later downloads in the same job.
    
    Returns:
        (info, attempt_description, winning_rung_id)
    """
    start_ladder_time = time.monotonic()
    TOTAL_LADDER_TIMEOUT = 90.0

    # Ensure JS runtime is passed to yt-dlp so modern YouTube formats are not skipped
    if DETECTED_JS_RUNTIMES and "js_runtimes" not in base_ydl_opts:
        base_ydl_opts["js_runtimes"] = copy.deepcopy(DETECTED_JS_RUNTIMES)

    def _run_extract(opts: Dict[str, Any]) -> Dict[str, Any]:
        with yt_dlp.YoutubeDL(opts) as ydl:
            inf = ydl.extract_info(url, download=True)
            if not inf:
                raise ValueError("yt-dlp could not retrieve media info")
            return inf

    # Best-so-far tracking for resolutions below requested minimum
    best_info: Optional[Dict[str, Any]] = None
    best_attempt_label: str = ""
    best_rung_id: str = ""
    best_height: int = -1
    best_specs: Dict[str, Any] = {}

    # Check if user explicitly provided a cookie source
    has_user_cookies = False
    if cookies_file and str(cookies_file).strip() and Path(str(cookies_file).strip()).is_file():
        has_user_cookies = True
    elif cookies_from_browser and str(cookies_from_browser).lower().strip() not in ("none", "false", "", "off"):
        has_user_cookies = True

    # 1. Initial attempt with cookies if user configured them
    if has_user_cookies:
        elapsed = time.monotonic() - start_ladder_time
        remaining = max(5.0, TOTAL_LADDER_TIMEOUT - elapsed)
        init_opts = copy.deepcopy(base_ydl_opts)
        configure_cookies(init_opts, cookies_from_browser, cookies_file)
        init_opts["extractor_args"] = {"youtube": {"player_client": ["web_safari", "web"]}}
        init_opts["socket_timeout"] = max(5, min(int(remaining), 30))
        if uid and "outtmpl" in init_opts:
            init_opts["outtmpl"] = re.sub(re.escape(uid), f"{uid}_init", str(init_opts["outtmpl"]))

        client_str = "['web_safari', 'web'] (with cookies)"
        init_label = "Initial attempt (with cookies, player_client ['web_safari', 'web'])"

        try:
            logger.info(f"{log_prefix} Initial Attempt [client: {client_str}]: Starting...")
            info = _run_extract(init_opts)
            specs = extract_media_specs(info)
            w = specs["width"]
            h = specs["height"]
            res_str = f"{w}x{h}" if (w > 0 and h > 0) else ("audio-only" if is_audio else str(info.get("resolution") or "unknown"))

            if is_audio or h >= min_height:
                logger.info(f"{log_prefix} Initial Attempt [client: {client_str}]: SUCCESS - Resolution: {res_str}")
                if job_id:
                    _JOB_WINNING_RUNG_CACHE[job_id] = "init"
                return info, init_label, "init"
            else:
                logger.info(
                    f"{log_prefix} Initial Attempt [client: {client_str}]: BELOW_TARGET - Resolution: {res_str} "
                    f"(< {min_height}p). Storing as best-so-far and proceeding to ladder without cookies..."
                )
                best_info = info
                best_attempt_label = init_label
                best_rung_id = "init"
                best_height = h
                best_specs = specs
        except Exception as e:
            clean_err = extract_clean_error(e)
            logger.warning(f"{log_prefix} Initial Attempt [client: {client_str}]: FAIL - Error: {clean_err}. Entering retry ladder without cookies...")

    # 2. Ladder attempts: default, web_safari, ios, tv, android - ALWAYS with NO cookies
    # Prioritize winning rung cached for this job if present
    active_rungs = list(RETRY_LADDER_RUNGS)
    if job_id and job_id in _JOB_WINNING_RUNG_CACHE:
        cached_id = _JOB_WINNING_RUNG_CACHE[job_id]
        matching = [r for r in active_rungs if r[0] == cached_id]
        others = [r for r in active_rungs if r[0] != cached_id]
        if matching:
            logger.info(f"{log_prefix} Job cache hit: prioritizing previously winning rung '{cached_id}'")
            active_rungs = matching + others

    last_error: Optional[Exception] = None

    for rung_id, rung_desc, player_clients in active_rungs:
        elapsed = time.monotonic() - start_ladder_time
        remaining = TOTAL_LADDER_TIMEOUT - elapsed
        if remaining <= 0:
            logger.warning(f"{log_prefix} 90s ladder time cap reached ({elapsed:.1f}s >= {TOTAL_LADDER_TIMEOUT}s).")
            if best_info is not None:
                logger.warning(
                    f"{log_prefix} Using best-so-far result ({best_specs.get('width', 0)}x{best_specs.get('height', 0)} via {best_attempt_label}) due to 90s time cap. Source is low quality."
                )
                if job_id and best_rung_id:
                    _JOB_WINNING_RUNG_CACHE[job_id] = best_rung_id
                return best_info, best_attempt_label, best_rung_id
            raise TimeoutError(f"{log_prefix} Download timed out after 90 seconds across all ladder attempts.")

        ladder_opts = copy.deepcopy(base_ydl_opts)
        # Ensure NO cookies on ladder attempts
        ladder_opts.pop("cookiesfrombrowser", None)
        ladder_opts.pop("cookiefile", None)
        ladder_opts["socket_timeout"] = max(5, min(int(remaining), 30))

        if uid and "outtmpl" in ladder_opts:
            ladder_opts["outtmpl"] = re.sub(re.escape(uid), f"{uid}_{rung_id}", str(ladder_opts["outtmpl"]))

        if player_clients is not None:
            ladder_opts["extractor_args"] = {"youtube": {"player_client": list(player_clients)}}
            client_str = str(player_clients)
        else:
            ladder_opts.pop("extractor_args", None)
            client_str = "default (no extractor_args)"

        attempt_label = f"Ladder ({rung_id}): {rung_desc}"
        logger.info(f"{log_prefix} Rung ({rung_id}) [client: {client_str}]: Starting attempt...")

        try:
            info = _run_extract(ladder_opts)
            specs = extract_media_specs(info)
            w = specs["width"]
            h = specs["height"]
            res_str = f"{w}x{h}" if (w > 0 and h > 0) else ("audio-only" if is_audio else str(info.get("resolution") or "unknown"))

            if is_audio or h >= min_height:
                logger.info(f"{log_prefix} Rung ({rung_id}) [client: {client_str}]: SUCCESS - Resolution: {res_str}")
                if job_id:
                    _JOB_WINNING_RUNG_CACHE[job_id] = rung_id
                return info, attempt_label, rung_id
            else:
                logger.info(
                    f"{log_prefix} Rung ({rung_id}) [client: {client_str}]: BELOW_TARGET - Resolution: {res_str} "
                    f"(< {min_height}p). Storing as best-so-far and trying next rung..."
                )
                if h > best_height or best_info is None:
                    best_info = info
                    best_attempt_label = attempt_label
                    best_rung_id = rung_id
                    best_height = h
                    best_specs = specs
        except Exception as e:
            last_error = e
            clean_err = extract_clean_error(e)
            logger.warning(f"{log_prefix} Rung ({rung_id}) [client: {client_str}]: FAIL - Error: {clean_err}")
            # If no JS runtime exists, skip rungs that fail with "Only images are available"
            if not DETECTED_JS_RUNTIMES and "only images are available" in clean_err.lower():
                logger.warning(f"{log_prefix} Skipping rung ({rung_id}) due to 'Only images are available' and missing JS runtime.")
                continue
            if not is_ladder_retryable_error(e):
                logger.debug(f"{log_prefix} Continuing ladder after non-standard error: {clean_err}")

    # If all rungs finished without reaching requested min height, use best-so-far if available
    if best_info is not None:
        logger.warning(
            f"{log_prefix} All ladder rungs finished. No rung reached requested height of {min_height}p. "
            f"Using best-so-far result ({best_specs.get('width', 0)}x{best_specs.get('height', 0)} via {best_attempt_label}). "
            f"Source is low quality."
        )
        if job_id and best_rung_id:
            _JOB_WINNING_RUNG_CACHE[job_id] = best_rung_id
        return best_info, best_attempt_label, best_rung_id

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"{log_prefix} All download attempts in retry ladder failed.")


def _cut_audio_section(full_audio: Path, section: Tuple[float, Optional[float]], ffmpeg_bin: str) -> Path:
    """Cuts [start, end) of a downloaded audio track into a 16 kHz mono WAV, then deletes the full track."""
    start = float(section[0] or 0.0)
    end = float(section[1]) if section[1] else None
    dest = full_audio.with_suffix(".wav")
    cmd = [ffmpeg_bin or "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-i", str(full_audio)]
    if end is not None:
        cmd += ["-t", f"{max(0.0, end - start):.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", str(dest)]
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=1800)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size < 1024:
        raise RuntimeError(f"Could not cut {start:.0f}s-{end if end is not None else 'end'} out of the stream audio: "
                           f"{(proc.stderr or '').strip()[-300:] or 'FFmpeg made no audio'}")
    try:
        full_audio.unlink()
    except OSError:
        pass
    logger.info(f"[Stage 1] Cut {start:.0f}s-{(f'{end:.0f}s' if end is not None else 'the end')} from the full audio track "
                f"in {time.monotonic() - t0:.0f}s")
    return dest


def download_audio_only(
    url: str,
    output_dir: Optional[Path] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    job_id: Optional[str] = None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
    section: Optional[Tuple[float, Optional[float]]] = None,
) -> Dict[str, Any]:
    """
    section: (start, end) seconds of a long video (e.g. part of a past live stream); end None =
    to the end. Only that part is downloaded, so the audio file starts at `start`.

    Stage 1: Downloads ONLY the audio track (format='bestaudio/best') from YouTube, Twitch, or Kick.
    Extracts as clean 16kHz WAV for instant, zero-transcode consumption by Whisper and scipy RMS.
    
    Returns:
        dict: {
            "audio_path": str,
            "title": str,
            "duration": float,
            "thumbnail": str,
            "file_size": int,
        }
    """
    target_dir = Path(output_dir or UPLOADS_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)

    uid = uuid.uuid4().hex[:10]
    out_template = str(target_dir / f"audio_{uid}_%(title).50s.%(ext)s")

    def yt_progress_hook(d: Dict[str, Any]):
        if not progress_callback:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            percent = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = d.get("_speed_str", "").strip()
            progress_callback(percent, speed)
        elif status == "finished":
            progress_callback(100.0, "Extracting audio track...")

    ffmpeg_bin = get_ffmpeg_binary_path()
    # Part of a long video (past stream): download the WHOLE low-bitrate audio track with yt-dlp's
    # own fast downloader, then cut the part locally at the exact second. yt-dlp's download_ranges
    # (+ force_keyframes_at_cuts, needed for an exact start) pulls the section through FFmpeg at
    # about 2x real time: a 3 h part of an 11.6 h GTA 6 stream took ~90 min and the dashboard sat at
    # 8 % the whole time. The full 46 kbps track (231 MB) downloaded in 44 s and the cut took 71 s,
    # lining up with the old method to the sample (0.000 s offset).
    ydl_opts: Dict[str, Any] = {
        "format": "bestaudio[abr<=80]/bestaudio/best" if section else "bestaudio/best",
        "outtmpl": out_template,
        "ffmpeg_location": ffmpeg_bin,
        "http_headers": DEFAULT_HEADERS,
        "geo_bypass": True,
        "geo_bypass_country": "US",
        "nocheckcertificate": True,
        "no_check_certificate": True,
        "age_limit": None,
        "noplaylist": True,
        "quiet": False,
        "no_warnings": False,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "wav",
            "preferredquality": "192",
        }],
        # Force 16kHz mono output so Whisper receives exact 16000Hz waveform
        "postprocessor_args": [
            "-ar", "16000",
            "-ac", "1",
        ],
        "progress_hooks": [yt_progress_hook] if progress_callback else [],
    }
    if section:
        # Keep the native file: converting a whole 12 h track to WAV first would waste minutes and GBs.
        ydl_opts.pop("postprocessors")
        ydl_opts.pop("postprocessor_args")
        ydl_opts["concurrent_fragment_downloads"] = 8   # HLS/DASH fragments (Twitch, Kick VODs)

    logger.info(f"[Stage 1] Downloading lightweight audio track from URL: {url} (ffmpeg={ffmpeg_bin})")

    try:
        info, attempt_used, winning_rung = download_with_retry_ladder(
            url=url,
            base_ydl_opts=ydl_opts,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
            min_height=0,
            is_audio=True,
            uid=uid,
            job_id=job_id,
            log_prefix="[Stage 1]",
        )

        title = info.get("title") or "Online Audio"
        duration = float(info.get("duration") or 0.0)
        thumbnail = info.get("thumbnail") or ""

        # Locate the output .wav file on disk
        final_audio: Optional[Path] = None
        matches = list(target_dir.glob(f"audio_{uid}_{winning_rung}_*.wav"))
        if not matches:
            matches = list(target_dir.glob(f"audio_{uid}_*.wav"))
        if matches:
            final_audio = matches[0]
        else:
            all_matches = list(target_dir.glob(f"audio_{uid}_*"))
            if all_matches:
                final_audio = all_matches[0]

        if section:
            final_audio = None
            full = [p for p in target_dir.glob(f"audio_{uid}_*")
                    if p.is_file() and p.suffix.lower() not in (".part", ".ytdl", ".wav")]
            if full:
                final_audio = _cut_audio_section(full[0], section, ffmpeg_bin)

        if not final_audio or not final_audio.exists():
            raise FileNotFoundError(f"Extracted audio file not found in {target_dir}")

        file_size = final_audio.stat().st_size
        logger.info(f"[Stage 1] Audio file ready: {final_audio.name} ({file_size / 1024 / 1024:.2f} MB, {duration:.1f}s, via {attempt_used})")

        return {
            "audio_path": str(final_audio.resolve()),
            "filename": final_audio.name,
            "title": title,
            "duration": duration,
            "thumbnail": thumbnail,
            "file_size": file_size,
        }

    except yt_dlp.utils.DownloadError as e:
        clean_msg = extract_clean_error(e)
        logger.error(f"[Stage 1] yt-dlp DownloadError for '{url}': {clean_msg}")
        raise yt_dlp.utils.DownloadError(clean_msg)
    except Exception as e:
        clean_msg = extract_clean_error(e)
        logger.error(f"[Stage 1] Audio download failed for '{url}': {clean_msg}")
        raise RuntimeError(clean_msg)


def download_video_section(
    url: str,
    start_time: float,
    end_time: float,
    output_dir: Optional[Path] = None,
    output_filename: Optional[str] = None,
    max_quality: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    job_id: Optional[str] = None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """
    Stage 2: Targeted Fetch.
    Downloads ONLY the specific 30-to-60-second video segment from YouTube/Twitch/Kick
    using yt-dlp's download_ranges (--download-sections "*<start>-<end>") feature.
    Re-encodes the section instead of stream copy so keyframes and high-res streams are preserved.
    Uses GPU h264_nvenc (-preset p5 -cq 19) when available, else CPU libx264 (-preset veryfast -crf 18).
    
    Returns:
        dict: {
            "file_path": str,
            "filename": str,
            "start_time": float,
            "end_time": float,
            "duration": float,
            "file_size": int,
            "width": int,
            "height": int,
            "fps": float,
            "format": str,
            "low_quality_warning": Optional[str],
        }
    """
    target_dir = Path(output_dir or UPLOADS_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)

    uid = uuid.uuid4().hex[:8]
    c_dur = round(max(1.0, end_time - start_time), 2)
    s_int = int(start_time)
    e_int = int(end_time)

    if output_filename:
        out_template = str(target_dir / output_filename)
    else:
        out_template = str(target_dir / f"clip_{uid}_{s_int}_{e_int}_%(title).40s.%(ext)s")

    def yt_progress_hook(d: Dict[str, Any]):
        if not progress_callback:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            percent = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = d.get("_speed_str", "").strip()
            progress_callback(percent, speed)
        elif status == "finished":
            progress_callback(100.0, f"Targeted section {s_int}s-{e_int}s ready.")

    ffmpeg_bin = get_ffmpeg_binary_path()
    format_selector = get_format_selector(max_quality)
    cut_args = get_reencode_cut_args()
    capture_logger = StderrCaptureLogger(logger)

    ydl_opts: Dict[str, Any] = {
        "format": format_selector,
        "merge_output_format": "mp4",
        "outtmpl": out_template,
        "ffmpeg_location": ffmpeg_bin,
        "http_headers": DEFAULT_HEADERS,
        "geo_bypass": True,
        "geo_bypass_country": "US",
        "nocheckcertificate": True,
        "no_check_certificate": True,
        "age_limit": None,
        "noplaylist": True,
        "quiet": False,
        "no_warnings": False,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "logger": capture_logger,
        # Re-encode section instead of stream copy to ensure accurate keyframes & high-res stream retention
        "force_keyframes_at_cuts": True,
        "postprocessor_args": {
            "ffmpeg": cut_args,
        },
        "external_downloader_args": {
            "ffmpeg_o": cut_args,
        },
        # Targeted download range: fetches ONLY start_time to end_time
        "download_ranges": yt_dlp.utils.download_range_func(None, [(start_time, end_time)]),
        "progress_hooks": [yt_progress_hook] if progress_callback else [],
    }

    logger.info(
        f"[Stage 2] Downloading targeted video section: [{start_time:.1f}s - {end_time:.1f}s] ({c_dur}s) from {url} "
        f"(format='{format_selector}', ffmpeg={ffmpeg_bin})"
    )

    try:
        min_h = get_requested_min_height(max_quality, is_audio=False)
        info, attempt_used, winning_rung = download_with_retry_ladder(
            url=url,
            base_ydl_opts=ydl_opts,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
            min_height=min_h,
            is_audio=False,
            uid=uid,
            job_id=job_id,
            log_prefix="[Stage 2]",
        )

        final_file: Optional[Path] = None
        matches = list(target_dir.glob(f"clip_{uid}_{winning_rung}_*.mp4"))
        if not matches:
            matches = list(target_dir.glob(f"clip_{uid}_*.mp4"))
        if matches:
            final_file = matches[0]
        else:
            all_matches = list(target_dir.glob(f"clip_{uid}_*"))
            if all_matches:
                final_file = all_matches[0]

        if not final_file or not final_file.exists():
            if "requested_downloads" in info and info["requested_downloads"]:
                req_path = info["requested_downloads"][0].get("filepath")
                if req_path and Path(req_path).exists():
                    final_file = Path(req_path)

        if not final_file or not final_file.exists():
            raise FileNotFoundError(f"Targeted section output file not found in {target_dir}")

        # Clean up any non-winning rung temporary files
        for other_f in target_dir.glob(f"clip_{uid}_*"):
            if other_f != final_file and other_f.is_file():
                try:
                    other_f.unlink()
                except Exception:
                    pass

        file_size = final_file.stat().st_size
        specs = extract_media_specs(info)
        width = specs["width"]
        height = specs["height"]
        fps = specs["fps"]
        fmt = specs["format"]

        logger.info(
            f"[Stage 2] Section saved: {final_file.name} "
            f"({file_size / 1024 / 1024:.2f} MB, format='{fmt}', resolution={width}x{height}, fps={fps:.1f}, via {attempt_used})"
        )

        # Confirm whether NVENC actually ran:
        # Check ffmpeg stderr for "Stream #0:0... -> h264 (h264_nvenc)" or check encoder used in output via ffprobe
        actual_encoder = probe_video_stream_encoder(str(final_file.resolve()))
        nvenc_in_logs = any(
            ("h264_nvenc" in line and ("->" in line or "stream" in line.lower() or "encoder" in line.lower()))
            for line in capture_logger.lines
        )
        is_nvenc_confirmed = bool((actual_encoder and "nvenc" in actual_encoder.lower()) or nvenc_in_logs)

        if is_nvenc_confirmed:
            logger.info("Re-encoding section cut using GPU h264_nvenc (-preset p5 -cq 19)")
            logger.info(f"[Stage 2] Output stream confirmed encoder: {actual_encoder or 'h264_nvenc'}")
        else:
            used_enc = actual_encoder or ("libx264" if not is_nvenc_available() else "unknown")
            logger.info("Re-encoding section cut using CPU libx264 (-preset veryfast -crf 18)")
            logger.info(f"[Stage 2] Output stream confirmed encoder: {used_enc}")

        low_q_warning: Optional[str] = None
        if 0 < height < 720:
            low_q_warning = f"Source is low quality ({height}p), output will be blurry"
            logger.warning(low_q_warning)

        return {
            "file_path": str(final_file.resolve()),
            "filename": final_file.name,
            "start_time": start_time,
            "end_time": end_time,
            "duration": c_dur,
            "file_size": file_size,
            "width": width,
            "height": height,
            "fps": fps,
            "format": fmt,
            "low_quality_warning": low_q_warning,
        }

    except yt_dlp.utils.DownloadError as e:
        clean_msg = extract_clean_error(e)
        logger.error(f"[Stage 2] yt-dlp DownloadError for section {start_time}-{end_time}: {clean_msg}")
        raise yt_dlp.utils.DownloadError(clean_msg)
    except Exception as e:
        clean_msg = extract_clean_error(e)
        logger.error(f"[Stage 2] Section download failed for {start_time}-{end_time}: {clean_msg}")
        raise RuntimeError(clean_msg)


def probe_live_status(
    url: str,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Metadata-only yt-dlp probe (download=False) that reports whether a URL is currently live.
    A live URL must not go through download_audio_only: yt-dlp would record it in real time
    until the broadcast ends, so transcription (and the GPU) would never start.

    Returns {"is_live": bool, "live_status": str | None, "title": str}. Never raises; on probe
    failure it returns is_live=False so the normal VOD path (with its retry ladder) runs.
    """
    if not (isinstance(url, str) and url.startswith(("http://", "https://"))):
        return {"is_live": False, "live_status": None, "title": ""}
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "geo_bypass": True,
        "nocheckcertificate": True,
        "socket_timeout": 20,
        "http_headers": DEFAULT_HEADERS,
        # Full resolve (follows /live and channel redirects) but never fails on format selection.
        "ignore_no_formats_error": True,
    }
    if DETECTED_JS_RUNTIMES:
        opts["js_runtimes"] = copy.deepcopy(DETECTED_JS_RUNTIMES)
    configure_cookies(opts, cookies_from_browser, cookies_file)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False) or {}
        live_status = info.get("live_status")
        is_live = bool(info.get("is_live")) or live_status == "is_live"
        logger.info(f"[Probe] live_status={live_status!r} is_live={is_live} for '{info.get('title', '')}'")
        return {"is_live": is_live, "live_status": live_status, "title": info.get("title") or ""}
    except Exception as e:
        logger.warning(f"[Probe] Live-status probe failed ({extract_clean_error(e)}); assuming not live.")
        return {"is_live": False, "live_status": None, "title": ""}


def resolve_live_stream_urls(
    url: str,
    max_quality: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Resolves a live page URL (YouTube/Twitch/Kick) to direct HLS URLs FFmpeg can read.
    Direct media URLs (.m3u8/.ts/...) and non-platform URLs are returned unchanged.

    YouTube live exposes separate video-only and audio-only HLS formats; Twitch/Kick expose
    muxed ones. Video+audio is requested first, then a muxed format. With a merge, info["url"]
    is empty and the two URLs are in requested_formats.

    Returns {"video_url", "audio_url" (None when muxed), "title", "thumbnail", "vcodec"}.
    Raises if yt-dlp cannot resolve a platform URL.
    """
    out: Dict[str, Any] = {"video_url": url, "audio_url": None, "title": "Live Stream", "thumbnail": "", "vcodec": "h264"}
    low = str(url).lower()
    is_platform = any(h in low for h in ("twitch.tv", "youtube.com", "youtu.be", "kick.com"))
    if not low.startswith(("http://", "https://")) or not is_platform or low.endswith((".m3u8", ".mpd", ".flv", ".mp4", ".ts")):
        return out

    logger.info(f"[Live] Resolving live stream URL with yt-dlp: {url}")
    q = (max_quality or MAX_DOWNLOAD_QUALITY or "1080p").lower().strip()
    digits = re.findall(r"\d+", q)
    max_h = 0 if q in ("best", "max", "highest") else (int(digits[0]) if digits else 1080)
    hf = f"[height<={max_h}]" if max_h else ""
    opts: Dict[str, Any] = {
        "format": f"bv*{hf}+ba/b{hf}/bv*+ba/b",
        "noplaylist": True,
        "http_headers": DEFAULT_HEADERS,
        "quiet": True,
        "no_warnings": True,
        "geo_bypass": True,
        "nocheckcertificate": True,
    }
    if DETECTED_JS_RUNTIMES:
        opts["js_runtimes"] = copy.deepcopy(DETECTED_JS_RUNTIMES)
    configure_cookies(opts, cookies_from_browser, cookies_file)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False) or {}
    req_fmts = info.get("requested_formats") or []
    if len(req_fmts) >= 2 and all(f.get("url") for f in req_fmts[:2]):
        out["video_url"], out["audio_url"] = req_fmts[0]["url"], req_fmts[1]["url"]
        out["vcodec"] = req_fmts[0].get("vcodec") or "h264"
    elif info.get("url"):
        out["video_url"] = info["url"]
        out["vcodec"] = info.get("vcodec") or "h264"
    else:
        raise RuntimeError("yt-dlp returned no playable stream URL for this live stream")
    out["title"] = info.get("title") or out["title"]
    out["thumbnail"] = info.get("thumbnail") or ""
    logger.info(f"[Live] Resolved live stream: '{out['title']}' (codec: {out['vcodec']}, split audio: {bool(out['audio_url'])})")
    return out


def capture_live_stream(
    url: str,
    output_path: Optional[Union[str, Path]] = None,
    duration: Optional[float] = None,
    output_dir: Optional[Path] = None,
    max_quality: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    apply_filters: bool = False,
    filter_chain: Optional[str] = None,
    job_id: Optional[str] = None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """
    Captures or continuously records an incoming live stream URL (e.g. Twitch, YouTube Live, HLS/m3u8, RTMP,
    or a continuous local stream for testing).
    
    Uses hardware-accelerated NVDEC decode on NVIDIA GPU (-hwaccel cuda -hwaccel_output_format cuda)
    passed before the '-i' input flag. Probes NVDEC support at startup and falls back to CPU decode
    if NVDEC is unavailable or fails to initialize.
    
    If filters are applied before cutting/saving, inserts 'hwdownload,format=nv12' right after the
    hardware-decoded input to bring frames back to CPU memory before the filter chain.
    If no filters are applied at the capture stage, passes the hwaccel flags directly without format conversion.
    """
    target_dir = Path(output_dir or UPLOADS_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)

    uid = uuid.uuid4().hex[:10]
    stream_duration = float(duration or 0.0)

    # 1. Resolve online live platform URLs (Twitch, YouTube Live, Kick) via yt-dlp to direct stream HLS/URL
    try:
        res = resolve_live_stream_urls(url, max_quality, cookies_from_browser, cookies_file)
    except Exception as e_res:
        logger.warning(f"[Live] Direct stream URL extraction failed ({e_res}), passing URL directly to FFmpeg")
        res = {"video_url": url, "audio_url": None, "title": "Live Stream", "thumbnail": "", "vcodec": "h264"}
    stream_url = res["video_url"]
    audio_url: Optional[str] = res["audio_url"]  # set when the platform serves audio as a separate stream
    title = res["title"]
    thumbnail = res["thumbnail"]
    v_codec = res["vcodec"]

    # 2. Determine output file path
    if output_path:
        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)
    else:
        safe_title = sanitize_filename_title(title, max_len=40)
        out_file = target_dir / f"live_{uid}_{safe_title}.mp4"

    ffmpeg_bin = get_ffmpeg_binary_path() or "ffmpeg"

    # 3. Probe and log decode path: NVDEC (cuda) vs CPU (software)
    hw_decode_args, decode_desc = get_live_decode_args(codec=v_codec, log_decision=True)
    use_nvdec = bool(hw_decode_args)

    # Helper function to construct and execute ffmpeg command
    def _execute_ffmpeg_capture(hw_args: List[str]) -> subprocess.CompletedProcess:
        # -copyts keeps separate live audio/video feeds aligned by broadcast time (see live_recorder).
        cmd = [ffmpeg_bin, "-y", "-hide_banner"] + (["-copyts"] if audio_url else [])
        # Pass hwaccel args BEFORE -i
        if hw_args:
            cmd.extend(hw_args)

        # For local file continuous stream testing, add -re if input is a local file
        if Path(str(stream_url)).exists():
            cmd.append("-re")

        cmd.extend(["-i", str(stream_url)])
        if audio_url:
            # hwaccel flags above apply only to the video input; map video from 0, audio from 1.
            cmd.extend(["-i", str(audio_url), "-map", "0:v:0", "-map", "1:a:0"])

        if duration and float(duration) > 0:
            cmd.extend(["-t", str(float(duration))])

        # Filter handling:
        # If filters are applied at capture stage, insert 'hwdownload,format=nv12'
        # right after the hardware-decoded input to bring frames back to CPU memory.
        effective_filters = filter_chain if (apply_filters and filter_chain) else None
        if effective_filters and str(effective_filters).strip():
            if hw_args:
                vf_str = f"hwdownload,format=nv12,{effective_filters}"
            else:
                vf_str = str(effective_filters)
            cmd.extend(["-vf", vf_str])
            if is_nvenc_available():
                cmd.extend(["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"])
            else:
                cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
        else:
            # No filters applied at capture stage:
            # If NVDEC is used, encode directly with NVENC (GPU-to-GPU zero-copy)
            if hw_args:
                if is_nvenc_available():
                    cmd.extend(["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"])
                else:
                    cmd.extend(["-vf", "hwdownload,format=nv12", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])
            else:
                if is_nvenc_available():
                    cmd.extend(["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"])
                else:
                    cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"])

        cmd.extend(["-c:a", "aac", "-b:a", "192k", str(out_file)])
        logger.info(f"[Live] Executing capture: {' '.join(cmd)}")
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=max(60, int((duration or 30) * 3)))

    try:
        res = _execute_ffmpeg_capture(hw_decode_args)
        if res.returncode != 0:
            err_output = res.stderr or "FFmpeg exited with error"
            if use_nvdec:
                logger.warning(f"NVDEC live stream decode failed (code {res.returncode}): {err_output[:300]}. Falling back to CPU decode (software)...")
                logger.warning("Live stream decode: CPU (software) (reason: NVDEC runtime error)")
                use_nvdec = False
                res_fallback = _execute_ffmpeg_capture([])
                if res_fallback.returncode != 0:
                    raise RuntimeError(f"Live stream capture failed on CPU fallback: {res_fallback.stderr[:300]}")
            else:
                raise RuntimeError(f"Live stream capture failed on CPU: {err_output[:300]}")
    except Exception as e:
        if use_nvdec:
            logger.warning(f"NVDEC execution error ({e}). Falling back to CPU decode (software)...")
            logger.warning("Live stream decode: CPU (software) (reason: NVDEC exception)")
            use_nvdec = False
            res_fallback = _execute_ffmpeg_capture([])
            if res_fallback.returncode != 0:
                raise RuntimeError(f"Live stream capture failed: {res_fallback.stderr[:300]}")
        else:
            raise

    if not out_file.exists() or out_file.stat().st_size == 0:
        raise FileNotFoundError(f"Captured live stream file was not created or empty: {out_file}")

    file_size = out_file.stat().st_size
    actual_encoder = probe_video_stream_encoder(str(out_file))

    # Probe dimensions and duration using ffprobe
    w, h, fps = 1920, 1080, 30.0
    try:
        probe_cmd = [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,duration",
            "-show_entries", "format=duration",
            "-of", "json", str(out_file)
        ]
        p_res = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=10)
        if p_res.returncode == 0 and p_res.stdout:
            p_data = json.loads(p_res.stdout)
            streams = p_data.get("streams", [])
            if streams:
                w = int(streams[0].get("width") or w)
                h = int(streams[0].get("height") or h)
                r_fr = streams[0].get("r_frame_rate", "30/1")
                if "/" in str(r_fr):
                    num, den = r_fr.split("/")
                    fps = round(float(num) / max(1.0, float(den)), 2)
            fmt_dur = float(p_data.get("format", {}).get("duration") or (streams[0].get("duration") if streams else 0.0) or 0.0)
            if fmt_dur > 0:
                stream_duration = fmt_dur
    except Exception as e_probe:
        logger.debug(f"[Live] ffprobe error on captured stream: {e_probe}")

    logger.info(
        f"[Live] Live stream captured successfully: {out_file.name} "
        f"({file_size / 1024 / 1024:.2f} MB, {stream_duration:.1f}s, {w}x{h} @ {fps}fps, "
        f"decode={'NVDEC (cuda)' if use_nvdec else 'CPU (software)'}, encoder={actual_encoder or 'h264_nvenc'})"
    )

    low_q_warning = None
    if 0 < h < 720:
        low_q_warning = f"Source is low quality ({h}p), output will be blurry"
        logger.warning(low_q_warning)

    return {
        "file_path": str(out_file.resolve()),
        "filename": out_file.name,
        "title": title,
        "duration": stream_duration,
        "thumbnail": thumbnail,
        "file_size": file_size,
        "width": w,
        "height": h,
        "fps": fps,
        "format": "mp4",
        "decode_path": "NVDEC (cuda) on NVIDIA GPU" if use_nvdec else "CPU (software)",
        "encoder": actual_encoder or "h264_nvenc",
        "low_quality_warning": low_q_warning,
    }


def download_stream_video(
    url: str,
    output_dir: Optional[Path] = None,
    max_quality: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    job_id: Optional[str] = None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """
    Fallback full video download if full stream ingestion is explicitly requested.
    """
    target_dir = Path(output_dir or UPLOADS_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)

    uid = uuid.uuid4().hex[:10]
    out_template = str(target_dir / f"ytdl_{uid}_%(title).60s.%(ext)s")

    def yt_progress_hook(d: Dict[str, Any]):
        if not progress_callback:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            percent = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = d.get("_speed_str", "").strip()
            progress_callback(percent, speed)

    ffmpeg_bin = get_ffmpeg_binary_path()
    format_selector = get_format_selector(max_quality)

    ydl_opts: Dict[str, Any] = {
        "format": format_selector,
        "merge_output_format": "mp4",
        "outtmpl": out_template,
        "ffmpeg_location": ffmpeg_bin,
        "http_headers": DEFAULT_HEADERS,
        "geo_bypass": True,
        "geo_bypass_country": "US",
        "nocheckcertificate": True,
        "no_check_certificate": True,
        "age_limit": None,
        "noplaylist": True,
        "quiet": False,
        "no_warnings": False,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "progress_hooks": [yt_progress_hook] if progress_callback else [],
    }

    # Pass hardware-accelerated NVDEC decode flags to external downloader when available
    if is_nvdec_available():
        ydl_opts["external_downloader_args"] = {
            "ffmpeg_i": ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        }

    # Check live status BEFORE downloading: a live URL would otherwise be recorded until the stream ends.
    live_probe = probe_live_status(url, cookies_from_browser, cookies_file)
    if live_probe["is_live"]:
        logger.info(f"[Stream] Active live stream detected ('{live_probe['title']}'). Capturing {LIVE_CAPTURE_SECONDS}s window...")
        return capture_live_stream(
            url=url,
            duration=LIVE_CAPTURE_SECONDS,
            output_dir=target_dir,
            max_quality=max_quality,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
            job_id=job_id,
            progress_callback=progress_callback,
        )

    try:
        min_h = get_requested_min_height(max_quality, is_audio=False)
        info, attempt_used, winning_rung = download_with_retry_ladder(
            url=url,
            base_ydl_opts=ydl_opts,
            cookies_from_browser=cookies_from_browser,
            cookies_file=cookies_file,
            min_height=min_h,
            is_audio=False,
            uid=uid,
            job_id=job_id,
            log_prefix="[Stream]",
        )

        title = info.get("title") or "Online Video"
        duration = float(info.get("duration") or 0.0)
        thumbnail = info.get("thumbnail") or ""

        # If detected as an active live stream, route via capture_live_stream with NVDEC
        if info.get("is_live") or info.get("live_status") == "is_live":
            logger.info(f"[Stream] Active live stream detected ('{title}'). Capturing via NVDEC pipeline...")
            return capture_live_stream(
                url=url,
                output_dir=target_dir,
                max_quality=max_quality,
                cookies_from_browser=cookies_from_browser,
                cookies_file=cookies_file,
                job_id=job_id,
                progress_callback=progress_callback,
            )

        matches = list(target_dir.glob(f"ytdl_{uid}_{winning_rung}_*.mp4"))
        if not matches:
            matches = list(target_dir.glob(f"ytdl_{uid}_*.mp4"))
        final_file = matches[0] if matches else list(target_dir.glob(f"ytdl_{uid}_*"))[0]
        file_size = final_file.stat().st_size
        specs = extract_media_specs(info)
        width = specs["width"]
        height = specs["height"]
        fps = specs["fps"]
        fmt = specs["format"]

        # Clean up any non-winning rung temporary files
        for other_f in target_dir.glob(f"ytdl_{uid}_*"):
            if other_f != final_file and other_f.is_file():
                try:
                    other_f.unlink()
                except Exception:
                    pass

        logger.info(
            f"Full stream downloaded: {final_file.name} "
            f"({file_size / 1024 / 1024:.2f} MB, format='{fmt}', resolution={width}x{height}, fps={fps:.1f}, via {attempt_used})"
        )

        low_q_warning: Optional[str] = None
        if 0 < height < 720:
            low_q_warning = f"Source is low quality ({height}p), output will be blurry"
            logger.warning(low_q_warning)

        return {
            "file_path": str(final_file.resolve()),
            "filename": final_file.name,
            "title": title,
            "duration": duration,
            "thumbnail": thumbnail,
            "file_size": file_size,
            "width": width,
            "height": height,
            "fps": fps,
            "format": fmt,
            "low_quality_warning": low_q_warning,
        }
    except yt_dlp.utils.DownloadError as e:
        clean_msg = extract_clean_error(e)
        logger.error(f"yt-dlp DownloadError for '{url}': {clean_msg}")
        raise yt_dlp.utils.DownloadError(clean_msg)
    except Exception as e:
        clean_msg = extract_clean_error(e)
        logger.error(f"Download failed for '{url}': {clean_msg}")
        raise RuntimeError(clean_msg)
