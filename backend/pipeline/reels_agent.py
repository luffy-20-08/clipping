"""
Reels Editing Agent for Hookline.

Provides two workflows using the same multi-provider AI router (Gemini, OpenAI,
Anthropic, Groq, local Ollama) with a deterministic offline heuristic fallback:

1. Automatic polish (`plan_auto_reel_edit`):
   Runs when clips are generated to refine hook text overlays, peak-synced sound
   effects, pacing cues, and audio mood — while keeping every layer editable in Studio.

2. Interactive Studio Agent (`run_studio_agent`):
   Accepts natural-language editing instructions (or a 1-click "Auto-Edit Reel"
   request) for a saved clip in Studio, analyzes its transcript timings, pauses,
   and audio energy peaks, and returns a validated Studio patch (trim, layout,
   captions, text layers, sound effects, music, hook caption, and optional render).
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from core.config import GEMINI_MODEL

logger = logging.getLogger("autoshorts.reels_agent")

PROVIDERS = ("gemini", "openai", "anthropic", "groq", "ollama", "offline")

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
_TIMECODE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)\b", re.I)


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _safe_color(val: Any, default: str) -> str:
    s = str(val or "").strip()
    return s if _HEX_COLOR_RE.fullmatch(s) else default


def _ollama_model() -> Optional[str]:
    try:
        r = httpx.get("http://localhost:11434/api/tags", timeout=1.5)
        if r.status_code != 200:
            return None
        models = r.json().get("models") or []
        if not models:
            return None
        for m in models:
            name = str(m.get("name") or "")
            if any(k in name.lower() for k in ("llama", "qwen", "mistral", "gemma")):
                return name
        return str(models[0].get("name") or "")
    except Exception:
        return None


def _resolve_provider(ai_provider: Optional[str], api_key: Optional[str]) -> Tuple[str, str]:
    """Resolves (provider_name, key_or_model). Always succeeds, falling back to 'offline'."""
    prov = (ai_provider or "").strip().lower()
    key = (api_key or "").strip()

    if prov in ("gemini", "openai", "anthropic", "groq") and key:
        return prov, key

    if prov == "ollama":
        om = _ollama_model()
        if om:
            return "ollama", om

    # Environment Gemini fallback when user didn't pass a per-request key
    env_gemini = (os.getenv("GEMINI_API_KEY") or "").strip()
    if prov in ("", "local", "auto", "gemini") and env_gemini and env_gemini != "your_key_here":
        return "gemini", env_gemini

    # Local Ollama fallback if running
    if prov in ("", "local", "auto"):
        om = _ollama_model()
        if om:
            return "ollama", om

    return "offline", ""


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    cleaned = raw.strip()
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return None
    return None


def _call_llm_json(
    provider: str,
    credential: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float = 30.0,
) -> Optional[Dict[str, Any]]:
    """Queries the selected AI provider and parses a JSON object response."""
    if provider == "offline":
        return None
    raw_text = ""
    try:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
            payload = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": 0.35,
                    "responseMimeType": "application/json",
                },
            }
            with httpx.Client(timeout=timeout) as client:
                r = client.post(url, headers={"x-goog-api-key": credential, "Content-Type": "application/json"}, json=payload)
                if r.status_code == 200:
                    raw_text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                else:
                    logger.warning(f"ReelsAgent Gemini error {r.status_code}: {r.text[:200]}")
                    return None

        elif provider == "openai":
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {credential}", "Content-Type": "application/json"},
                    json={
                        "model": "gpt-4o-mini",
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.35,
                    },
                )
                if r.status_code == 200:
                    raw_text = r.json()["choices"][0]["message"]["content"]
                else:
                    logger.warning(f"ReelsAgent OpenAI error {r.status_code}: {r.text[:200]}")
                    return None

        elif provider == "anthropic":
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": credential,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": "claude-3-5-haiku-20241022",
                        "max_tokens": 1400,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                    },
                )
                if r.status_code == 200:
                    raw_text = r.json()["content"][0]["text"]
                else:
                    logger.warning(f"ReelsAgent Anthropic error {r.status_code}: {r.text[:200]}")
                    return None

        elif provider == "groq":
            with httpx.Client(timeout=timeout) as client:
                r = client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {credential}", "Content-Type": "application/json"},
                    json={
                        "model": "llama-3.3-70b-versatile",
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.35,
                    },
                )
                if r.status_code == 200:
                    raw_text = r.json()["choices"][0]["message"]["content"]
                else:
                    logger.warning(f"ReelsAgent Groq error {r.status_code}: {r.text[:200]}")
                    return None

        elif provider == "ollama":
            with httpx.Client(timeout=max(timeout, 45.0)) as client:
                r = client.post(
                    "http://localhost:11434/api/generate",
                    json={
                        "model": credential,
                        "prompt": f"{system_prompt}\n\n{user_prompt}",
                        "format": "json",
                        "stream": False,
                    },
                )
                if r.status_code == 200:
                    raw_text = r.json().get("response", "")
                else:
                    logger.warning(f"ReelsAgent Ollama error {r.status_code}: {r.text[:200]}")
                    return None
    except Exception as e:
        logger.warning(f"ReelsAgent provider {provider} failed ({type(e).__name__}: {e})")
        return None

    return _extract_json_object(raw_text)


# ------------------------------------------------------------------------------
# Clip Editing Analysis (timestamps, audio peaks, silence gaps, moment kind)
# ------------------------------------------------------------------------------
def _analyze_editing_context(
    video_path: Optional[str],
    start: float,
    duration: float,
    words: Sequence[Dict[str, Any]],
    hl: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    from pipeline.live_spike_detector import hype_score
    from pipeline.reel_format import classify

    dur = max(1.0, float(duration or 1.0))
    peaks: List[float] = []
    if video_path:
        try:
            from pipeline.template_registry import audio_peaks
            peaks = [round(float(p), 2) for p in audio_peaks(str(video_path), float(start), dur, max_peaks=6)]
        except Exception as e:
            logger.debug(f"ReelsAgent audio_peaks skipped: {e}")

    # Detect pauses (> 0.7s gaps) and leading/trailing dead air
    clean_words = [
        {"word": str(w.get("word", "")).strip(), "start": float(w.get("start", 0.0)), "end": float(w.get("end", 0.0))}
        for w in words
        if str(w.get("word", "")).strip()
    ]
    pauses: List[Dict[str, float]] = []
    lead_silence = 0.0
    tail_silence = 0.0
    if clean_words:
        lead_silence = round(max(0.0, clean_words[0]["start"]), 2)
        tail_silence = round(max(0.0, dur - clean_words[-1]["end"]), 2)
        for a, b in zip(clean_words, clean_words[1:]):
            gap = b["start"] - a["end"]
            if gap >= 0.7:
                pauses.append({"start": round(a["end"], 2), "end": round(b["start"], 2), "gap": round(gap, 2)})

    # Find highest-hype words as backup energy anchors
    hype_words = [
        {"word": w["word"], "at": round(w["start"], 2), "score": round(hype_score(w["word"]), 2)}
        for w in clean_words
        if hype_score(w["word"]) >= 0.6
    ]
    hype_words.sort(key=lambda x: -x["score"])

    kind = classify(clean_words, hl or {})
    transcript = " ".join(w["word"] for w in clean_words)
    wps = round(len(clean_words) / dur, 2)

    return {
        "duration": round(dur, 2),
        "peaks": peaks,
        "loudest": peaks[0] if peaks else (hype_words[0]["at"] if hype_words else round(dur * 0.6, 2)),
        "pauses": pauses[:8],
        "lead_silence": lead_silence,
        "tail_silence": tail_silence,
        "hype_words": hype_words[:6],
        "moment_kind": kind,
        "wps": wps,
        "transcript": transcript,
        "words_count": len(clean_words),
    }


def _short_hook_text(words: Sequence[Dict[str, Any]], moment_kind: str) -> str:
    """Short punchy 3-6 word hook line for a top overlay."""
    text = " ".join(str(w.get("word", "")).strip() for w in words).strip()
    if text:
        # Look for an exclamatory / question sentence first
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        punchy = [s for s in sents if ("!" in s or "?" in s) and 2 <= len(s.split()) <= 7]
        if punchy:
            return punchy[0].upper()[:42]
    defaults = {
        "death": "WAIT FOR THE ENDING 💀",
        "crash": "BRO FORGOT HOW TO DRIVE 😭",
        "cops": "INSTANT REGRET 🚨",
        "glitch": "PHYSICS BROKE 💀",
        "npc": "HUMBLED BY AN NPC 😭",
        "fail": "WAIT FOR IT... 💀",
        "discovery": "NO WAY THIS IS REAL 🤯",
        "laugh": "COULD NOT STOP LAUGHING 😂",
        "win": "CLEANEST MOVE EVER 🔥",
    }
    return defaults.get(moment_kind, "WAIT FOR IT... 🔥")


# ------------------------------------------------------------------------------
# Normalization & Sanitization
# ------------------------------------------------------------------------------
def _valid_font_ids() -> List[str]:
    try:
        from pipeline.studio import fonts
        return [f["id"] for f in fonts()] or ["impact"]
    except Exception:
        return ["impact"]


def _sanitize_text_layer(raw: Dict[str, Any], clip_len: float, z_idx: int) -> Optional[Dict[str, Any]]:
    text = str(raw.get("text") or "").strip()
    if not text:
        return None
    start = _clamp(float(raw.get("start") or 0.0), 0.0, max(0.0, clip_len - 0.3))
    end_raw = raw.get("end")
    end = float(end_raw) if end_raw is not None else min(clip_len, start + 3.0)
    end = _clamp(end, min(clip_len, start + 0.3), clip_len)
    if end - start < 0.25:
        return None

    fonts = _valid_font_ids()
    font = str(raw.get("font") or "impact")
    if font not in fonts:
        font = "impact" if "impact" in fonts else fonts[0]

    align = str(raw.get("align") or "center").lower()
    if align not in ("left", "center", "right"):
        align = "center"

    anim = "pop" if str(raw.get("anim") or "pop").lower() == "pop" else "none"
    bg_raw = str(raw.get("bg") or "").strip()
    bg = _safe_color(bg_raw, "") if bg_raw else ""

    return {
        "id": str(raw.get("id") or _uid())[:16],
        "text": text[:160],
        "start": round(start, 2),
        "end": round(end, 2),
        "x": round(_clamp(float(raw.get("x") if raw.get("x") is not None else 0.5), 0.1, 0.9), 3),
        "y": round(_clamp(float(raw.get("y") if raw.get("y") is not None else 0.16), 0.06, 0.9), 3),
        "size": int(_clamp(float(raw.get("size") or 76), 24, 180)),
        "color": _safe_color(raw.get("color"), "#FFFFFF"),
        "outline_color": _safe_color(raw.get("outline_color"), "#000000"),
        "outline": int(_clamp(float(raw.get("outline") if raw.get("outline") is not None else 6), 0, 20)),
        "bg": bg,
        "font": font,
        "anim": anim,
        "width": round(_clamp(float(raw.get("width") if raw.get("width") is not None else 0.85), 0.3, 1.0), 2),
        "align": align,
        "z": int(raw.get("z") or z_idx),
    }


def _sanitize_sound_layer(raw: Dict[str, Any], clip_len: float) -> Optional[Dict[str, Any]]:
    from pipeline.sound_library import SFX_KINDS, SFX_VOLUME
    kind = str(raw.get("kind") or "").strip().lower()
    aliases = {
        "boom": "bass_drop",
        "vine_boom": "bass_drop",
        "hit": "impact",
        "punch": "impact",
        "drop": "bass_drop",
        "transition": "whoosh",
    }
    kind = aliases.get(kind, kind)
    if kind not in SFX_KINDS:
        return None
    at = _clamp(float(raw.get("at") or 0.0), 0.0, max(0.0, clip_len - 0.1))
    vol = _clamp(float(raw.get("volume") if raw.get("volume") is not None else SFX_VOLUME.get(kind, 0.6)), 0.1, 1.5)
    return {
        "id": str(raw.get("id") or _uid())[:16],
        "kind": kind,
        "at": round(at, 2),
        "volume": round(vol, 2),
    }


def _sanitize_style_patch(raw: Dict[str, Any]) -> Dict[str, Any]:
    from pipeline.sound_library import MOODS
    from pipeline.subtitle_generator import STYLE_CONFIGS
    from pipeline.template_registry import TEMPLATE_REGISTRY

    out: Dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out

    if "template" in raw:
        t = str(raw["template"] or "").strip()
        if t in TEMPLATE_REGISTRY and t != "auto":
            out["template"] = t
    if "subtitle_style" in raw:
        s = str(raw["subtitle_style"] or "").strip()
        if s in STYLE_CONFIGS:
            out["subtitle_style"] = s
    if "text_color" in raw:
        c = str(raw["text_color"] or "").strip()
        out["text_color"] = _safe_color(c, "") if c else ""
    if "highlight_color" in raw:
        c = str(raw["highlight_color"] or "").strip()
        out["highlight_color"] = _safe_color(c, "") if c else ""
    if "music_mood" in raw:
        m = str(raw["music_mood"] or "").strip()
        if m == "auto" or m in MOODS:
            out["music_mood"] = m
    for bool_key in ("bg_music", "remove_silence", "enable_progress_bar", "profanity_censor", "hook_teaser", "reel_format"):
        if bool_key in raw and isinstance(raw[bool_key], bool):
            out[bool_key] = raw[bool_key]
    if "facecam_position" in raw and raw["facecam_position"] in ("auto", "top_left", "top_right", "bottom_left", "bottom_right"):
        out["facecam_position"] = raw["facecam_position"]
    return out


# ------------------------------------------------------------------------------
# 1. Automatic Pipeline Reels Polish
# ------------------------------------------------------------------------------
def plan_auto_reel_edit(
    *,
    video_path: str,
    start_time: float,
    duration: float,
    words: Sequence[Dict[str, Any]],
    hl: Optional[Dict[str, Any]] = None,
    reel_format: bool = True,
    has_hook_title: bool = False,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Produces an automatic, non-destructive Reels editing polish for a freshly clipped video:
    - Peak-synced sound effects (riser -> impact/bass_drop, opening whoosh)
    - Optional top hook text overlay (skipped when `reel_format` already draws its centered hook)
    - Music mood & hook_teaser hint + transparent editing notes saved in Studio layers
    """
    ctx = _analyze_editing_context(video_path, start_time, duration, words, hl)
    dur = ctx["duration"]
    peak = float(ctx["loudest"] or dur * 0.6)
    kind = ctx["moment_kind"]

    provider, cred = _resolve_provider(ai_provider, api_key)
    try:
        from pipeline.reels_analytics import load_approved_rules
        approved_rules = load_approved_rules()
    except Exception:
        approved_rules = ""
    ai_plan: Optional[Dict[str, Any]] = None
    if provider != "offline" and ctx["words_count"] >= 3:
        sys_p = (
            "You are a senior short-form Reels/TikTok video editor. Return ONLY JSON.\n"
            "Given a clip's transcript, duration, and loudest audio peak timestamps, pick:\n"
            "- hook_text: short 2-6 word uppercase hook overlay (or empty string if none needed)\n"
            "- sfx: up to 3 sound effects from [whoosh, riser, impact, bass_drop, pop, ding, sparkle, glitch, record_scratch]\n"
            "  each as {\"kind\": ..., \"at\": seconds, \"volume\": 0.4..0.9}\n"
            "- music_mood: one of [hype, gaming, suspense, chill, funny, epic, edm, calm]\n"
            "- hook_teaser: boolean (true when the best moment is after 2.5s)\n"
            "- notes: array of 1-3 short bullet strings explaining why."
        )
        if approved_rules:
            sys_p += f"\n\nApproved editing rules from RULES.md (follow strictly):\n{approved_rules}"
        usr_p = json.dumps({
            "duration_sec": dur,
            "moment_kind": kind,
            "loudest_peak_sec": peak,
            "all_peaks_sec": ctx["peaks"],
            "transcript": ctx["transcript"][:1000],
        })
        ai_plan = _call_llm_json(provider, cred, sys_p, usr_p, timeout=18.0)

    sounds: List[Dict[str, Any]] = []
    texts: List[Dict[str, Any]] = []
    notes: List[str] = []

    if ai_plan:
        for s in ai_plan.get("sfx") or []:
            if isinstance(s, dict):
                san = _sanitize_sound_layer(s, dur)
                if san:
                    sounds.append(san)
        if not reel_format and not has_hook_title and ai_plan.get("hook_text"):
            t_san = _sanitize_text_layer({
                "text": str(ai_plan["hook_text"]),
                "start": 0.0,
                "end": min(dur, 3.2),
                "x": 0.5,
                "y": 0.14,
                "size": 76,
                "color": "#FFFFFF",
                "outline_color": "#000000",
                "outline": 7,
                "font": "impact",
                "anim": "pop",
            }, dur, 1)
            if t_san:
                texts.append(t_san)
        mood = str(ai_plan.get("music_mood") or "auto")
        teaser = bool(ai_plan.get("hook_teaser")) if "hook_teaser" in ai_plan else (peak > 2.5)
        notes = [str(n).strip() for n in (ai_plan.get("notes") or []) if str(n).strip()][:3]
        used_provider = provider
    else:
        used_provider = "offline"
        mood_map = {
            "death": "funny", "crash": "hype", "cops": "suspense", "glitch": "funny",
            "npc": "funny", "fail": "funny", "discovery": "epic", "laugh": "funny", "win": "hype",
        }
        mood = mood_map.get(kind, "hype" if ctx["wps"] >= 2.3 else "gaming")
        teaser = peak > 2.8 and dur >= 6.0

        # Opening transition whoosh
        if dur >= 3.0:
            sounds.append(_sanitize_sound_layer({"kind": "whoosh", "at": 0.15, "volume": 0.45}, dur))
        # Riser leading into the peak (avoid duplicating reel_format's own boom if reel_format is on)
        if peak >= 1.5:
            riser_at = max(0.3, peak - 0.85)
            sounds.append(_sanitize_sound_layer({"kind": "riser", "at": riser_at, "volume": 0.45}, dur))
        if not reel_format:
            sounds.append(_sanitize_sound_layer({"kind": "impact", "at": peak, "volume": 0.65}, dur))
            if not has_hook_title:
                hook_line = _short_hook_text(words, kind)
                t_san = _sanitize_text_layer({
                    "text": hook_line,
                    "start": 0.0,
                    "end": min(dur, 3.0),
                    "x": 0.5,
                    "y": 0.14,
                    "size": 74,
                    "color": "#FFFFFF",
                    "outline_color": "#000000",
                    "outline": 7,
                    "font": "impact",
                    "anim": "pop",
                }, dur, 1)
                if t_san:
                    texts.append(t_san)
        sounds = [s for s in sounds if s is not None]
        notes = [
            f"Placed {len(sounds)} peak-synced SFX (peak at {peak:.1f}s)",
            f"Matched {mood} mood for {kind} moment",
        ]
        if texts:
            notes.append(f"Added opening hook overlay: \"{texts[0]['text']}\"")

    return {
        "provider_used": used_provider,
        "sounds": sounds[:4],
        "texts": texts[:2],
        "music_mood": mood,
        "hook_teaser": teaser,
        "notes": notes,
    }


