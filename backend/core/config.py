from pathlib import Path
from typing import Dict, Optional
import os
import re

# Project root & .env loading (pure stdlib; skipped when tests isolate BACKEND_BASE_DIR unless explicit)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_DOTENV = PROJECT_ROOT / ".env"


def load_dotenv(dotenv_path: Optional[Path] = None, override: bool = False) -> None:
    """Loads key=value pairs from .env into os.environ without logging or printing secrets."""
    path = Path(dotenv_path or os.getenv("AUTOSHORTS_DOTENV_PATH") or _DEFAULT_DOTENV)
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            val = val.strip()
            if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                val = val[1:-1]
            if override or key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


if os.getenv("AUTOSHORTS_DOTENV_PATH") or not os.getenv("BACKEND_BASE_DIR"):
    load_dotenv()


def active_dotenv_path() -> Path:
    return Path(os.getenv("AUTOSHORTS_DOTENV_PATH") or _DEFAULT_DOTENV)


def update_dotenv_keys(updates: Dict[str, str], dotenv_path: Optional[Path] = None) -> bool:
    """Atomically updates or appends keys in .env and os.environ. Never prints values."""
    path = Path(dotenv_path or active_dotenv_path())
    for k, v in updates.items():
        os.environ[k] = str(v)
    if not path.exists():
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    seen = set()
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            raw_k = stripped.split("=", 1)[0].strip()
            if raw_k.startswith("export "):
                raw_k = raw_k[7:].strip()
            if raw_k in updates:
                new_lines.append(f"{raw_k}={updates[raw_k]}")
                seen.add(raw_k)
                continue
        new_lines.append(line)
    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")
    tmp = path.with_suffix(".env.tmp")
    tmp.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    tmp.replace(path)
    return True


_SECRET_QUERY_RE = re.compile(
    r"((?:access_token|client_secret|fb_exchange_token|ig_refresh_token|key)=)([^&\s\"']+)",
    re.I,
)
_AUTH_HEADER_RE = re.compile(r"((?:Bearer|OAuth)\s+)([A-Za-z0-9._\-]{8,})", re.I)
_TOKEN_VALUE_RE = re.compile(
    r"\b(?:"
    r"IGAA[A-Za-z0-9._-]+|"
    r"EAA[A-Za-z0-9._-]+|"
    r"AIza[0-9A-Za-z\-_]{20,}|"
    r"sk-[A-Za-z0-9\-_]{16,}|"
    r"gsk_[A-Za-z0-9]{16,}|"
    r"ya29\.[A-Za-z0-9._-]+|"
    r"GOCSPX-[A-Za-z0-9._-]+"
    r")"
)
_SECRET_ENV_KEYS = (
    "IG_ACCESS_TOKEN",
    "META_APP_SECRET",
    "YOUTUBE_CLIENT_SECRET",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GROQ_API_KEY",
    "OPENVERSE_CLIENT_SECRET",
)


def redact_secrets(text: str) -> str:
    """Scrubs tokens and API secrets from error strings and log lines."""
    if not text:
        return ""
    s = str(text)
    s = _SECRET_QUERY_RE.sub(r"\1[REDACTED]", s)
    s = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", s)
    s = _TOKEN_VALUE_RE.sub("[REDACTED]", s)
    for env_key in (*_SECRET_ENV_KEYS, *(k for k in list(os.environ) if k.startswith("ACCT_"))):
        val = (os.getenv(env_key) or "").strip()
        if len(val) >= 8 and val != "your_key_here":
            s = s.replace(val, "[REDACTED]")
    return s


# Base directory for the backend
BASE_DIR = Path(os.getenv("BACKEND_BASE_DIR") or Path(__file__).resolve().parent.parent).resolve()

# Storage directories
STORAGE_DIR = BASE_DIR / "storage"
UPLOADS_DIR = STORAGE_DIR / "uploads"
OUTPUT_DIR = STORAGE_DIR / "output"
AUDIO_DIR = STORAGE_DIR / "audio"

# Permanent clip library: every finished clip is moved here (one folder per job) and is only
# ever deleted by the user from the app. Default: <project>/Clips next to backend/ and frontend/.
CLIPS_DIR = Path(os.getenv("CLIPS_DIR", str(BASE_DIR.parent / "Clips"))).resolve()

# Learned editing rules document (at workspace root by default; isolated in tests via BASE_DIR)
RULES_MD_PATH = Path(os.getenv("RULES_MD_PATH") or (BASE_DIR.parent / "RULES.md")).resolve()

# Local user-dropped sample Reels directory (gitignored; isolated in tests via SAMPLES_DIR or BACKEND_BASE_DIR)
SAMPLES_DIR = Path(os.getenv("SAMPLES_DIR") or (BASE_DIR.parent / "samples")).resolve()

