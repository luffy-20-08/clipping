"""
Highlight Detector Module for AutoShorts Pipeline.

Implements zero-cost, local AI highlight detection without any paid APIs:
1. Audio RMS Energy Peaks (loudness/cheering/excitement analysis via scipy & pydub)
2. Transcript Speech Density & Conversational Hook heuristics
3. Non-Maximum Suppression (NMS) to select the most engaging, non-overlapping 30-to-60-second chunks
4. Optional local Ollama LLM virality scoring (with graceful offline fallback)
"""

import json
import logging
import math
import re
import time
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import numpy as np
import httpx
from scipy.io import wavfile

from core.config import GEMINI_MODEL, HOOK_PAYOFF_KEYWORDS

# Suppress URL and credential logging from httpx/httpcore
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("autoshorts.highlight_detector")

# High-impact viral hooks and conversational triggers for Shorts/Reels/TikTok
VIRAL_HOOKS_HIGH = [
    "look at this", "watch this", "secret", "never", "unbelievable", "omg", "oh my god",
    "crazy", "why you should", "how to", "wait until", "the truth about", "i can't believe",
    "mind-blowing", "insane", "you won't believe", "this changes everything", "stop doing",
    "biggest mistake", "number one", "first thing", "here is why", "did you know",
    "listen to this", "pay attention", "the crazy thing", "shocking", "wtf", "life hack",
    "game changer", "don't do this", "listen closely", "here is the thing", "the reason why",
    "nobody talks about", "rule number one", "what if i told you"
]

VIRAL_HOOKS_MEDIUM = [
    "actually", "important", "remember", "always", "proven", "best", "worst", "mistake",
    "warning", "money", "fast", "easy", "simple", "hack", "trick", "tip", "everyone",
    "nobody", "million", "dollar", "free", "dangerous", "power", "protect", "win"
]


def compute_audio_rms_profile(
    wav_path: str,
    frame_duration: float = 1.0,
    hop_duration: float = 0.5
) -> Tuple[np.ndarray, float]:
    """
    Computes normalized RMS energy profile across audio in rolling time frames using scipy.
    Falls back to pydub if scipy fails.
    
    Returns:
        tuple: (rms_profile_array, total_duration_seconds)
    """
    total_duration = 0.0
    data = None
    sample_rate = 16000

    # 1. Try reading via scipy.io.wavfile
    try:
        sample_rate, raw_data = wavfile.read(wav_path)
        if raw_data.ndim > 1:
            raw_data = raw_data.mean(axis=1)

        if raw_data.dtype == np.int16:
            data = raw_data.astype(np.float32) / 32768.0
        elif raw_data.dtype == np.int32:
            data = raw_data.astype(np.float32) / 2147483648.0
        else:
            data = raw_data.astype(np.float32)
        total_duration = len(data) / sample_rate
    except Exception as e_scipy:
        logger.warning(f"scipy.io.wavfile failed ({e_scipy}). Trying pydub fallback...")
        try:
            from pydub import AudioSegment
            audio = AudioSegment.from_file(wav_path)
            sample_rate = audio.frame_rate
            samples = audio.get_array_of_samples()
            raw_data = np.array(samples, dtype=np.float32)
            if audio.channels > 1:
                raw_data = raw_data.reshape((-1, audio.channels)).mean(axis=1)
            data = raw_data / float(1 << (8 * audio.sample_width - 1))
            total_duration = len(audio) / 1000.0
        except Exception as e_pydub:
            logger.error(f"Both scipy and pydub failed to read audio: {e_pydub}")
            return np.ones(10, dtype=np.float32) * 0.5, 10.0

    total_samples = len(data)
    frame_size = int(frame_duration * sample_rate)
    hop_size = int(hop_duration * sample_rate)

    if frame_size <= 0 or total_samples < frame_size:
        return np.ones(1, dtype=np.float32), max(1.0, total_duration)

    rms_list = []
    for start in range(0, total_samples - frame_size + 1, hop_size):
        frame = data[start : start + frame_size]
        rms = np.sqrt(np.mean(frame ** 2) + 1e-12)
        rms_list.append(rms)

    if not rms_list:
        return np.ones(1, dtype=np.float32), max(1.0, total_duration)

    rms_arr = np.array(rms_list, dtype=np.float32)
    min_val, max_val = np.min(rms_arr), np.max(rms_arr)
    if max_val > min_val:
        rms_norm = (rms_arr - min_val) / (max_val - min_val)
    else:
        rms_norm = np.ones_like(rms_arr) * 0.5

    return rms_norm, total_duration


