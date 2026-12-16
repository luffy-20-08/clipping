"""
Reel format (the user's clip spec for stream clips; ProcessRequest.reel_format):

- Layout: 50/50 split, facecam zoomed on the face on top, gameplay centre-cropped below, no blur.
- One hook caption in the middle between the halves for the whole clip, "Bro <what happens> 😭",
  white heavy font, thick black outline, max 2 lines, explaining the joke before the payoff.
- Word-by-word subtitles in the lower third (current word yellow), clear of the bottom 250 px.
- 110 % punch-in and a "boom" hit on the peak, audio evened out to -14 LUFS with the voice up front.
- Per clip: 3 alternative hooks, a YouTube title under 60 characters and 5 hashtags.

The hook text comes from Gemini / Ollama when the job has them (post_writer's AI settings),
otherwise from the offline writer below, which reads what kind of moment it is from the talk and
the chat reaction (death, crash, cops, glitch, NPC, fail, discovery, laugh, win).
"""

import hashlib
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

logger = logging.getLogger("autoshorts.reel_format")

HOOK_FONT_PX = 76
SUBTITLE_MARGIN_V = 300          # baseline 300 px above the bottom: clear of the 250 px button area
ZOOM = 1.10
ZOOM_SEC = 0.7

# moment kind -> words that give it away (talk, chat label, chat reason)
KINDS = {
    "death": ["wasted", "died", "dead", "dying", "killed", "kill me", "i'm dead", "rip", "mar gaya", "busted"],
    "crash": ["crash", "crashed", "car", "drive", "driving", "bike", "plane", "boat", "flipped", "hit", "road", "traffic"],
    "cops": ["cops", "cop", "police", "wanted", "stars", "arrest", "swat", "chase"],
    "glitch": ["glitch", "bug", "bugged", "broken", "stuck", "clipping", "physics", "flying", "launched", "how did"],
    "npc": ["npc", "guy", "lady", "dude", "man", "woman", "stranger", "bro what", "who is", "who's that"],
    "fail": ["fail", "missed", "oops", "why did", "what did i", "nooo", "no no", "my bad", "trolled", "l"],
    "discovery": ["look at", "is that", "realistic", "graphics", "detail", "water", "map", "huge", "beautiful",
                  "miami", "vice city", "how real", "insane", "never seen", "first time", "cinematic"],
    "laugh": ["haha", "lol", "lmao", "laugh", "kekw", "lul", "omegalul", "funny"],
    "win": ["w", "let's go", "lets go", "clutch", "gg", "ez", "insane", "goat", "clean"],
}

HOOKS = {
    "death": ["Bro died in the dumbest way possible", "Bro lasted 5 seconds in GTA 6", "Bro did not see that coming",
              "Bro's GTA 6 career ended instantly"],
    "crash": ["Bro forgot how to drive", "Bro can't drive to save his life", "Bro thought he was a stunt driver",
              "Bro's driving test is going great"],
    "cops": ["Bro picked a fight with the wrong cops", "Bro thought he could outrun the cops", "Bro made the cops' day",
             "Bro's first police chase went great"],
    "glitch": ["Bro found the weirdest glitch in GTA 6", "Bro broke GTA 6 physics", "GTA 6 physics broke bro",
               "Bro wasn't ready for this glitch"],
    "npc": ["Bro got humbled by an NPC", "This NPC did bro dirty", "Bro tried to talk to an NPC",
            "Bro met the realest NPC in GTA 6"],
    "fail": ["Bro forgot he's playing a game", "Bro had one job", "Bro's plan went perfectly wrong",
             "Bro instantly regretted this"],
    "discovery": ["Bro wasn't ready for how real GTA 6 looks", "Bro can't believe this is a video game",
                  "Bro just noticed this GTA 6 detail", "Bro got lost staring at Vice City"],
    "laugh": ["Bro couldn't stop laughing at this", "Bro lost it over this", "Bro's laugh is the best part",
              "Bro was not ready for this"],
    "win": ["Bro pulled off the cleanest move", "Bro really did that first try", "Bro is built different",
            "Chat couldn't believe bro did this"],
}
TITLES = {
    "death": "{who} died the dumbest way in {game}",
    "crash": "{who} can't drive in {game}",
    "cops": "{who} vs the cops in {game}",
    "glitch": "This {game} glitch broke {who}",
    "npc": "{who} got humbled by a {game} NPC",
    "fail": "{who} forgot he's playing {game}",
    "discovery": "{who} wasn't ready for {game}",
    "laugh": "{who} couldn't stop laughing in {game}",
    "win": "{who} did this first try in {game}",
}
TAGS = {"death": "#gta6funny", "crash": "#gta6fails", "cops": "#gta6cops", "glitch": "#gta6glitch",
        "npc": "#gta6funny", "fail": "#gta6fails", "discovery": "#gta6graphics", "laugh": "#gta6funny",
        "win": "#gta6clips"}