# ------------------------------------------------------------------------------
# 2. Interactive Studio Reels Editing Agent
# ------------------------------------------------------------------------------
def _offline_studio_plan(
    instruction: str,
    state: Dict[str, Any],
    ctx: Dict[str, Any],
) -> Dict[str, Any]:
    """Deterministic fallback when no external LLM / Ollama is reachable."""
    low = (instruction or "").strip().lower()
    is_auto = not low or any(k in low for k in ("auto", "polish", "best", "viral", "punchier", "improve", "edit this"))

    trim = list(state.get("trim") or [0.0, ctx["duration"]])
    src_dur = float(state.get("source_dur") or trim[1] or ctx["duration"])
    cur_start, cur_end = float(trim[0]), float(trim[1])
    clip_len = max(1.5, cur_end - cur_start)
    style = dict(state.get("style") or {})
    texts = list(state.get("texts") or [])
    sounds = list(state.get("sounds") or [])

    patch_style: Dict[str, Any] = {}
    new_trim: Optional[List[float]] = None
    add_texts: List[Dict[str, Any]] = []
    replace_texts: Optional[List[Dict[str, Any]]] = None
    add_sounds: List[Dict[str, Any]] = []
    replace_sounds: Optional[List[Dict[str, Any]]] = None
    music_volume: Optional[float] = None
    hook_caption: Optional[str] = None
    summary: List[str] = []

    peak = float(ctx["loudest"] or clip_len * 0.6)
    peak = _clamp(peak, 0.2, max(0.2, clip_len - 0.2))

    # 1. Explicit trim / dead-air tightening
    if "tight" in low or "dead air" in low or "silence" in low or "trim" in low or "shorter" in low or is_auto:
        if ctx["lead_silence"] > 0.45 and cur_start + ctx["lead_silence"] - 0.2 < cur_end - 2.0:
            new_start = round(cur_start + ctx["lead_silence"] - 0.15, 2)
        else:
            new_start = cur_start
        if ctx["tail_silence"] > 0.6 and cur_end - ctx["tail_silence"] + 0.25 > new_start + 2.0:
            new_end = round(cur_end - ctx["tail_silence"] + 0.25, 2)
        else:
            new_end = cur_end
        time_hint = _TIMECODE_RE.search(low)
        if time_hint:
            explicit_t = float(time_hint.group(1))
            if cur_start + explicit_t + 0.2 <= cur_end and (new_end - new_start) < (explicit_t + 0.2):
                new_end = min(cur_end, round(new_start + explicit_t + 0.25, 2))
        if abs(new_start - cur_start) >= 0.25 or abs(new_end - cur_end) >= 0.25:
            new_trim = [_clamp(new_start, 0.0, src_dur - 1.5), _clamp(new_end, 1.5, src_dur)]
            clip_len = max(1.5, new_trim[1] - new_trim[0])
            summary.append(f"Tightened trim to {new_trim[0]:.1f}s–{new_trim[1]:.1f}s (removed leading/trailing dead air)")
        if "silence" in low or "dead air" in low or is_auto:
            patch_style["remove_silence"] = True
            summary.append("Enabled automatic dead-air silence removal")

    # 2. Layout / template intents
    template_hints = {
        "split": "split_screen", "50/50": "split_screen",
        "blur": "blurred_bg", "full": "auto_crop", "auto crop": "auto_crop",
        "zoom": "zoom_punch", "punch": "zoom_punch", "facecam": "gameplay_facecam",
        "pip": "pip", "podcast": "stacked_podcast", "cinematic": "cinematic_bars",
    }
    for kw, tpl in template_hints.items():
        if kw in low:
            patch_style["template"] = tpl
            patch_style["reel_format"] = False
            summary.append(f"Switched layout to {tpl}")
            break

    # 3. Caption style intents
    style_hints = {
        "hormozi": "hormozi", "beast": "beast_mode", "neon": "bold_neon",
        "minimal": "minimalist", "pill": "educational_pill", "karaoke": "karaoke_glow",
        "typewriter": "typewriter", "comic": "comic_pop", "retro": "retro_yellow",
        "one word": "one_word", "streamer": "streamer_phrase", "emoji": "emoji_auto",
    }
    for kw, st_id in style_hints.items():
        if kw in low:
            patch_style["subtitle_style"] = st_id
            patch_style["reel_format"] = False
            summary.append(f"Updated caption style to {st_id}")
            break
    if is_auto and "subtitle_style" not in patch_style and not style.get("reel_format"):
        patch_style["subtitle_style"] = "hormozi"
        summary.append("Set high-retention Hormozi captions")

    # 4. Color intents
    if "yellow" in low:
        patch_style["highlight_color"] = "#FFE600"
        summary.append("Set spoken-word highlight color to yellow")
    elif "green" in low:
        patch_style["highlight_color"] = "#22C55E"
        summary.append("Set spoken-word highlight color to green")
    elif "cyan" in low or "blue" in low:
        patch_style["highlight_color"] = "#22D3EE"
        summary.append("Set spoken-word highlight color to cyan")

    # 5. Music intents
    if "no music" in low or "remove music" in low or "mute music" in low:
        patch_style["bg_music"] = False
        summary.append("Turned off background music")
    else:
        for mood_kw in ("hype", "gaming", "suspense", "chill", "funny", "epic", "edm", "calm", "piano", "acoustic"):
            if mood_kw in low:
                patch_style["bg_music"] = True
                patch_style["music_mood"] = mood_kw
                music_volume = 0.22
                summary.append(f"Enabled {mood_kw} background music (auto-ducked)")
                break
        if is_auto and not style.get("bg_music") and "bg_music" not in patch_style:
            patch_style["bg_music"] = True
            patch_style["music_mood"] = "hype" if ctx["wps"] >= 2.2 else "chill"
            music_volume = 0.2
            summary.append(f"Added {patch_style['music_mood']} background music")

    # 6. Sound effects intents
    if "remove sfx" in low or "no sfx" in low or "clear sound" in low or "no sound" in low:
        replace_sounds = []
        summary.append("Cleared all Studio sound effects")
    else:
        time_match = _TIMECODE_RE.search(low)
        target_t = _clamp(float(time_match.group(1)), 0.0, max(0.0, clip_len - 0.1)) if time_match else peak
        requested_sfx = []
        for kw, kind in [
            ("boom", "bass_drop"), ("bass", "bass_drop"), ("impact", "impact"),
            ("riser", "riser"), ("whoosh", "whoosh"), ("pop", "pop"),
            ("glitch", "glitch"), ("ding", "ding"), ("sparkle", "sparkle"),
            ("airhorn", "airhorn"), ("scratch", "record_scratch"),
            ("explosion", "explosion"), ("punch", "punch"), ("cheer", "crowd_cheer"), ("laugh track", "laugh_track"),
            ("trombone", "sad_trombone"), ("siren", "siren"), ("cash register", "cash_register"),
            ("crickets", "crickets"), ("applause", "applause"), ("gunshot", "gunshot"), ("glass", "glass_break"),
        ]:
            if kw in low and kind not in requested_sfx:
                requested_sfx.append(kind)
        if requested_sfx:
            for kind in requested_sfx:
                at = max(0.2, target_t - 0.8) if kind == "riser" else (0.15 if kind == "whoosh" else target_t)
                san = _sanitize_sound_layer({"kind": kind, "at": at}, clip_len)
                if san:
                    add_sounds.append(san)
                    summary.append(f"Added {kind} SFX at {san['at']:.1f}s")
        elif is_auto and not sounds:
            for kind, at, vol in [
                ("whoosh", 0.15, 0.45),
                ("riser", max(0.2, peak - 0.85), 0.45),
                ("impact", peak, 0.65),
            ]:
                san = _sanitize_sound_layer({"kind": kind, "at": at, "volume": vol}, clip_len)
                if san:
                    add_sounds.append(san)
            summary.append(f"Added peak-synced whoosh/riser/impact around {peak:.1f}s")

    # 7. Text / Hook overlay intents
    if "remove text" in low or "clear text" in low:
        replace_texts = []
        summary.append("Removed all text overlays")
    else:
        quoted = re.findall(r'["\']([^"\']{2,90})["\']', instruction or "")
        if quoted:
            if "hook" in low and style.get("reel_format"):
                hook_caption = quoted[0]
                summary.append(f"Updated Reel hook caption to \"{hook_caption}\"")
            else:
                san = _sanitize_text_layer({
                    "text": quoted[0],
                    "start": 0.0 if ("hook" in low or "start" in low) else max(0.0, peak - 0.3),
                    "end": min(clip_len, 3.2 if ("hook" in low or "start" in low) else peak + 2.2),
                    "x": 0.5,
                    "y": 0.15 if ("top" in low or "hook" in low) else 0.48,
                    "size": 82,
                    "color": "#FFE600" if "yellow" in low else "#FFFFFF",
                    "outline": 7,
                    "font": "impact",
                    "anim": "pop",
                }, clip_len, len(texts) + 1)
                if san:
                    add_texts.append(san)
                    summary.append(f"Added text overlay \"{san['text']}\" ({san['start']:.1f}s–{san['end']:.1f}s)")
        elif is_auto and not texts and not style.get("reel_format"):
            hook_line = _short_hook_text(state.get("words") or [], ctx["moment_kind"])
            san = _sanitize_text_layer({
                "text": hook_line,
                "start": 0.0,
                "end": min(clip_len, 3.0),
                "x": 0.5,
                "y": 0.14,
                "size": 76,
                "color": "#FFFFFF",
                "outline": 7,
                "font": "impact",
                "anim": "pop",
            }, clip_len, 1)
            if san:
                add_texts.append(san)
                summary.append(f"Added opening hook text \"{san['text']}\"")

    # 8. Effects intents
    if "teaser" in low:
        patch_style["hook_teaser"] = "no teaser" not in low and "off" not in low
        summary.append(f"{'Enabled' if patch_style['hook_teaser'] else 'Disabled'} 1.2s opening teaser")
    elif is_auto and peak > 2.8 and clip_len >= 6.0 and not style.get("hook_teaser"):
        patch_style["hook_teaser"] = True
        summary.append("Enabled 1.2s best-moment opening teaser")

    if "progress" in low:
        patch_style["enable_progress_bar"] = "no progress" not in low and "off" not in low
        summary.append(f"{'Enabled' if patch_style['enable_progress_bar'] else 'Disabled'} progress bar")

    if not summary:
        # Helpful fallback improvement when instruction didn't match a keyword
        patch_style["remove_silence"] = True
        if not style.get("bg_music"):
            patch_style["bg_music"] = True
            patch_style["music_mood"] = "auto"
            music_volume = 0.2
        if not sounds:
            san = _sanitize_sound_layer({"kind": "impact", "at": peak, "volume": 0.6}, clip_len)
            if san:
                add_sounds.append(san)
        summary.append("Applied smart pacing cleanup, audio polish, and peak impact SFX")

    auto_render = any(k in low for k in ("render now", "and render", "apply and render", "export now"))
    reply = "Done — I updated the clip in Studio: " + "; ".join(summary) + "."

    return {
        "reply": reply,
        "summary": summary,
        "patch": {
            "trim": new_trim,
            "style": patch_style,
            "music_volume": music_volume,
            "texts_mode": "replace" if replace_texts is not None else "merge",
            "texts": replace_texts if replace_texts is not None else add_texts,
            "remove_text_ids": [],
            "sounds_mode": "replace" if replace_sounds is not None else "merge",
            "sounds": replace_sounds if replace_sounds is not None else add_sounds,
            "remove_sound_ids": [],
            "words": None,
            "hook_caption": hook_caption,
            "auto_render": auto_render,
        },
    }