def get_audio_energy_for_window(
    rms_arr: np.ndarray,
    total_duration: float,
    start_time: float,
    end_time: float,
    hop_duration: float = 0.5,
) -> float:
    """
    Calculates combined mean + peak energy score [0.0, 1.0] for a given time window.
    High peak energy indicates laughter, shouting, or emotional spikes.
    """
    if len(rms_arr) == 0 or total_duration <= 0:
        return 0.5

    start_idx = max(0, int(start_time / hop_duration))
    end_idx = min(len(rms_arr), int(end_time / hop_duration) + 1)

    if start_idx >= end_idx or start_idx >= len(rms_arr):
        return 0.5

    window_rms = rms_arr[start_idx:end_idx]
    mean_energy = float(np.mean(window_rms))
    peak_energy = float(np.max(window_rms))

    # Blend mean activity with peak energy (reaction/punchline)
    return round(0.50 * mean_energy + 0.50 * peak_energy, 3)


def evaluate_transcript_heuristics(
    words: List[Dict[str, Any]],
    window_duration: float
) -> Tuple[float, float, Optional[str]]:
    """
    Calculates viral hook score and speech density score for a candidate window.
    
    Returns:
        tuple: (hook_score, density_score, matched_hook_title)
    """
    if not words or window_duration <= 0:
        return 0.0, 0.0, None

    word_count = len(words)
    density = word_count / window_duration  # words per second

    # Ideal speaking density in energetic shorts is 2.2 to 3.8 words/sec
    if 2.2 <= density <= 3.8:
        density_score = 1.0
    elif density < 2.2:
        density_score = max(0.2, density / 2.2)
    else:
        density_score = max(0.4, 1.0 - (density - 3.8) * 0.3)

    full_str = " ".join(w["word"] for w in words).lower()
    first_8s_str = " ".join(
        w["word"] for w in words
        if w.get("start", 0) - words[0].get("start", 0) <= 8.0
    ).lower()

    hook_score = 0.0
    top_hook_phrase = None

    # Check high-impact hooks
    for hook in VIRAL_HOOKS_HIGH:
        if hook in first_8s_str:
            hook_score += 0.65
            if not top_hook_phrase:
                top_hook_phrase = hook
        elif hook in full_str:
            hook_score += 0.35
            if not top_hook_phrase:
                top_hook_phrase = hook

    # Check medium-impact hooks
    for hook in VIRAL_HOOKS_MEDIUM:
        if hook in first_8s_str:
            hook_score += 0.25
        elif hook in full_str:
            hook_score += 0.15

    # Check question or exclamation marks
    if any(p in full_str for p in ["?", "!"]):
        hook_score += 0.15

    hook_score = min(1.0, round(hook_score, 3))
    density_score = min(1.0, round(density_score, 3))

    return hook_score, density_score, top_hook_phrase


def query_ollama_for_viral_ranking(
    candidate_excerpts: List[Dict[str, Any]],
    model_name: str = "llama3.2",
    timeout: float = 2.0,
) -> Optional[List[Dict[str, Any]]]:
    """
    Optional LLM integration with local Ollama service (zero-cost local LLM).
    Returns None gracefully if Ollama is not running.
    """
    try:
        import httpx
        with httpx.Client(timeout=timeout) as client:
            tags_resp = client.get("http://localhost:11434/api/tags")
            if tags_resp.status_code != 200:
                return None

            prompt = (
                "You are an expert video editor. Analyze these short video transcript clips.\n"
                "Return a catchy viral title (max 5 words) and virality score (1-10) for each:\n"
                f"{json.dumps([{'id': c['id'], 'text': c['transcript']} for c in candidate_excerpts])}\n"
                "Strict JSON output format: [{\"id\": ..., \"title\": \"...\", \"virality\": ...}]"
            )

            gen_resp = client.post(
                "http://localhost:11434/api/generate",
                json={
                    "model": model_name,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                },
            )

            if gen_resp.status_code == 200:
                data = gen_resp.json()
                raw_response = data.get("response", "")
                parsed = json.loads(raw_response)
                if isinstance(parsed, list):
                    return parsed
    except Exception as e:
        logger.debug(f"Ollama integration skipped: {e}")
        return None

    return None


def generate_fallback_title(transcript_text: str, hook_phrase: Optional[str] = None) -> str:
    """Generates a punchy short title from text."""
    if hook_phrase:
        title = hook_phrase.title()
        if len(title.split()) < 3 and transcript_text:
            words = transcript_text.split()[:4]
            title = " ".join(words).title()
    else:
        clean_text = re.sub(r'[^\w\s]', '', transcript_text).strip()
        words = clean_text.split()
        if len(words) >= 3:
            title = " ".join(words[:5]).title()
        else:
            title = "Must-Watch Highlight"

    if len(title) > 42:
        title = title[:40].rsplit(" ", 1)[0] + "..."
    return title


def extract_rms_peak_summary(
    rms_arr: Optional[np.ndarray],
    hop_duration: float = 0.5,
    top_n: int = 10,
) -> str:
    """
    Summarizes acoustic energy peaks (shouting, laughing, emotional spikes) with timestamps.
    """
    if rms_arr is None or len(rms_arr) == 0:
        return "No peak data available"

    peak_indices = np.argsort(rms_arr)[::-1]
    selected = []
    min_dist_frames = int(8.0 / hop_duration)  # at least 8 seconds apart
    for idx in peak_indices:
        if rms_arr[idx] < 0.35:
            break
        if not any(abs(idx - prev) < min_dist_frames for prev in selected):
            selected.append(idx)
            if len(selected) >= top_n:
                break

    selected.sort()
    peaks_str = ", ".join(f"[{idx * hop_duration:.1f}s: {int(rms_arr[idx] * 100)}% energy]" for idx in selected)
    return peaks_str if peaks_str else "Uniform audio energy distribution"