def creator_from_label(label: str) -> str:
    """'xQc (live) 2026-11-18 20 48' -> 'xQc'; '' for internal folder names."""
    label = (label or "").strip()
    if not label or label.lower().startswith(("earlier clips", "recovered", "full_recording")):
        return ""
    return re.split(r"\s\(live\)|\s\d{4}-\d{2}-\d{2}", label)[0].strip()


def classify(words: Sequence[Dict[str, Any]], hl: Dict[str, Any]) -> str:
    text = " " + " ".join(str(w.get("word", "")) for w in words).lower() + " "
    text = re.sub(r"[^\w' ]+", " ", text)
    chat = " " + " ".join(str(hl.get(k) or "") for k in ("chat_label", "chat_reason", "title")).lower() + " "
    chat = re.sub(r"[^\w' ]+", " ", chat)
    score = {}
    for kind, keys in KINDS.items():
        s = 0.0
        for k in keys:
            if len(k) <= 2:      # 'w', 'l', 'gg': only as a chat spam word
                s += 2.0 * (f" {k} " in chat)
            else:
                s += text.count(f" {k} ") + 2.0 * (f" {k} " in chat)
        score[kind] = s
    best = max(score, key=score.get)
    if score[best] <= 0:
        return "laugh" if hl.get("source") == "chat_reaction" else "fail"
    return best


def _game(words, hl, label) -> str:
    from pipeline.post_writer import _detect_game
    return _detect_game(str(hl.get("title") or ""), label, " ".join(str(w.get("word", "")) for w in words)) or ""


def _ai_hooks(job_id: str, transcript: str, kind: str, game: str, who: str) -> Optional[Dict[str, Any]]:
    """Gemini (job key) or Ollama; None when neither is there or the answer is unusable."""
    import httpx
    from core.config import GEMINI_MODEL
    from pipeline.post_writer import _job_ai, _ollama_up
    cfg = _job_ai.get(job_id) or {}
    if not (cfg.get("provider") == "gemini" and cfg.get("key")) and not _ollama_up():
        return None
    prompt = (
        "You write hook captions for vertical gaming stream clips (Reels / Shorts).\n"
        f"Game: {game or 'unknown'}. Streamer: {who or 'unknown'}. Likely moment type: {kind}.\n"
        f'What the streamer says in the clip: "{transcript[:1200]}"\n\n'
        "Write captions in this exact style: \"Bro <did something funny/awkward> 😭\" (example: \"Bro forgot he's "
        "playing a game 😭\"). Each must explain the joke BEFORE the payoff happens, max 40 characters before the "
        "emoji, no spoilers of story missions, no lies about what happens.\n"
        "Return ONLY JSON: {\"hooks\": [4 captions], \"title\": \"YouTube title under 60 characters\", "
        "\"tags\": [2 hashtags specific to this moment, with #]}"
    )
    try:
        if cfg.get("provider") == "gemini" and cfg.get("key"):
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                           headers={"x-goog-api-key": cfg["key"], "Content-Type": "application/json"},
                           json={"contents": [{"parts": [{"text": prompt}]}],
                                 "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}},
                           timeout=30)
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        else:
            tags = httpx.get("http://localhost:11434/api/tags", timeout=2).json().get("models", [])
            model = next((m["name"] for m in tags if "llama" in m["name"] or "mistral" in m["name"]), tags[0]["name"])
            r = httpx.post("http://localhost:11434/api/generate",
                           json={"model": model, "prompt": prompt, "format": "json", "stream": False}, timeout=60)
            r.raise_for_status()
            text = r.json().get("response", "")
        data = json.loads(text)
        hooks = [_bro(h) for h in data.get("hooks") or [] if isinstance(h, str) and h.strip()]
        hooks = [h for h in hooks if len(h) <= 48][:4]
        if len(hooks) < 4:
            return None
        title = str(data.get("title") or "")[:59]
        tags = [t if str(t).startswith("#") else f"#{t}" for t in (data.get("tags") or [])][:2]
        return {"hooks": hooks, "title": title, "tags": tags}
    except Exception as e:
        logger.info(f"AI hook writer unavailable ({type(e).__name__}); using the offline writer")
        return None


