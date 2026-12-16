"""
Ready-to-post title, description, hashtags and a click-worthy thumbnail for every clip.

create_post_assets() runs right after a clip is saved to the Clips library:

  title / description / hashtags / thumbnail_text
      - Gemini (if the job set an API key) or a local Ollama model write them from the clip's
        transcript, source title and why it was clipped (chat spike, hype moment);
      - otherwise (default, fully offline) a local writer builds a suspense hook from the clip's
        most "hooky" line (hype words, questions, exclamations), the game detected from the
        source title, and the chat reaction if any.
  thumbnail (1080x1920 JPG next to the clip)
      - picks the most exciting sharp frame: candidate moments at loud audio peaks and across the
        clip, scored by sharpness, a visible face and brightness;
      - punches up the colour, adds a vignette and 2-4 huge words with a thick black outline.

Everything is written into the clip's .json sidecar, so it shows in My Clips and survives restarts.
"""

import hashlib
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger("autoshorts.post_writer")

_job_ai: Dict[str, Dict[str, Optional[str]]] = {}  # job_id -> {"provider", "key"}; never written to disk

GAMES = {
    "gta": "GTA", "grand theft auto": "GTA", "los santos": "GTA", "vinewood": "GTA", "minecraft": "Minecraft", "valorant": "Valorant",
    "fortnite": "Fortnite", "warzone": "Warzone", "dmz": "DMZ", "call of duty": "COD", "cod": "COD",
    "delta force": "Delta Force", "bgmi": "BGMI", "pubg": "PUBG", "free fire": "Free Fire",
    "apex": "Apex Legends", "cs2": "CS2", "counter-strike": "CS2", "roblox": "Roblox", "fifa": "EA FC",
    "ea fc": "EA FC", "rocket league": "Rocket League", "league of legends": "LoL", "elden ring": "Elden Ring",
    "rust": "Rust", "tarkov": "Tarkov", "overwatch": "Overwatch", "rainbow six": "R6", "lethal company": "Lethal Company",
}
STOP = set("the a an and or but so to of in on at for from with is are was were be been it its this that i you he she we they "
           "me my your his her our their just like really very not no yes oh uh um ah okay ok yeah well gonna wanna got get "
           "do does did have has had what when where who why how there here then than".split())
PUNCHY = ["NO WAY", "WAIT FOR IT", "WAIT WHAT?!", "UNBELIEVABLE", "THIS IS INSANE", "WATCH THIS", "BIG MISTAKE"]
# Folder/job names that mean nothing to viewers (never shown as "From: ...")
INTERNAL_LABEL = re.compile(r"^(full_recording|live_capture|recovered|earlier clips)|[0-9a-f]{8}", re.I)
FILLER = set("actually alright right okay honestly literally basically seriously probably maybe gonna wanna kinda sorta something anything everything nothing someone everyone anyone thing things going doing being getting saying thinking know think mean want need look looks see said says tell come came make made take took give gave much many more most some any every always never ever still even also too again back down over into onto about after before because while though through hundred percent thousand first second last thought thank thanks please sorry yeah yep nope guys guy people stuff time times today tonight lets let's".split())


def set_job_ai(job_id: str, provider: Optional[str], api_key: Optional[str]) -> None:
    if provider:
        _job_ai[job_id] = {"provider": provider.lower().strip(), "key": api_key}


# ------------------------------------------------------------------------------------------------
# Text
# ------------------------------------------------------------------------------------------------
def _sentences(words: Sequence[Dict[str, Any]]) -> List[str]:
    out, cur = [], []
    for w in words:
        t = str(w.get("word", "")).strip()
        if not t:
            continue
        cur.append(t)
        if t.endswith((".", "!", "?")) or len(cur) >= 14:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def _hook_score(s: str) -> float:
    from pipeline.live_spike_detector import hype_score
    words = s.split()
    score = sum(hype_score(w) for w in words)
    score += 1.5 * s.count("?") + 1.0 * s.count("!")
    score += 0.8 * bool(re.search(r"\d", s))
    score += 0.6 * sum(1 for w in words if w.isupper() and len(w) > 2)
    n = len(words)
    score -= 0.3 * max(0, n - 10) + 2.0 * (n < 4)
    # A clip often starts mid-sentence: a line starting lowercase is the tail of a sentence
    # ("intended at all.") and makes a confusing hook.
    if words and words[0][:1].islower():
        score -= 4.0
    return score