def query_external_ai_highlights(
    ai_provider: str,
    api_key: str,
    transcript: Dict[str, Any],
    all_words: List[Dict[str, Any]],
    clip_count: int = 3,
    target_duration: float = 60.0,
    total_audio_duration: float = 0.0,
    rms_arr: Optional[np.ndarray] = None,
) -> Optional[List[Dict[str, Any]]]:
    """
    Routes highlight detection to external AI provider:
    - gemini: Google Gemini (gemini-1.5-flash) via google.generativeai SDK or REST API
    - openai: OpenAI Chat Completion (gpt-4o-mini)
    - anthropic: Anthropic Claude (claude-3-5-haiku-20241022)
    - groq: Groq (llama-3.3-70b-versatile)
    """
    formatted_transcript = []
    segments = transcript.get("segments", [])
    if segments:
        for s in segments:
            start_s = s.get("start", 0.0)
            end_s = s.get("end", 0.0)
            text_s = s.get("text", "").strip()
            if text_s:
                formatted_transcript.append(f"[{start_s:.1f}s - {end_s:.1f}s]: {text_s}")
    elif all_words:
        chunk = []
        c_start = 0.0
        for w in all_words:
            chunk.append(w.get("word", ""))
            if w.get("end", 0.0) - c_start >= 10.0:
                formatted_transcript.append(f"[{c_start:.1f}s - {w.get('end', 0.0):.1f}s]: {' '.join(chunk)}")
                chunk = []
                c_start = w.get("end", 0.0)
        if chunk:
            formatted_transcript.append(f"[{c_start:.1f}s - {all_words[-1].get('end', 0.0):.1f}s]: {' '.join(chunk)}")

    if not formatted_transcript:
        return None

    transcript_summary = "\n".join(formatted_transcript[:250])
    audio_peaks_summary = extract_rms_peak_summary(rms_arr)

    # Exact viral highlight system prompt specified for two-stage virality
    system_instruction = (
        "Analyze this transcript and audio peak data. "
        "Identify the top 3 most viral, high-retention segments (30 to 60 seconds). "
        "Look for storytelling hooks, strong emotional reactions, punchlines, or controversial hot takes. "
        "Return strictly a JSON array of objects containing 'start_time', 'end_time', and 'virality_score'."
    )

    user_prompt = f"""Video Duration: {total_audio_duration:.1f} seconds.
Target Clip Count: {clip_count} clips.
Target Duration per Clip: 30 to 60 seconds (approx {target_duration}s).

Audio RMS Peak Data (loudest reactions, laughs, shouts):
{audio_peaks_summary}

Transcript with Timestamps:
{transcript_summary}

Instructions:
Identify the top {clip_count} most viral, high-retention segments (30 to 60 seconds). Look for storytelling hooks, strong emotional reactions, punchlines, or controversial hot takes.
Return strictly a JSON array of objects containing 'start_time', 'end_time', and 'virality_score'.

Example format:
[
  {{
    "start_time": 14.5,
    "end_time": 58.0,
    "virality_score": 9.7
  }}
]
"""

    raw_response_text = ""
    provider = ai_provider.lower().strip()
    gemini_model = (GEMINI_MODEL or "gemini-3.8-flash").strip()

    try:
        if provider == "gemini":
            # Send API key in "x-goog-api-key" header, never in URL
            headers = {
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            }
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent"
            payload = {
                "contents": [{"parts": [{"text": f"{system_instruction}\n\n{user_prompt}"}]}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}
            }

            gemini_timeout = httpx.Timeout(60.0, connect=10.0, read=60.0, write=10.0, pool=10.0)
            logger.info(
                f"Querying Gemini model '{gemini_model}' with timeout={gemini_timeout} "
                f"(connect=10s, read=60s, write=10s, pool=10s)..."
            )

            with httpx.Client(timeout=gemini_timeout) as client:
                resp = None
                for attempt_idx in (1, 2):
                    attempt_name = "1st attempt" if attempt_idx == 1 else "retry"
                    try:
                        resp = client.post(url, headers=headers, json=payload)
                        break
                    except httpx.TimeoutException as e_timeout:
                        logger.warning(
                            f"Gemini REST call timed out on {attempt_name} "
                            f"(timeout={gemini_timeout}): {e_timeout}"
                        )
                        if attempt_idx == 1:
                            logger.info("Retrying Gemini REST call once with the same request before fallback...")
                            continue
                        else:
                            logger.warning(
                                f"Gemini REST call failed on {attempt_name} due to timeout (timeout={gemini_timeout}). "
                                "Falling back to local heuristics."
                            )
                            return None

                if resp is None:
                    return None

                # 503 handling: "temporarily overloaded", retry up to 3 times with exponential backoff (2s, 5s, 10s)
                if resp.status_code == 503:
                    backoff_delays = [2.0, 5.0, 10.0]
                    for retry_idx, delay_sec in enumerate(backoff_delays, start=1):
                        logger.warning(
                            f"Gemini overloaded (503), retry {retry_idx}/3 in {int(delay_sec)}s..."
                        )
                        time.sleep(delay_sec)
                        try:
                            resp = client.post(url, headers=headers, json=payload)
                            if resp.status_code != 503:
                                break
                        except httpx.TimeoutException as e_503_to:
                            logger.warning(f"Gemini 503 retry {retry_idx}/3 timed out: {e_503_to}")
                            break
                    if resp.status_code == 503:
                        logger.warning(
                            "Gemini remained overloaded (503) after 3 retries. Falling back to local heuristics."
                        )
                        return None

                # On 404, call ListModels, pick a model whose name does NOT contain a deprecated/retired marker in its description, and prefer the newest version number found.
                if resp.status_code == 404:
                    logger.warning(
                        f"Gemini model '{gemini_model}' returned 404. Calling ListModels to discover available models..."
                    )
                    list_url = "https://generativelanguage.googleapis.com/v1beta/models"
                    try:
                        list_resp = client.get(list_url, headers=headers)
                        if list_resp.status_code == 200:
                            models_data = list_resp.json().get("models", [])
                            deprecated_markers = ("deprecat", "retire", "discontinue", "sunset", "legacy", "outdated")
                            candidates: List[Tuple[bool, Tuple[int, ...], str]] = []

                            for m in models_data:
                                m_name = m.get("name", "")
                                methods = m.get("supportedGenerationMethods", [])
                                if "generateContent" not in methods:
                                    continue

                                desc = (m.get("description", "") or "").lower()
                                disp = (m.get("displayName", "") or "").lower()
                                name_lower = m_name.lower()

                                # Exclude models with deprecated/retired marker in description or name
                                if any(marker in desc or marker in disp or marker in name_lower for marker in deprecated_markers):
                                    continue

                                # Parse version numbers e.g. gemini-3.8-flash -> (3, 8)
                                v_match = re.search(r'gemini-?(\d+(?:\.\d+)*)', name_lower)
                                if v_match:
                                    try:
                                        ver_tuple = tuple(int(p) for p in v_match.group(1).split("."))
                                    except ValueError:
                                        ver_tuple = (0,)
                                else:
                                    digits = re.findall(r'\d+', name_lower)
                                    ver_tuple = tuple(int(x) for x in digits) if digits else (0,)

                                is_flash = "flash" in name_lower
                                cleaned_name = m_name.replace("models/", "").strip()
                                candidates.append((is_flash, ver_tuple, cleaned_name))

                            if candidates:
                                # Prioritize flash models, then newest version number found
                                candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
                                fallback_model = candidates[0][2]
                                logger.info(
                                    f"Discovered fallback Gemini model: '{fallback_model}' (version: {candidates[0][1]}). Retrying once..."
                                )
                                gemini_model = fallback_model
                                retry_url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model}:generateContent"
                                try:
                                    resp = client.post(retry_url, headers=headers, json=payload)
                                    if resp.status_code == 503:
                                        backoff_delays = [2.0, 5.0, 10.0]
                                        for retry_idx, delay_sec in enumerate(backoff_delays, start=1):
                                            logger.warning(
                                                f"Gemini overloaded (503), retry {retry_idx}/3 in {int(delay_sec)}s..."
                                            )
                                            time.sleep(delay_sec)
                                            try:
                                                resp = client.post(retry_url, headers=headers, json=payload)
                                                if resp.status_code != 503:
                                                    break
                                            except httpx.TimeoutException:
                                                break
                                except httpx.TimeoutException as e_fallback_timeout:
                                    logger.warning(
                                        f"Gemini fallback model '{gemini_model}' timed out (timeout={gemini_timeout}): {e_fallback_timeout}"
                                    )
                                    return None
                    except Exception as e_list:
                        logger.warning(f"Gemini ListModels fallback failed: {e_list}")

                if resp.status_code == 200:
                    data = resp.json()
                    raw_response_text = data["candidates"][0]["content"]["parts"][0]["text"]
                else:
                    logger.error(f"Gemini REST error {resp.status_code}: {resp.text}")
                    return None

        elif provider == "openai":
            with httpx.Client(timeout=35.0) as client:
                resp = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": "gpt-4o-mini",
                        "messages": [
                            {"role": "system", "content": system_instruction},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": 0.2,
                    }
                )
                if resp.status_code == 200:
                    raw_response_text = resp.json()["choices"][0]["message"]["content"]
                else:
                    logger.error(f"OpenAI error {resp.status_code}: {resp.text}")
                    return None

        elif provider == "anthropic":
            with httpx.Client(timeout=35.0) as client:
                resp = client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": "claude-3-5-haiku-20241022",
                        "max_tokens": 1024,
                        "system": system_instruction,
                        "messages": [{"role": "user", "content": user_prompt}]
                    }
                )
                if resp.status_code == 200:
                    raw_response_text = resp.json()["content"][0]["text"]
                else:
                    logger.error(f"Anthropic error {resp.status_code}: {resp.text}")
                    return None

        elif provider == "groq":
            with httpx.Client(timeout=35.0) as client:
                resp = client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": "llama-3.3-70b-versatile",
                        "messages": [
                            {"role": "system", "content": system_instruction},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": 0.2,
                    }
                )
                if resp.status_code == 200:
                    raw_response_text = resp.json()["choices"][0]["message"]["content"]
                else:
                    logger.error(f"Groq error {resp.status_code}: {resp.text}")
                    return None

        else:
            logger.warning(f"Unknown AI provider requested: {provider}")
            return None

        if not raw_response_text:
            return None

        # Parse JSON output from model response
        match = re.search(r'\[\s*\{.*\}\s*\]', raw_response_text, re.DOTALL)
        if match:
            json_str = match.group(0)
        else:
            json_str = raw_response_text.strip()

        parsed_clips = json.loads(json_str)
        if not isinstance(parsed_clips, list):
            return None

        result_clips: List[Dict[str, Any]] = []
        for i, item in enumerate(parsed_clips):
            raw_start = item.get("start_time") if "start_time" in item else item.get("start")
            raw_end = item.get("end_time") if "end_time" in item else item.get("end")
            raw_score = item.get("virality_score") if "virality_score" in item else item.get("score", 9.0)

            if raw_start is None or raw_end is None:
                continue

            c_start = max(0.0, float(raw_start))
            c_end = min(total_audio_duration or float(raw_end), float(raw_end))
            if c_end <= c_start:
                continue

            # -------------------------------------------------------------
            # Phase 23: Strict Duration Clamping & Fallback Rejection
            # -------------------------------------------------------------
            # 1. If AI returns 0.0 to end of video (fallback failure), discard entirely
            # rather than processing a multi-hour full video "clip".
            if c_start <= 2.0 and (
                (total_audio_duration and total_audio_duration > 90.0 and c_end >= total_audio_duration - 10.0)
                or (c_end - c_start) >= 300.0
            ):
                logger.warning(
                    f"Discarding full-video/fallback highlight from {provider} "
                    f"[{c_start:.1f}s -> {c_end:.1f}s] for stream duration {total_audio_duration:.1f}s."
                )
                continue

            # 2. The Clamp: If (end_time - start_time) > 90 seconds, forcibly override
            # end_time to be start_time + 60.
            if (c_end - c_start) > 90.0:
                logger.warning(
                    f"AI highlight duration exceeded 90s ({c_end - c_start:.1f}s). "
                    f"Clamping end_time to start_time + 60.0s: [{c_start:.1f}s -> {c_start + 60.0:.1f}s]"
                )
                c_end = c_start + 60.0

            # Guard against exceeding total stream length
            if total_audio_duration and c_end > total_audio_duration:
                c_end = total_audio_duration
                if (c_end - c_start) > 90.0:
                    c_start = max(0.0, c_end - 60.0)

            c_dur = round(c_end - c_start, 2)
            if c_dur < 5.0:
                continue
            c_title = item.get("title") or f"Viral Clip #{i + 1}"
            c_score = round(float(raw_score), 1)

            # Slice words in window
            words_in_clip = [
                w for w in all_words
                if w.get("start", 0) >= c_start - 0.5 and w.get("end", 0) <= c_end + 0.5
            ]
            transcript_text = " ".join(w.get("word", "") for w in words_in_clip)
            if not transcript_text and "transcript" in item:
                transcript_text = item["transcript"]

            # Rebase words relative to clip start for ASS subtitle generator
            rebased_words = []
            for w in words_in_clip:
                rebased_words.append({
                    "word": w.get("word", ""),
                    "start": max(0.0, round(w.get("start", 0) - c_start, 2)),
                    "end": max(0.0, round(w.get("end", 0) - c_start, 2)),
                })

            result_clips.append({
                "clip_index": len(result_clips) + 1,
                "start": round(c_start, 2),
                "end": round(c_end, 2),
                "duration": c_dur,
                "score": c_score,
                "title": c_title,
                "transcript": transcript_text,
                "words": rebased_words,
                "source": f"ai_{provider}",
            })

            if len(result_clips) >= clip_count:
                break

        if result_clips:
            result_clips.sort(key=lambda x: x["start"])
            for idx, c in enumerate(result_clips):
                c["clip_index"] = idx + 1
            if provider == "gemini":
                logger.info(f"Gemini model '{gemini_model}' returned {len(result_clips)} viral clips")
            else:
                logger.info(f"{provider.capitalize()} returned {len(result_clips)} viral clips")
            return result_clips

    except Exception as e:
        logger.error(f"Error querying external AI provider {ai_provider}: {e}")
        return None

    return None