def _bro(text: str) -> str:
    """Normalises a hook to the 'Bro ... 😭' shape."""
    t = re.sub(r"\s+", " ", str(text)).strip().strip('"').replace("😭", "").strip()
    if not t.lower().startswith(("bro", "this", "chat", "gta")):
        t = "Bro " + t[0].lower() + t[1:]
    return f"{t} 😭"


def write_post(job_id: str, words: Sequence[Dict[str, Any]], hl: Dict[str, Any], label: str) -> Dict[str, Any]:
    """{hook, alt_hooks[3], title, hashtags[5], moment} for one clip."""
    kind = classify(words, hl)
    game = _game(words, hl, label)
    who = creator_from_label(label)
    transcript = " ".join(str(w.get("word", "")) for w in words)
    ai = _ai_hooks(job_id, transcript, kind, game, who) if transcript.strip() else None
    if ai:
        hooks, title, specific, writer = ai["hooks"], ai["title"], ai["tags"], "ai"
    else:
        options = list(HOOKS[kind])
        if game and game != "GTA":
            options = [o.replace("GTA 6", game) for o in options]
        # a stable but varied first choice per clip
        seed = int(hashlib.md5((transcript + str(hl.get("title"))).encode()).hexdigest()[:6], 16)
        k = seed % len(options)
        hooks = [_bro(o) for o in options[k:] + options[:k]]
        name = who or "Bro"
        title = TITLES[kind].format(who=name, game="GTA 6" if (game in ("", "GTA")) else game)
        title = (title + " 😭")[:59] if len(title) <= 56 else title[:59]
        specific, writer = [], "offline"
    is_gta = game in ("", "GTA")
    base = ["#gta6", "#gta6gameplay", "#gaming"] if is_gta else [f"#{re.sub(r'[^a-z0-9]', '', game.lower())}", "#gameplay", "#gaming"]
    extra = [t for t in specific if t.lower() not in base]
    if len(extra) < 2:
        cand = [TAGS[kind] if is_gta else f"#{re.sub(r'[^a-z0-9]', '', game.lower())}clips"]
        if who:
            cand.append("#" + re.sub(r"[^A-Za-z0-9_]", "", who).lower())
        cand.append("#gtavi" if is_gta else "#funnymoments")
        for c in cand:
            if len(extra) < 2 and c not in extra and c not in base and len(c) > 1:
                extra.append(c)
    return {"hook": hooks[0], "alt_hooks": hooks[1:4], "title": title, "hashtags": base + extra[:2],
            "moment": kind, "writer": writer}


# ------------------------------------------------------------------------------------------------
# Hook caption image (white heavy font, thick black outline, colour emoji), max 2 lines
# ------------------------------------------------------------------------------------------------
def _font(paths: List[str], size: int):
    from PIL import ImageFont
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _is_emoji(ch: str) -> bool:
    return ord(ch) >= 0x2190 and not ch.isalnum()