def _detect_game(*texts: str) -> Optional[str]:
    low = " ".join(t or "" for t in texts).lower()
    for key in sorted(GAMES, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(key)}(?![a-z])", low):
            return GAMES[key]
    return None


def _keywords(text: str, n: int = 2) -> List[str]:
    """Hashtag-worthy words: names (capitalised mid-sentence, e.g. 'Vinewood', 'MMI') or content
    words said at least twice. Filler like 'actually' / 'hundred' is skipped."""
    counts: Dict[str, float] = {}
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", text)
    for i, w in enumerate(tokens):
        lw = w.lower()
        if lw in STOP or lw in FILLER:
            continue
        proper = w[0].isupper() and i > 0 and not w.isupper() or (w.isupper() and 3 <= len(w) <= 5)
        counts[lw] = counts.get(lw, 0) + (1.5 if proper else 1.0)
    good = [(w, c) for w, c in counts.items() if c >= 1.5]
    return [w for w, _ in sorted(good, key=lambda kv: (-kv[1], kv[0]))[:n]]


def _clean_quote(s: str, max_words: int = 8) -> str:
    words = s.strip().strip("\"'").split()
    q = " ".join(words[:max_words]).rstrip(",;:-")
    return q + ("..." if len(words) > max_words and not q.endswith(("...", "?", "!")) else "")


def local_post(words: Sequence[Dict[str, Any]], hl: Dict[str, Any], source_label: str, censor: bool = False) -> Dict[str, Any]:
    """Offline title/description/hashtags/thumbnail text with suspense hooks."""
    from pipeline.live_spike_detector import HYPE_WORDS
    from pipeline.profanity import is_profane, mask

    sents = _sentences(words)
    if censor:
        sents = [" ".join(mask(w) if is_profane(w) else w for w in s.split()) for s in sents]
    full = " ".join(sents)
    short = [x for x in sents if 3 <= len(x.split()) <= 10]
    best = max(short or sents, key=_hook_score) if sents else ""
    quote = _clean_quote(best, max_words=10) if best else ""
    game = _detect_game(source_label, full)
    chat = hl.get("source") == "chat_reaction"
    chat_label = str(hl.get("chat_label") or "").strip()
    seed = int(hashlib.md5((quote + source_label + str(hl.get("title"))).encode()).hexdigest(), 16)
    in_game = f" in {game}" if game else ""

    hype_tokens = [w.strip(".,!?").upper() for w in full.split() if w.lower().strip(".,!?") in HYPE_WORDS
                   and len(w.strip(".,!?")) > 2 and not is_profane(w)]
    if chat:
        patterns = [
            "Chat went CRAZY after this 😂",
            f"Chat could NOT believe this{in_game} 💀",
            "The moment chat lost it 🤯",
        ]
    elif quote:
        patterns = [
            f"\"{quote}\" 😳",
            f"Bro really said \"{quote}\" 💀",
            f"Nobody expected this{in_game}... 😳",
            f"Wait for it... 😳 \"{quote}\"",
            f"This went wrong so fast{in_game} 💀",
        ]
    else:
        patterns = [f"Nobody expected this{in_game}... 😳", f"Wait for the end{in_game} 💀", "Watch till the end 👀"]
    title = patterns[seed % len(patterns)]
    if len(title) > 70:
        title = f"Nobody expected this{in_game}... 😳"

    if chat and chat_label and chat_label.lower() not in ("chat hype",):
        thumb = f"{chat_label.upper()}?!" if len(chat_label) <= 10 else "CHAT LOST IT"
    elif hype_tokens:
        thumb = f"{hype_tokens[0]}!" if len(hype_tokens[0]) >= 4 else PUNCHY[seed % len(PUNCHY)]
    elif "?" in best:
        thumb = "WAIT WHAT?!"
    else:
        thumb = PUNCHY[seed % len(PUNCHY)]

    tags = ["shorts"]
    if game:
        tags += [re.sub(r"[^a-z0-9]", "", game.lower()), "gaming"]
    tags += [k for k in _keywords(full, 3) if k not in tags]
    tags += ["viral", "fyp", "clips"]
    if chat:
        tags.append("livestream")
    hashtags = [f"#{t}" for t in dict.fromkeys(tags)][:10]

    teaser = f"\"{quote}\" 👀" if quote else "You won't believe how this ends 👀"
    lines = [teaser, "Watch till the end… you won't see it coming." + (" Chat went wild 🔥" if chat else "")]
    if source_label and not INTERNAL_LABEL.search(source_label):
        lines.append(f"🎥 From: {source_label}")
    lines.append("👍 Like & follow for more clips!")
    description = "\n".join(lines) + "\n\n" + " ".join(hashtags)
    return {"title": title, "description": description, "hashtags": hashtags, "thumbnail_text": thumb, "writer": "local"}