def run_studio_agent(
    *,
    clip_id: str,
    instruction: str,
    state: Dict[str, Any],
    source_video: Optional[str] = None,
    pad_before: float = 0.0,
    hl: Optional[Dict[str, Any]] = None,
    history: Optional[List[Dict[str, str]]] = None,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Runs the interactive Reels Editing Agent for a Studio clip and returns a validated
    Studio patch (`{reply, provider_used, summary, patch}`).
    """
    from pipeline.sound_library import MOODS, SFX_KINDS
    from pipeline.subtitle_generator import STYLE_CONFIGS
    from pipeline.template_registry import TEMPLATE_REGISTRY

    trim = list(state.get("trim") or [0.0, 30.0])
    src_dur = float(state.get("source_dur") or trim[1] or 30.0)
    cur_start = _clamp(float(trim[0]), 0.0, max(0.0, src_dur - 1.5))
    cur_end = _clamp(float(trim[1]), cur_start + 1.5, src_dur)
    clip_len = max(1.5, cur_end - cur_start)

    all_words = list(state.get("words") or [])
    clip_words = [
        {
            "word": str(w.get("word", "")).strip(),
            "start": round(max(0.0, float(w.get("start", 0.0)) - cur_start), 2),
            "end": round(min(clip_len, max(0.0, float(w.get("end", 0.0)) - cur_start)), 2),
        }
        for w in all_words
        if float(w.get("end", 0.0)) > cur_start and float(w.get("start", 0.0)) < cur_end
    ]

    ctx = _analyze_editing_context(source_video, cur_start, clip_len, clip_words, hl)
    provider, cred = _resolve_provider(ai_provider, api_key)

    valid_templates = [t for t in TEMPLATE_REGISTRY.keys() if t != "auto"]
    valid_styles = list(STYLE_CONFIGS.keys())
    valid_moods = ["auto"] + list(MOODS.keys())

    ai_raw: Optional[Dict[str, Any]] = None
    if provider != "offline":
        try:
            from pipeline.reels_analytics import load_approved_rules
            approved_rules = load_approved_rules()
        except Exception:
            approved_rules = ""
        rules_block = f"\n\nApproved editing rules from RULES.md:\n{approved_rules}\n" if approved_rules else ""
        sys_prompt = (
            "You are Hookline Reels Editor Agent — an expert vertical short-form video editor.\n"
            "You edit clips inside the Studio by returning ONLY a strict JSON object (no markdown).\n\n"
            f"Valid templates: {valid_templates}\n"
            f"Valid subtitle_style: {valid_styles}\n"
            f"Valid music_mood: {valid_moods}\n"
            f"Valid sfx kinds: {SFX_KINDS}\n"
            f"Valid fonts: {_valid_font_ids()}\n\n"
            "Rules:\n"
            "- Only modify fields that help fulfill the user's request (or do a full high-retention polish if asked to auto-edit).\n"
            "- Keep clip-relative timestamps (`start`, `end`, `at`) within [0, clip_duration].\n"
            "- Keep `trim` within [0, source_dur] with trim[1] - trim[0] >= 1.5.\n"
            "- Normalized frame coords: x, y in [0.1, 0.9] (y=0.14 top hook, y=0.50 center, y=0.84 bottom).\n"
            "- Note: picking a new template or subtitle_style requires setting style.reel_format=false unless user wants reel_format.\n\n"
            f"{rules_block}"
            "Return JSON schema:\n"
            "{\n"
            '  "reply": "Short friendly message summarizing what you changed",\n'
            '  "summary": ["Bullet 1", "Bullet 2"],\n'
            '  "trim": [start_sec, end_sec] | null,\n'
            '  "style": {"template"?: str, "subtitle_style"?: str, "text_color"?: "#RRGGBB", "highlight_color"?: "#RRGGBB", '
            '"bg_music"?: bool, "music_mood"?: str, "remove_silence"?: bool, "enable_progress_bar"?: bool, '
            '"profanity_censor"?: bool, "hook_teaser"?: bool, "reel_format"?: bool},\n'
            '  "music_volume": float (0.05..0.8) | null,\n'
            '  "texts_mode": "merge" | "replace",\n'
            '  "texts": [{"text": str, "start": float, "end": float, "x": float, "y": float, "size": int, "color": "#FFFFFF", '
            '"outline_color": "#000000", "outline": int, "bg": "", "font": "impact", "anim": "pop"|"none", "align": "center"}],\n'
            '  "remove_text_ids": [str],\n'
            '  "sounds_mode": "merge" | "replace",\n'
            '  "sounds": [{"kind": str, "at": float, "volume": float}],\n'
            '  "remove_sound_ids": [str],\n'
            '  "hook_caption": str | null,\n'
            '  "auto_render": bool\n'
            "}"
        )
        user_payload = {
            "instruction": instruction or "Auto-edit this clip into a high-retention vertical Reel.",
            "recent_history": (history or [])[-6:],
            "clip_context": {
                "clip_id": clip_id,
                "source_dur": round(src_dur, 2),
                "current_trim": [round(cur_start, 2), round(cur_end, 2)],
                "clip_duration": round(clip_len, 2),
                "pad_before": round(float(pad_before), 2),
                "moment_kind": ctx["moment_kind"],
                "audio_peaks_in_clip": ctx["peaks"],
                "loudest_peak_sec": ctx["loudest"],
                "dead_air_pauses": ctx["pauses"],
                "lead_silence": ctx["lead_silence"],
                "tail_silence": ctx["tail_silence"],
                "transcript_words": clip_words[:180],
                "current_style": state.get("style") or {},
                "current_music_volume": state.get("music_volume", 0.25),
                "current_texts": state.get("texts") or [],
                "current_sounds": state.get("sounds") or [],
            },
        }
        ai_raw = _call_llm_json(provider, cred, sys_prompt, json.dumps(user_payload), timeout=28.0)

    if not ai_raw:
        offline = _offline_studio_plan(instruction, state, ctx)
        return {
            "reply": offline["reply"],
            "provider_used": "offline",
            "summary": offline["summary"],
            "patch": offline["patch"],
        }

    # Sanitize LLM output strictly
    new_trim = None
    if isinstance(ai_raw.get("trim"), (list, tuple)) and len(ai_raw["trim"]) == 2:
        try:
            ts = _clamp(float(ai_raw["trim"][0]), 0.0, max(0.0, src_dur - 1.5))
            te = _clamp(float(ai_raw["trim"][1]), ts + 1.5, src_dur)
            if te - ts >= 1.5:
                new_trim = [round(ts, 2), round(te, 2)]
                clip_len = te - ts
        except (TypeError, ValueError):
            new_trim = None

    style_patch = _sanitize_style_patch(ai_raw.get("style") or {})
    mv_raw = ai_raw.get("music_volume")
    music_volume = round(_clamp(float(mv_raw), 0.05, 0.8), 2) if isinstance(mv_raw, (int, float)) else None

    texts_mode = "replace" if ai_raw.get("texts_mode") == "replace" else "merge"
    san_texts: List[Dict[str, Any]] = []
    existing_t_count = len(state.get("texts") or [])
    for idx, t in enumerate(ai_raw.get("texts") or []):
        if isinstance(t, dict):
            st = _sanitize_text_layer(t, clip_len, existing_t_count + idx + 1)
            if st:
                san_texts.append(st)

    sounds_mode = "replace" if ai_raw.get("sounds_mode") == "replace" else "merge"
    san_sounds: List[Dict[str, Any]] = []
    for s in ai_raw.get("sounds") or []:
        if isinstance(s, dict):
            ss = _sanitize_sound_layer(s, clip_len)
            if ss:
                san_sounds.append(ss)

    existing_t_ids = {str(t.get("id")) for t in (state.get("texts") or []) if t.get("id")}
    existing_s_ids = {str(s.get("id")) for s in (state.get("sounds") or []) if s.get("id")}
    rm_t_ids = [str(i) for i in (ai_raw.get("remove_text_ids") or []) if str(i) in existing_t_ids]
    rm_s_ids = [str(i) for i in (ai_raw.get("remove_sound_ids") or []) if str(i) in existing_s_ids]

    hook_cap = ai_raw.get("hook_caption")
    hook_caption = str(hook_cap).strip()[:80] if isinstance(hook_cap, str) and hook_cap.strip() else None

    summary = [str(x).strip() for x in (ai_raw.get("summary") or []) if str(x).strip()][:8]
    reply = str(ai_raw.get("reply") or "").strip() or ("Applied edits: " + "; ".join(summary) if summary else "Applied Reels edits in Studio.")

    return {
        "reply": reply,
        "provider_used": provider,
        "summary": summary,
        "patch": {
            "trim": new_trim,
            "style": style_patch,
            "music_volume": music_volume,
            "texts_mode": texts_mode,
            "texts": san_texts,
            "remove_text_ids": rm_t_ids,
            "sounds_mode": sounds_mode,
            "sounds": san_sounds,
            "remove_sound_ids": rm_s_ids,
            "words": None,
            "hook_caption": hook_caption,
            "auto_render": bool(ai_raw.get("auto_render", False)),
        },
    }