def extract_sentence_boundaries(
    transcript: Dict[str, Any],
    all_words: List[Dict[str, Any]],
) -> List[float]:
    """
    Extracts sentence and clause boundary timestamps from Whisper segments and punctuation.
    """
    boundaries = {0.0}

    # 1. Segment start and end boundaries
    for seg in transcript.get("segments", []):
        s_start = seg.get("start")
        s_end = seg.get("end")
        if s_start is not None:
            boundaries.add(round(float(s_start), 2))
        if s_end is not None:
            boundaries.add(round(float(s_end), 2))

    # 2. Punctuation (. ! ? …) boundaries on words
    for i, w in enumerate(all_words):
        word_text = str(w.get("word", "")).strip()
        if word_text.endswith((".", "!", "?", "…")):
            w_end = w.get("end")
            if w_end is not None:
                boundaries.add(round(float(w_end), 2))
            if i + 1 < len(all_words):
                next_start = all_words[i + 1].get("start")
                if next_start is not None:
                    boundaries.add(round(float(next_start), 2))

    return sorted(boundaries)


def snap_to_sentence_boundary(
    target_time: float,
    boundaries: List[float],
    all_words: List[Dict[str, Any]],
    max_delta: float = 2.0,
    is_start: bool = True,
) -> Tuple[float, bool]:
    """
    Snaps target_time to the nearest sentence boundary in the transcript within max_delta (2s),
    guaranteeing clips never start or end mid-sentence or mid-word.
    Returns: (snapped_time, is_sentence_aligned)
    """
    valid_b = [b for b in boundaries if abs(b - target_time) <= max_delta]
    if valid_b:
        best_b = min(valid_b, key=lambda b: abs(b - target_time))
        return best_b, True

    # If no sentence boundary within 2s, snap to word boundary to avoid mid-word truncation
    for w in all_words:
        w_start = float(w.get("start", 0.0))
        w_end = float(w.get("end", 0.0))
        if w_start < target_time < w_end:
            return (w_start if is_start else w_end), False

    return target_time, False


