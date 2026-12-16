# AutoShorts AI

AutoShorts AI converts full-length 16:9 livestreams and long-form videos into vertical 9:16 shorts (YouTube Shorts, Instagram Reels, TikTok) with word-level animated subtitles, visual templates, highlight detection, and optional social posting.

> **Note:** Model weights (e.g. `faster-whisper`, face/VAD models) and sample video outputs are **not** included in this repository. Models are downloaded automatically on first run, and outputs are generated locally.

---

## Features

- **Local Transcription & Rendering**: Uses `faster-whisper` for word-level timestamps and FFmpeg + `.ass` subtitles for rendering.
- **Highlight & Moment Detection**: Combines audio energy peaks, hook heuristics, chat reaction spikes, and optional AI ranking (local Ollama or Gemini).
- **9:16 Visual Templates**: Full-screen auto-crop, blurred background, and split-screen layouts.
- **Animated Subtitles**: Multiple subtitle styles with word-level highlighting.
- **Live Stream Capture & Queue**: Monitor live streams, cut highlights, edit clips, and schedule posts.
- **Local OAuth & Account Storage**: Social posting credentials (YouTube / Instagram) are entered through the UI and stored locally in `backend/storage/` (gitignored, never committed).

---

## Prerequisites

- **Python 3.10+** (tested with 3.12)
- **Node.js 18+**
- **FFmpeg** installed and available on `PATH` (or configured via `FFMPEG_PATH`)
- *(Optional)* **NVIDIA GPU + CUDA** for accelerated Whisper and NVENC encoding
- *(Optional)* **Ollama** running locally for offline LLM highlight ranking

---

## Setup

### 1. Environment Variables

Copy `.env.example` to `.env` and fill in only the values you need:

- `GEMINI_API_KEY` *(optional)* — Gemini API key if using Gemini for highlight ranking / copywriting
- `GEMINI_MODEL` — Gemini model name
- `FFMPEG_PATH` — Path to `ffmpeg` executable if not on `PATH`
- `BACKEND_BASE_DIR` — Override backend base directory
- `CLIPS_DIR` — Override output clips directory
- `HOST` / `PORT` — Backend listen address and port
- `WHISPER_LANGUAGE` / `CAPTION_LANGUAGE` — Transcription and caption language settings
- `MAX_DOWNLOAD_QUALITY` — Maximum download resolution
- `COOKIES_FROM_BROWSER` / `COOKIES_FILE` — Browser or file cookies for `yt-dlp`
- `KICK_PUSHER_KEY` — Optional Kick live chat Pusher key
- `NEXT_PUBLIC_API_URL` — Backend URL used by the Next.js frontend

> **OAuth Credentials:** YouTube and Instagram OAuth tokens/secrets are configured directly in the app's **Posting** UI and saved locally in `backend/storage/social_accounts.json`, which is excluded from version control.

### 2. Backend (FastAPI)

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

The backend runs at `http://localhost:8000` (API docs at `http://localhost:8000/docs`).

### 3. Frontend (Next.js)

```powershell
cd frontend
npm install
npm run dev
```

The frontend runs at `http://localhost:3000`.

---

## Tests

```powershell
# Pipeline tests
.\backend\venv\Scripts\python.exe backend\pipeline\test_pipeline.py

# Backend endpoint tests
.\backend\venv\Scripts\python.exe backend\tests\test_endpoints.py

# SSE streaming tests
.\backend\venv\Scripts\python.exe backend\tests\test_sse.py
```

---

## License

MIT License