def hook_png(text: str, out_png: Path, width: int = 1080, size: int = HOOK_FONT_PX) -> Path:
    """Renders the hook caption as a transparent PNG, centred, wrapped to at most 2 lines."""
    from PIL import Image, ImageDraw
    from pipeline.fonts import APP_FONTS_DIR
    windir = Path("C:/Windows/Fonts")
    text_font = _font([str(windir / "impact.ttf"), str(APP_FONTS_DIR / "Montserrat-900.ttf"), "arialbd.ttf"], size)
    emoji_font = _font([str(windir / "seguiemj.ttf")], size)
    stroke = max(5, size // 11)
    max_w = width - 2 * 70
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    def run_width(s: str) -> float:
        w = 0.0
        for ch in s:
            f = emoji_font if _is_emoji(ch) else text_font
            w += probe.textlength(ch, font=f) if _is_emoji(ch) else 0
        plain = "".join(ch for ch in s if not _is_emoji(ch))
        return w + probe.textlength(plain, font=text_font) + 2 * stroke

    words = text.split()
    lines: List[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if cur and run_width(trial) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    lines.append(cur)
    if len(lines) >= 2:   # two balanced lines (not one word left alone), shrinking the font if needed
        mid = min(range(1, len(words)),
                  key=lambda i: max(run_width(" ".join(words[:i])), run_width(" ".join(words[i:]))))
        lines = [" ".join(words[:mid]), " ".join(words[mid:])]
        while size > 52 and max(run_width(l) for l in lines) > max_w:
            size -= 4
            text_font = _font([str(windir / "impact.ttf"), str(APP_FONTS_DIR / "Montserrat-900.ttf")], size)
            emoji_font = _font([str(windir / "seguiemj.ttf")], size)
            stroke = max(5, size // 11)
    line_h = int(size * 1.18)
    img = Image.new("RGBA", (width, line_h * len(lines) + 2 * stroke + 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        x = (width - run_width(line)) / 2 + stroke
        y = stroke + i * line_h
        # text and emoji runs, left to right
        run = ""
        for ch in line + "\0":
            if ch == "\0" or _is_emoji(ch):
                if run:
                    d.text((x, y), run, font=text_font, fill="white", stroke_width=stroke, stroke_fill="black")
                    x += d.textlength(run, font=text_font)
                    run = ""
                if ch != "\0":
                    try:
                        d.text((x, y + size * 0.06), ch, font=emoji_font, embedded_color=True)
                    except Exception:
                        d.text((x, y), ch, font=emoji_font, fill="white")
                    x += d.textlength(ch, font=emoji_font)
            else:
                run += ch
    bbox = img.getbbox()
    if bbox:
        img = img.crop((0, max(0, bbox[1] - 4), width, min(img.height, bbox[3] + 4)))
    img.save(out_png)
    return out_png


# ------------------------------------------------------------------------------------------------
# The payoff "boom" (a deep, distorted hit in the spirit of the meme sound; synthesized, not a copy).
# A file in storage/assets/sfx/boom/ is used instead when the user adds one.
# ------------------------------------------------------------------------------------------------
def boom_path() -> Path:
    from core.config import STORAGE_DIR
    user = STORAGE_DIR / "assets" / "sfx" / "boom"
    if user.is_dir():
        files = sorted(p for p in user.iterdir() if p.suffix.lower() in (".wav", ".mp3", ".ogg", ".m4a", ".flac"))
        if files:
            return files[0]
    out = STORAGE_DIR / "assets" / "library" / "reel_boom.wav"
    if out.exists():
        return out
    import wave
    sr = 48000
    t = np.arange(int(1.4 * sr)) / sr
    f = 42 + 70 * np.exp(-t * 9)                       # pitch drops into the sub
    ph = 2 * np.pi * np.cumsum(f) / sr
    body = np.sin(ph) + 0.35 * np.sin(2 * ph) + 0.15 * np.sin(3 * ph)
    env = np.minimum(1, t / 0.004) * np.exp(-t * 2.6)
    click = np.random.default_rng(7).standard_normal(len(t)) * np.exp(-t * 180) * 0.4
    x = np.tanh((body * env + click) * 2.4)
    tail = np.convolve(x, np.exp(-np.arange(int(0.25 * sr)) / (0.06 * sr)) * 0.002, mode="full")[: len(x)]
    x = x + tail
    x = x / (np.abs(x).max() + 1e-9) * 0.95
    pcm = (x * 32767).astype(np.int16)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return out


# ------------------------------------------------------------------------------------------------
# Finishing pass
# ------------------------------------------------------------------------------------------------
def finish(clip: Path, hook: Optional[Path], peak: Optional[float]) -> bool:
    """
    One FFmpeg pass over the rendered clip: hook caption in the middle for the whole clip, a 110 %
    punch-in and a boom on the peak, voice-forward compression and -14 LUFS loudness, 30 fps.
    """
    from pipeline.video_processor import get_best_video_encoder
    inputs = ["-i", str(clip)]
    graph = []
    v = "[0:v]"
    if peak is not None:
        a, b = max(0.0, peak - 0.05), peak + ZOOM_SEC
        ramp = 0.12
        z = (f"if(between(in/30\\,{a:.3f}\\,{b:.3f})\\,"
             f"1+{ZOOM - 1:.3f}*min(1\\,(in/30-{a:.3f})/{ramp})\\,1)")
        graph.append(f"{v}fps=30,zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1080x1920:fps=30[z]")
        v = "[z]"
    else:
        graph.append(f"{v}fps=30[z]")
        v = "[z]"
    if hook is not None and hook.exists():
        inputs += ["-loop", "1", "-i", str(hook)]
        graph.append(f"{v}[1:v]overlay=x=(W-w)/2:y=960-h/2:shortest=1:format=auto[vh]")
        v = "[vh]"
    aud = "[0:a]"
    if peak is not None:
        idx = len([x for x in inputs if x == "-i"])
        inputs += ["-i", str(boom_path())]
        ms = int(peak * 1000)
        graph.append(f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={ms}|{ms},volume=0.8[boom]")
        graph.append(f"{aud}aformat=sample_rates=48000:channel_layouts=stereo[main];"
                     f"[main][boom]amix=inputs=2:duration=first:normalize=0[mix]")
        aud = "[mix]"
    graph.append(f"{aud}highpass=f=70,equalizer=f=2800:t=q:w=1.2:g=2.5,"
                 "acompressor=threshold=-20dB:ratio=3:attack=8:release=150:makeup=2,"
                 "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    tmp = clip.with_name(clip.stem + "_reel.mp4")
    codec, enc = get_best_video_encoder()

    def run(vargs: List[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph),
                               "-map", v, "-map", "[aout]", *vargs, "-r", "30", "-pix_fmt", "yuv420p",
                               "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(tmp)],
                              capture_output=True, text=True, timeout=900)

    hi = ["-c:v", codec, "-preset", "p6", "-rc", "vbr", "-cq", "17", "-b:v", "14M", "-maxrate", "20M",
          "-bufsize", "40M"] if "nvenc" in codec else ["-c:v", "libx264", "-preset", "medium", "-crf", "17"]
    res = run(hi)
    if res.returncode != 0 and "nvenc" in codec:
        res = run(["-c:v", "libx264", "-preset", "medium", "-crf", "17"])
    if res.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 50_000:
        logger.warning(f"Reel finishing pass failed for {clip.name}: {res.stderr.strip()[-300:]}")
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(clip)
    _hit_loudness(clip)
    return True


def _hit_loudness(clip: Path, target: float = -14.0) -> None:
    """One-pass loudnorm lands 1-2 LU low on short clips: measure, then fix the gain (video copied)."""
    res = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(clip), "-vn", "-af",
                          f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=300)
    m = re.search(r'"input_i"\s*:\s*"(-?[\d.]+)"', res.stderr)
    if not m:
        return
    gain = target - float(m.group(1))
    if abs(gain) < 0.5:
        return
    tmp = clip.with_name(clip.stem + "_lufs.mp4")
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-c:v", "copy",
                          "-af", f"volume={gain:.2f}dB,alimiter=limit=0.79:level=0", "-c:a", "aac", "-b:a", "256k",
                          "-movflags", "+faststart", str(tmp)], capture_output=True, text=True, timeout=300)
    if res.returncode == 0 and tmp.exists() and tmp.stat().st_size > 50_000:
        tmp.replace(clip)
        logger.info(f"{clip.name}: loudness {float(m.group(1)):.1f} -> {target:.0f} LUFS")
    else:
        tmp.unlink(missing_ok=True)