SAMPLES_README_TEXT = """# Local Reels Training Samples (`samples/`, gitignored)

Drop your real Reels history here so the agent can analyze pacing, hooks, captions, loudness, and cuts locally with FFmpeg + Whisper (zero third-party uploads).

## Folder Layout
- `samples/exports/` — Final exported Reel `.mp4` files (ideally named with the IG post/media ID, shortcode, or clip ID, e.g. `17900123456.mp4` or `Cxyz123.mp4`).
- `samples/sources/` — Original unedited source videos / stream VODs matching those exports (helps train trim & hook selection).
- `samples/metadata/` — Optional `.json` or `.csv` manifests mapping exported filenames / `post_id` / `shortcode` to `caption`, `posted_at` (ISO timestamp), `source_video`, and metrics.

## Training Readiness Targets
- **20–30 Reels** with **48h+ post metrics** synced (views, reach, average watch time, shares, saves, likes, comments).
- **High & low performers** — include both your best-performing and underperforming Reels so comparisons are meaningful.
- **Final exports + original source videos** — lets the analyzer compare raw context vs final cut.
- **Captions & posting times used** — include exact captions/hashtags and posting timestamps in IG sync or `samples/metadata/`.
"""


def ensure_samples_dirs(samples_dir: Optional[Path] = None) -> Path:
    """Creates the gitignored samples/{exports,sources,metadata} layout and README.md if missing."""
    root = Path(samples_dir or SAMPLES_DIR).resolve()
    for sub in ("exports", "sources", "metadata"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(SAMPLES_README_TEXT, encoding="utf-8")
    return root


# Ensure all storage directories exist
for directory in (STORAGE_DIR, UPLOADS_DIR, OUTPUT_DIR, AUDIO_DIR, CLIPS_DIR):
    directory.mkdir(parents=True, exist_ok=True)
try:
    ensure_samples_dirs()
except OSError:
    pass

# Server Host & Port configuration
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", 8000))

# CORS Configuration
CORS_ORIGINS = ["*"]

# Whisper Transcription Configuration
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")
# Caption language (ProcessRequest.caption_language): "auto" = English, but Hindi / Hinglish speech
# is written as Hinglish in Latin letters ("Mujhe mountain area mein bhi jaana hai"), like Indian
# gaming reels; "english" = always English (Hindi speech gets translated); "hinglish" = always.
CAPTION_LANGUAGE = os.getenv("CAPTION_LANGUAGE", "auto")

# Browser Cookies configuration for yt-dlp (default "none" â€” Chrome 127+ DPAPI encryption breaks cookie extraction)
COOKIES_FROM_BROWSER = os.getenv("COOKIES_FROM_BROWSER", "none")

# Optional cookies.txt file path (Netscape format). Used before browser cookies if set.
COOKIES_FILE = os.getenv("COOKIES_FILE", "")

# Default Max Download Quality ("720p", "1080p", "Best")
MAX_DOWNLOAD_QUALITY = os.getenv("MAX_DOWNLOAD_QUALITY", "1080p")

# /api/download-url only: a currently-live URL is recorded for this many seconds.
LIVE_CAPTURE_SECONDS = int(os.getenv("LIVE_CAPTURE_SECONDS", 600))

# Live chat-spike clipping (/api/process with a currently-live URL). The whole stream is
# recorded until it ends or the user presses Stop. Each chat spike becomes a clip from
# LIVE_PRE_SPIKE_SEC before chat starts to surge until it calms down (pipeline/live_spike_detector.py),
# fitted to the job's clip-length setting (min / max).
# Chat-clipping practice: a moment = ~3x the stream's normal number of people chatting.
LIVE_SPIKE_RATE_MULTIPLIER = float(os.getenv("LIVE_SPIKE_RATE_MULTIPLIER", 3.0))
# Big chats: this many different people per second (and 2x normal) always counts as a spike.
LIVE_SPIKE_EXPLOSION_RATE = float(os.getenv("LIVE_SPIKE_EXPLOSION_RATE", 10))
# Clip window around a spike: from this long before chat starts to surge ...
LIVE_PRE_SPIKE_SEC = float(os.getenv("LIVE_PRE_SPIKE_SEC", 8))
# Each clip's kept edit source has this many extra seconds before and after the clip, so the
# trim handles (clip editor / Studio) can also make a clip LONGER, not only shorter.
EDIT_PAD_SEC = float(os.getenv("EDIT_PAD_SEC", 10))
# ... until chat calms down again plus this tail.
LIVE_POST_SPIKE_SEC = float(os.getenv("LIVE_POST_SPIKE_SEC", 2))
# Chat reacts AFTER the moment (viewers watch behind the stream, then type): measured 9-14 s on a
# past YouTube stream. pipeline/moment_finder looks back this far from the chat surge for the loud
# moment chat reacted to, and the clip starts LIVE_PRE_SPIKE_SEC before THAT moment.
MOMENT_LOOKBACK_LIVE_SEC = float(os.getenv("MOMENT_LOOKBACK_LIVE_SEC", 15))
# Streamer reactions (pipeline/reaction_detector.py): the streamer shouting / laughing / "OH MY
# GOD" / "is that Miami?!" at something new, even when chat doesn't explode. Checked every
# LIVE_REACTION_SCAN_SEC; each clip starts LIVE_PRE_SPIKE_SEC before the reaction and runs until
# it settles. LIVE_REACTIONS=0 turns them off (per job: ProcessRequest.live_reactions).
LIVE_REACTIONS = os.getenv("LIVE_REACTIONS", "1") == "1"
# Reel format (pipeline/reel_format.py): live clips start this long before the moment and end this
# long after the payoff (the user's spec: "start 1-2 seconds before the peak, end right after").
REEL_PRE_SEC = float(os.getenv("REEL_PRE_SEC", 1.5))
REEL_POST_SEC = float(os.getenv("REEL_POST_SEC", 0.5))

# Off by default (the user wants only the edited clip): a ready-to-post title, description,
# hashtags and thumbnail image per clip (pipeline/post_writer), and an automatic title box over
# the first seconds when no hook title is typed. Set to 1 to bring them back.
POST_ASSETS = os.getenv("POST_ASSETS", "0") == "1"
AUTO_HOOK_TITLE = os.getenv("AUTO_HOOK_TITLE", "0") == "1"
LIVE_REACTION_SCAN_SEC = float(os.getenv("LIVE_REACTION_SCAN_SEC", 15))
# Past streams: chat replay times are when messages were SENT, so the lag is larger.
MOMENT_LOOKBACK_VOD_SEC = float(os.getenv("MOMENT_LOOKBACK_VOD_SEC", 20))
LIVE_MAX_CLIPS = int(os.getenv("LIVE_MAX_CLIPS", 50))
# Keep the whole stream as full_recording.mp4 in the session's Clips folder after a live
# session (shown under Live Streams -> Completed sessions, deleted only by the user there).
# Set LIVE_KEEP_RECORDING=0 to delete it automatically once the clips are saved.
LIVE_KEEP_RECORDING = os.getenv("LIVE_KEEP_RECORDING", "1") == "1"
LIVE_MAX_HOURS = float(os.getenv("LIVE_MAX_HOURS", 12))

# Gemini Model configuration
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# Configurable Viral Hook & Payoff Keywords for local highlight detection
HOOK_PAYOFF_KEYWORDS = [
    "crazy", "secret", "never", "wait", "actually", "turns out",
    "here's why", "nobody", "insane", "unbelievable", "mind-blowing",
    "shocking", "stop doing", "biggest mistake", "watch this",
    "you won't believe", "the truth about"
]

# Instagram Graph API & Reels Publishing configuration
ALLOWED_IG_GRAPH_HOSTS = frozenset({"graph.instagram.com", "graph.facebook.com"})
IG_GRAPH_VERSION = (os.getenv("IG_GRAPH_VERSION", "v27.0") or "v27.0").strip()
IG_GRAPH_HOST = (os.getenv("IG_GRAPH_HOST", "graph.instagram.com") or "graph.instagram.com").strip()
IG_DAILY_POST_CAP = max(1, int(os.getenv("IG_DAILY_POST_CAP", "2") or "2"))
IG_DRAFT_MODE_DEFAULT = os.getenv("IG_DRAFT_MODE_DEFAULT", "1").strip() != "0"
IG_MIN_ELIGIBLE_REELS = max(1, int(os.getenv("IG_MIN_ELIGIBLE_REELS", "10") or "10"))
IG_MIN_REEL_AGE_HOURS = max(0.0, float(os.getenv("IG_MIN_REEL_AGE_HOURS", "48") or "48"))
IG_TOKEN_MAX_AGE_DAYS = 60
IG_TOKEN_WARN_DAYS = 14
IG_TOKEN_REFRESH_AFTER_DAYS = 20


def get_ig_graph_host(host: Optional[str] = None) -> str:
    """Validates and returns an official Instagram/Facebook Graph API host."""
    raw = host if host is not None else (os.getenv("IG_GRAPH_HOST") or IG_GRAPH_HOST or "graph.instagram.com")
    candidate = str(raw or "").strip().lower()
    if not candidate:
        candidate = "graph.instagram.com"
    if candidate not in ALLOWED_IG_GRAPH_HOSTS:
        raise ValueError(
            f"Invalid Instagram Graph host '{candidate}'. Allowed hosts: {sorted(ALLOWED_IG_GRAPH_HOSTS)}"
        )
    return candidate


def get_ig_graph_version() -> str:
    return (os.getenv("IG_GRAPH_VERSION") or IG_GRAPH_VERSION or "v27.0").strip()


def get_ig_daily_cap() -> int:
    try:
        return max(1, int(os.getenv("IG_DAILY_POST_CAP") or IG_DAILY_POST_CAP))
    except (TypeError, ValueError):
        return 2


def get_ig_draft_mode_default() -> bool:
    raw = os.getenv("IG_DRAFT_MODE_DEFAULT")
    if raw is None:
        return IG_DRAFT_MODE_DEFAULT
    return raw.strip() != "0"