def _llm_post(job_id: str, transcript: str, hl: Dict[str, Any], source_label: str) -> Optional[Dict[str, Any]]:
    """Gemini (with the job's API key) or a local Ollama model; None on any failure."""
    import httpx
    from core.config import GEMINI_MODEL
    cfg = _job_ai.get(job_id) or {}
    prompt = (
        "You write viral YouTube Shorts / TikTok / Reels posts for a gaming/stream clip.\n"
        f"Source video/stream: {source_label or 'unknown'}\n"
        f"Why it was clipped: {hl.get('source', 'highlight')} {hl.get('chat_reason', '')}\n"
        f"Transcript of the clip: \"{transcript[:1500]}\"\n\n"
        "Return ONLY JSON with keys: title (max 70 chars, creates suspense/curiosity, 1 emoji, no clickbait lies), "
        "description (2-3 short lines teasing the payoff + a call to action, then 6-10 hashtags incl. #shorts), "
        "hashtags (array of strings with #), thumbnail_text (2-4 ALL CAPS words, punchy, no emoji)."
    )
    try:
        if cfg.get("provider") == "gemini" and cfg.get("key"):
            r = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                headers={"x-goog-api-key": cfg["key"], "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"}},
                timeout=30)
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            writer = f"gemini:{GEMINI_MODEL}"
        else:
            tags = httpx.get("http://localhost:11434/api/tags", timeout=2).json().get("models", [])
            if not tags:
                return None
            model = next((m["name"] for m in tags if "llama" in m["name"] or "mistral" in m["name"]), tags[0]["name"])
            r = httpx.post("http://localhost:11434/api/generate",
                           json={"model": model, "prompt": prompt, "format": "json", "stream": False}, timeout=60)
            r.raise_for_status()
            text = r.json().get("response", "")
            writer = f"ollama:{model}"
        data = json.loads(text)
        if not data.get("title") or not data.get("description"):
            return None
        tags = data.get("hashtags") or re.findall(r"#\w+", data["description"])
        return {"title": str(data["title"])[:90], "description": str(data["description"]),
                "hashtags": [t if t.startswith("#") else f"#{t}" for t in tags][:12],
                "thumbnail_text": str(data.get("thumbnail_text") or "WAIT FOR IT")[:28].upper(), "writer": writer}
    except Exception as e:
        logger.info(f"AI post writer unavailable ({type(e).__name__}); using the local writer.")
        return None


