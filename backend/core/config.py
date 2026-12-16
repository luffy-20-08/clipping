from pathlib import Path
import os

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

# Ensure all storage directories exist
for directory in (STORAGE_DIR, UPLOADS_DIR, OUTPUT_DIR, AUDIO_DIR, CLIPS_DIR):
    directory.mkdir(parents=True, exist_ok=True)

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