def compute_speech_coverage(
    window_words: List[Dict[str, Any]],
    window_start: float,
    window_end: float,
) -> float:
    """
    Computes ratio of active speech duration to total window duration (0.0 to 1.0).
    """
    w_dur = window_end - window_start
    if w_dur <= 0 or not window_words:
        return 0.0

    intervals = []
    for w in window_words:
        s = max(window_start, float(w.get("start", 0.0)))
        e = min(window_end, float(w.get("end", 0.0)))
        if e > s:
            intervals.append((s, e))

    if not intervals:
        return 0.0

    intervals.sort(key=lambda x: x[0])
    merged = [intervals[0]]
    for s, e in intervals[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))

    speech_dur = sum(e - s for s, e in merged)
    return min(1.0, max(0.0, speech_dur / w_dur))


def is_timestamp_in_silence(t: float, silence_gaps: List[Tuple[float, float]], tolerance: float = 0.15) -> bool:
    """Checks if a timestamp falls within a detected audio silence gap."""
    for s_start, s_end in silence_gaps:
        if (s_start - tolerance) <= t <= (s_end + tolerance):
            return True
    return False


def find_highlights(
    audio_path: str,
    transcript: dict,
    clip_count: int = 3,
    target_duration: float = 60.0,
    use_ollama: bool = True,
    min_duration: Optional[float] = None,
    max_duration: Optional[float] = None,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
    **kwargs,
) -> List[Dict[str, Any]]:
    """
    Main zero-cost highlight detector.
    
    Takes Whisper word timestamps and analyzes audio RMS energy peaks (loudness/cheering)
    combined with transcript density and viral conversational hooks to select the top 30-to-60s chunks.
    
    Args:
        audio_path: Path to extracted 16kHz WAV audio.
        transcript: Dict from Whisper containing 'segments' or 'words'.
        clip_count: Number of viral clips to extract (e.g. 1-10).
        target_duration: Desired duration per clip in seconds (30.0 - 60.0).
        use_ollama: Whether to attempt local Ollama scoring.
        min_duration: Optional minimum duration override.
        max_duration: Optional maximum duration override.
        
    Returns:
        List of clip dictionaries with start, end, score, title, transcript, and word timestamps.
    """
    clip_count = max(1, clip_count)
    target_duration = float(target_duration) if isinstance(target_duration, (int, float)) else 60.0
    if min_duration is None:
        min_duration = max(2.0, min(20.0, target_duration * 0.5))
    else:
        min_duration = float(min_duration)

    if max_duration is None:
        max_duration = min(90.0, target_duration * 1.25)
    else:
        max_duration = float(max_duration)

    # 1. Compute Audio RMS Energy Profile
    rms_arr, total_audio_duration = compute_audio_rms_profile(audio_path)
    logger.info(f"Audio RMS profile computed: {len(rms_arr)} frames over {total_audio_duration:.1f}s")

    # 2. Extract all words with timestamps
    all_words: List[Dict[str, Any]] = []
    if "words" in transcript and isinstance(transcript["words"], list):
        all_words = transcript["words"]
    elif "segments" in transcript and isinstance(transcript["segments"], list):
        for seg in transcript["segments"]:
            if "words" in seg and seg["words"]:
                all_words.extend(seg["words"])
            else:
                # Synthesize word estimate from segment text if words missing
                words_in_seg = seg.get("text", "").strip().split()
                if words_in_seg:
                    w_dur = (seg["end"] - seg["start"]) / max(1, len(words_in_seg))
                    for i, w in enumerate(words_in_seg):
                        all_words.append({
                            "word": w,
                            "start": seg["start"] + i * w_dur,
                            "end": seg["start"] + (i + 1) * w_dur,
                        })

    # 2b. Multi-Provider External AI Routing (Gemini, OpenAI, Anthropic, Groq)
    resolved_provider = ai_provider or kwargs.get("ai_provider") or kwargs.get("aiProvider")
    resolved_api_key = api_key or kwargs.get("api_key") or kwargs.get("apiKey")
    if resolved_provider and resolved_api_key and resolved_provider.lower().strip() not in ("local", "none", ""):
        logger.info(f"Routing highlight extraction to external AI provider: {resolved_provider}")
        ai_clips = query_external_ai_highlights(
            ai_provider=resolved_provider,
            api_key=resolved_api_key,
            transcript=transcript,
            all_words=all_words,
            clip_count=clip_count,
            target_duration=target_duration,
            total_audio_duration=total_audio_duration,
            rms_arr=rms_arr,
        )
        if ai_clips and len(ai_clips) > 0:
            logger.info(f"External AI ({resolved_provider}) successfully returned {len(ai_clips)} clips.")
            return ai_clips
        logger.warning(f"External AI ({resolved_provider}) returned no clips; gracefully falling back to local heuristics.")

    # If transcript is very short or total duration is tiny, wrap whole clip
    if total_audio_duration <= min_duration or len(all_words) < 5:
        logger.info("Video is shorter than minimum clip duration; returning whole video as clip.")
        full_text = transcript.get("full_text", " ".join(w.get("word", "") for w in all_words))
        return [{
            "clip_index": 1,
            "start": 0.0,
            "end": total_audio_duration,
            "duration": total_audio_duration,
            "score": 9.5,
            "title": generate_fallback_title(full_text),
            "transcript": full_text,
            "words": all_words,
        }]

    # 3. Slide rolling candidate windows across video with sentence alignment and quality scoring
    sentence_boundaries = extract_sentence_boundaries(transcript, all_words)
    silence_gaps: List[Tuple[float, float]] = []
    try:
        from pipeline.silence_remover import detect_silence_intervals
        silence_gaps = detect_silence_intervals(audio_path, min_silence_len_ms=800, silence_thresh_db=-36.0)
    except Exception as e_sil:
        logger.debug(f"Could not compute silence gaps for candidate penalty: {e_sil}")

    step_size = max(5.0, target_duration * 0.25)
    candidates: List[Dict[str, Any]] = []
    raw_window_start = 0.0

    while raw_window_start + min_duration <= total_audio_duration:
        raw_window_end = min(total_audio_duration, raw_window_start + target_duration)

        # 1. Snap start and end to nearest sentence boundary in Whisper transcript (within 2s)
        window_start, start_aligned = snap_to_sentence_boundary(
            raw_window_start, sentence_boundaries, all_words, max_delta=2.0, is_start=True
        )
        window_end, end_aligned = snap_to_sentence_boundary(
            raw_window_end, sentence_boundaries, all_words, max_delta=2.0, is_start=False
        )

        window_start = max(0.0, min(total_audio_duration - min_duration, window_start))
        window_end = min(total_audio_duration, max(window_start + min_duration, window_end))
        w_dur = round(window_end - window_start, 2)
        if w_dur < min_duration:
            raw_window_start += step_size
            continue

        # Slice words in window
        window_words = [
            w for w in all_words
            if w.get("start", 0) >= window_start - 0.1 and w.get("end", 0) <= window_end + 0.1
        ]
        window_text = " ".join(w.get("word", "") for w in window_words).lower()

        # 2. Audio energy
        audio_energy = get_audio_energy_for_window(rms_arr, total_audio_duration, window_start, window_end)

        # 3. Hook/payoff keywords scoring (configurable keyword list)
        matched_hook_kws = []
        for kw in HOOK_PAYOFF_KEYWORDS:
            if re.search(r'\b' + re.escape(kw) + r'\b', window_text):
                matched_hook_kws.append(kw)

        hook_score, density_score, top_hook = evaluate_transcript_heuristics(window_words, w_dur)

        # Boost hook score if viral hook/payoff keywords are present
        if matched_hook_kws:
            kw_boost = min(0.40, 0.20 + 0.08 * len(matched_hook_kws))
            hook_score = min(1.0, hook_score + kw_boost)
            if not top_hook:
                top_hook = matched_hook_kws[0]

        # 4. Speech coverage and low speech penalty (>30% of window has no speech)
        speech_cov = compute_speech_coverage(window_words, window_start, window_end)
        no_speech_fraction = 1.0 - speech_cov
        coverage_penalty = 0.0
        if no_speech_fraction > 0.30:
            coverage_penalty = (no_speech_fraction - 0.30) * 1.5

        # 5. Silence gap penalty (starts or ends during detected silence/dead air)
        starts_in_sil = is_timestamp_in_silence(window_start, silence_gaps)
        ends_in_sil = is_timestamp_in_silence(window_end, silence_gaps)
        silence_penalty = 0.0
        if starts_in_sil:
            silence_penalty += 0.20
        if ends_in_sil:
            silence_penalty += 0.20

        # Composite score calculation
        sentence_boost = 0.05 if (start_aligned and end_aligned) else 0.0
        base_score = 0.40 * audio_energy + 0.35 * hook_score + 0.25 * density_score
        composite_score = round(
            max(0.1, min(1.0, base_score + sentence_boost - coverage_penalty - silence_penalty)),
            3
        )

        hook_reason = f"hook keyword: '{matched_hook_kws[0]}'" if matched_hook_kws else (f"hook phrase: '{top_hook}'" if top_hook else "conversational hook")
        coverage_reason = f"{int(round(speech_cov * 100))}% speech coverage"
        align_reason = "sentence-aligned" if (start_aligned and end_aligned) else ("sentence-start" if start_aligned else ("sentence-end" if end_aligned else "word-aligned"))
        reason_str = f"{hook_reason}, {coverage_reason}, {align_reason}"

        transcript_excerpt = " ".join(w.get("word", "") for w in window_words)
        candidates.append({
            "start": round(window_start, 2),
            "end": round(window_end, 2),
            "duration": round(w_dur, 2),
            "audio_energy": audio_energy,
            "hook_score": hook_score,
            "density_score": density_score,
            "speech_coverage": speech_cov,
            "score": composite_score,
            "matched_hook": top_hook or (matched_hook_kws[0] if matched_hook_kws else None),
            "reason": reason_str,
            "transcript": transcript_excerpt,
            "words": window_words,
        })

        raw_window_start += step_size

    if not candidates:
        return []

    # 4. Optional Ollama scoring for top candidates
    if use_ollama:
        top_candidates = sorted(candidates, key=lambda x: x["score"], reverse=True)[:min(6, len(candidates))]
        for i, c in enumerate(top_candidates):
            c["id"] = i

        ollama_results = query_ollama_for_viral_ranking(top_candidates)
        if ollama_results:
            id_map = {item["id"]: item for item in ollama_results if "id" in item}
            for c in top_candidates:
                if c["id"] in id_map:
                    item = id_map[c["id"]]
                    llm_score = float(item.get("virality", 5.0)) / 10.0
                    c["score"] = round(0.7 * c["score"] + 0.3 * llm_score, 3)
                    if item.get("title"):
                        c["custom_title"] = item["title"]

    # 5. Non-Maximum Suppression (NMS) to pick top non-overlapping clips
    candidates.sort(key=lambda x: x["score"], reverse=True)
    selected_clips: List[Dict[str, Any]] = []

    for cand in candidates:
        if len(selected_clips) >= clip_count:
            break

        # Check overlap with already selected clips
        c_start, c_end = cand["start"], cand["end"]
        overlaps = False
        for sel in selected_clips:
            s_start, s_end = sel["start"], sel["end"]
            overlap_duration = max(0.0, min(c_end, s_end) - max(c_start, s_start))
            if overlap_duration > 10.0:  # Allow max 10s overlap
                overlaps = True
                break

        if not overlaps:
            # Rebase words relative to clip start for ASS subtitle generator
            rebased_words = []
            for w in cand["words"]:
                rebased_words.append({
                    "word": w.get("word", ""),
                    "start": max(0.0, round(w.get("start", 0) - c_start, 2)),
                    "end": max(0.0, round(w.get("end", 0) - c_start, 2)),
                })

            title = cand.get("custom_title") or generate_fallback_title(cand["transcript"], cand.get("matched_hook"))
            clip_idx = len(selected_clips) + 1
            scaled_score = round(cand["score"] * 10.0, 1)
            reason = cand.get("reason", "high virality composite score")

            selected_clips.append({
                "clip_index": clip_idx,
                "start": c_start,
                "end": c_end,
                "duration": cand["duration"],
                "score": scaled_score,  # Scale to 1.0 - 10.0
                "title": title,
                "transcript": cand["transcript"],
                "words": rebased_words,
                "reason": reason,
            })

            # Log each selected clip's score and the reason it was picked
            logger.info(f"Selected clip {clip_idx} (score: {scaled_score}): {reason}")

    # Sort selected clips chronologically
    selected_clips.sort(key=lambda x: x["start"])
    for i, c in enumerate(selected_clips):
        c["clip_index"] = i + 1

    logger.info(f"Highlight detector selected {len(selected_clips)} viral moments.")
    return selected_clips


# Alias for compatibility
detect_highlights = find_highlights