# ------------------------------------------------------------------------------------------------
# Thumbnail
# ------------------------------------------------------------------------------------------------
def _best_frame_time(video: Path, duration: float) -> float:
    import cv2
    import numpy as np
    from pipeline.face_tracker import face_tracker
    from pipeline.template_registry import audio_peaks

    # Skip the hook title (first 3.5 s) and CTA banner (last 4 s) so they are not baked into the thumbnail.
    lo = min(3.7, duration * 0.3)
    hi = max(duration - 4.3, duration * 0.7)
    cands = [p for p in audio_peaks(str(video), 0.0, duration, max_peaks=4) if lo <= p <= hi]
    n_peaks = len(cands)
    cands += [lo + (hi - lo) * f for f in (0.1, 0.3, 0.5, 0.7, 0.9)]
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    best_t, best_s = duration * 0.5, -1.0
    for i, t in enumerate(cands):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, fr = cap.read()
        if not ok:
            continue
        gray = cv2.cvtColor(cv2.resize(fr, (270, 480)), cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
        bright = gray.mean()
        s = min(sharp, 800) / 800 + (0.6 if face_tracker.detect_face_in_frame(fr) else 0) \
            + (0.3 if i < n_peaks else 0) - abs(bright - 120) / 400
        if s > best_s:
            best_t, best_s = t, s
    cap.release()
    return best_t


def make_thumbnail(video: Path, out_jpg: Path, text: str, duration: float, font_spec: Optional[str] = None) -> Path:
    from pipeline.template_registry import drawtext_text, get_system_fontfile
    t = _best_frame_time(video, duration)
    font = get_system_fontfile(font_spec or "Impact")
    fp = f"fontfile='{font}':" if font else ""
    words = text.upper().split()
    lines = [" ".join(words)] if len(" ".join(words)) <= 12 else [" ".join(words[: (len(words) + 1) // 2]), " ".join(words[(len(words) + 1) // 2:])]
    size = 170 if max(len(l) for l in lines) <= 8 else 140 if max(len(l) for l in lines) <= 12 else 110
    # The words sit on a dark band over the caption line (~y 1344): it hides the burned-in
    # captions of that frame and keeps the face (top half in facecam layouts) clear.
    n = len(lines[:2])
    block = n * size + (n - 1) * 30
    top = 1330 - block // 2
    draws = [f"drawbox=x=0:y={top - 70}:w=iw:h={block + 140}:color=black@0.85:t=fill"]
    for i, line in enumerate(lines[:2]):
        color = "0xFFE600" if i == 0 else "white"
        y = top + i * (size + 30)
        draws.append(
            f"drawtext={fp}expansion=none:{drawtext_text(line)}:fontsize={size}:fontcolor={color}:"
            f"borderw=14:bordercolor=black:shadowx=8:shadowy=8:shadowcolor=black@0.6:x=(w-text_w)/2:y={y}"
        )
    vf = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
          "eq=saturation=1.45:contrast=1.15:brightness=0.03,unsharp=5:5:0.8,vignette=PI/5,"
          + ",".join(draws))
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                          "-vf", vf, "-q:v", "2", str(out_jpg)], capture_output=True, text=True, timeout=60)
    if res.returncode != 0 or not out_jpg.exists():
        raise RuntimeError(f"thumbnail failed: {res.stderr[-300:]}")
    return out_jpg


# ------------------------------------------------------------------------------------------------
def create_post_assets(job_id: str, clip_path: Path, words: Sequence[Dict[str, Any]], hl: Dict[str, Any],
                       source_label: str = "", censor: bool = False, font_spec: Optional[str] = None) -> Dict[str, Any]:
    """Writes title/description/hashtags + thumbnail for a saved library clip and updates its sidecar."""
    clip_path = Path(clip_path)
    sidecar = clip_path.with_suffix(".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    transcript = " ".join(str(w.get("word", "")) for w in words)
    use_ai = bool(transcript.strip()) and (bool(_job_ai.get(job_id)) or _ollama_up())
    post = _llm_post(job_id, transcript, hl, source_label) if use_ai else None
    post = post or local_post(words, hl, source_label, censor=censor)
    duration = float(meta.get("duration") or 30.0)
    thumb = clip_path.with_name(clip_path.stem + " - thumbnail.jpg")
    try:
        make_thumbnail(clip_path, thumb, post["thumbnail_text"], duration, font_spec)
    except Exception as e:
        logger.warning(f"Thumbnail for {clip_path.name} failed: {e}")
        thumb = None
    out = {
        "post_title": post["title"], "post_description": post["description"], "hashtags": post["hashtags"],
        "thumbnail_text": post["thumbnail_text"], "post_writer": post["writer"],
        "thumbnail_path": str(thumb) if thumb else None,
        "thumbnail_url": f"/api/library/{meta.get('id')}/thumbnail" if thumb and meta.get("id") else None,
    }
    if sidecar.exists():
        meta.update(out)
        tmp = sidecar.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(sidecar)
    logger.info(f"Post for {clip_path.name}: \"{post['title']}\" (thumbnail: {post['thumbnail_text']}, by {post['writer']})")
    return out


_ollama_state: Dict[str, Any] = {}


def _ollama_up() -> bool:
    """Cached check whether a local Ollama server answers (re-checked every 5 minutes)."""
    import time
    import httpx
    now = time.time()
    if now - _ollama_state.get("t", 0) > 300:
        try:
            _ollama_state["up"] = bool(httpx.get("http://localhost:11434/api/tags", timeout=1.5).json().get("models"))
        except Exception:
            _ollama_state["up"] = False
        _ollama_state["t"] = now
    return _ollama_state["up"]
