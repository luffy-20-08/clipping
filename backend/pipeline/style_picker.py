"""
Per-clip best-fit choice of layout template and subtitle style.

The user ticks one or more templates / subtitle styles, or "auto". With one pick that pick is
always used. With several (or auto, meaning every content-aware option) each clip is analysed
and the best-scoring pick is used:

  face       talking head (face >= 18% of frame height), small facecam overlay (smaller face),
             or no face; sampled across the clip
  energy     loud punch moments per 10 s of audio
  speech     words per second, average hype of the words, emoji-trigger words
  chat_spike the clip came from a live chat spike (counts as hype)

A small penalty for repeating the previous clip's choice keeps a batch from looking identical
when two options fit about equally well.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("autoshorts.style_picker")

# "auto" for templates = the layouts that adapt to content. Purely decorative layouts (title bar,
# cinematic bars, progress bar) and the two-person podcast stack are only used when ticked.
AUTO_TEMPLATES = ["auto_crop", "blurred_bg", "gameplay_facecam", "pip", "split_screen", "zoom_punch",
                  "reaction_stack", "multi_cam", "squad"]
AUTO_STYLES = [
    "hormozi", "beast_mode", "educational_pill", "dimmed_karaoke", "karaoke_glow", "typewriter",
    "comic_pop", "retro_yellow", "gradient_pop", "emoji_auto", "one_word", "sentence_box",
    "minimalist", "bold_neon", "streamer_phrase",
]
REPEAT_PENALTY = 0.6

_last_choice: Dict[str, Tuple[str, str]] = {}  # job_id -> (template, style) of the previous clip


@dataclass
class ClipFeatures:
    face: str = "none"          # "talking" | "facecam" | "none"
    face_share: float = 0.0     # face height / frame height
    energy: float = 0.0         # loud peaks per 10 s
    wps: float = 0.0            # words per second
    hype: float = 0.0           # mean hype score per word
    emoji_words: int = 0
    words: int = 0
    chat_spike: bool = False
    scene: str = "gameplay"     # gameplay | video | video_call | chatting (pipeline/scene_detector.py)
    scene_label: str = ""
    cams: int = 0               # live webcams in the clip (2+ = call or squad stream)
    notes: List[str] = field(default_factory=list)

    @property
    def hyped(self) -> bool:
        return self.chat_spike or self.hype >= 0.25 or self.energy >= 1.2

    @property
    def calm(self) -> bool:
        return not self.hyped and self.energy < 0.8


def analyze_clip(video_path: str, start: float, duration: float, words: Sequence[Dict[str, Any]],
                 hl: Optional[Dict[str, Any]] = None, facecam_position: Optional[str] = "auto") -> ClipFeatures:
    from pipeline.facecam import locate_facecam
    from pipeline.live_spike_detector import hype_score
    from pipeline.subtitle_generator import EMOJI_KEYWORD_MAP
    from pipeline.template_registry import audio_peaks

    f = ClipFeatures()
    dur = max(1.0, float(duration))
    try:
        fc = locate_facecam(str(video_path), round(float(start), 2), round(dur, 2), facecam_position or "auto")
    except Exception as e:
        logger.debug(f"face analysis failed: {e}")
        fc = None
    if fc:
        f.face_share = fc.face_share
        f.face = fc.kind  # "talking" | "facecam"
    try:
        from pipeline.scene_detector import detect_scene
        sc = detect_scene(str(video_path), round(float(start), 2), round(dur, 2))
        if sc:
            f.scene, f.scene_label, f.cams = sc.kind, f"{sc.label}: {sc.reason}", sc.faces
    except Exception as e:
        logger.debug(f"scene detection failed: {e}")
    try:
        f.energy = len(audio_peaks(video_path, start, dur, max_peaks=20)) / (dur / 10.0)
    except Exception:
        f.energy = 0.0
    texts = [str(w.get("word", "")) for w in words]
    f.words = len(texts)
    f.wps = f.words / dur
    if texts:
        f.hype = sum(hype_score(t) for t in texts) / len(texts)
        f.emoji_words = sum(1 for t in texts if re.sub(r"[^\w]", "", t.lower()) in EMOJI_KEYWORD_MAP)
    f.chat_spike = bool(hl and hl.get("source") == "chat_reaction")
    return f


def _template_score(t: str, f: ClipFeatures) -> float:
    talking, facecam, none = f.face == "talking", f.face == "facecam", f.face == "none"
    video, call = f.scene == "video", f.scene == "video_call"
    squad = f.cams >= 2 and not call   # several cams over a game / video: show every cam + the content
    one_cam_only = f.cams >= 2         # single-facecam layouts would hide people
    # What is on screen first: a call wants every webcam, a watched video wants to be shown whole.
    scene_bonus = {
        "multi_cam":        4.5 * call - 1.0 * (not call),
        "squad":            5.0 * squad - 1.5 * (not squad),
        "reaction_stack":   3.4 * (video and facecam) + 2.4 * (video and none) - 1.0 * (not video) - 2.5 * one_cam_only,
        "gameplay_facecam": -1.8 * (video or call) - 2.5 * one_cam_only,
        "split_screen":     -1.8 * (video or call) - 2.5 * one_cam_only,
        "pip":              -1.2 * (video or call) - 2.5 * one_cam_only,
        "blurred_bg":       -0.8 * video,
        "auto_crop":        -2.0 * call,
        "speaker_tracking": -2.0 * call,
    }.get(t, 0.0)
    s = {
        "auto_crop":        1.0 + 2.5 * talking + 0.3 * facecam - 2.0 * none,
        "speaker_tracking": 0.9 + 2.4 * talking + 0.2 * facecam - 2.0 * none,
        "blurred_bg":       1.2 + 1.8 * none - 0.4 * talking,
        "gameplay_facecam": 0.5 + 2.6 * facecam - 1.5 * talking - 3.0 * none + 0.2 * f.calm,
        "pip":              0.5 + 2.4 * facecam + 0.4 * (facecam and f.face_share < 0.09) - 1.0 * talking - 1.0 * none + 0.3 * f.hyped,
        "split_screen":     0.5 + 2.3 * facecam - 1.0 * talking - 3.0 * none,
        "zoom_punch":       0.6 + 1.6 * (f.energy >= 1.2) + 0.6 * f.hyped + 0.4 * talking - 0.5 * none,
        "stacked_podcast":  0.3 + 0.3 * talking,
        "top_title_bar":    0.9 + 0.2 * f.calm,
        "cinematic_bars":   0.7 + 0.3 * f.calm,
        "progress_bar":     0.9 + 0.3 * talking,
        "reaction_stack":   0.4,
        "multi_cam":        0.2,
        "squad":            0.2,
    }
    return s.get(t, 0.5) + scene_bonus


def _style_score(st: str, f: ClipFeatures) -> float:
    if f.words == 0:  # nothing is said: captions do not matter, keep the versatile default first
        return {"hormozi": 1.0}.get(st, 0.5)
    gaming = f.face == "facecam"
    fast, slow = f.wps >= 3.2, f.wps <= 2.2
    s = {
        "hormozi":          2.0 + 0.5 * f.hyped,
        "beast_mode":       1.0 + 1.5 * f.hyped + 0.3 * gaming,
        "comic_pop":        0.9 + 1.2 * f.hyped,
        "one_word":         0.8 + 1.5 * (slow and f.hyped) - 1.0 * fast,
        "emoji_auto":       0.5 + 2.5 * (f.emoji_words >= 2) + 0.5 * f.hyped,
        "bold_neon":        0.7 + 1.8 * gaming + 0.3 * f.hyped,
        "karaoke_glow":     0.7 + 1.2 * gaming + 0.4 * (f.energy >= 1.2),
        "gradient_pop":     0.9 + 0.8 * f.hyped,
        "retro_yellow":     1.0 + 0.4 * gaming,
        "educational_pill": 0.7 + 1.8 * (f.calm and f.face == "talking"),
        "sentence_box":     0.6 + 1.6 * (f.calm and fast),
        "minimalist":       0.8 + 1.4 * f.calm,
        "dimmed_karaoke":   0.8 + 1.0 * (f.calm and f.face == "talking"),
        "typewriter":       0.5 + 0.6 * f.calm,
        # the gaming-reel look: a streamer with a facecam over gameplay, talking in phrases
        "streamer_phrase":  0.9 + 1.9 * (gaming and f.scene == "gameplay") + 0.3 * (not fast),
    }
    return s.get(st, 0.5)


def expand_pool(pool: Optional[Sequence[str]], fallback: str, auto_set: List[str], known: Sequence[str]) -> List[str]:
    """['auto'] / empty -> the auto set; otherwise the known ids in the user's order."""
    picks = [p for p in (pool or []) if p]
    if not picks:
        picks = [fallback] if fallback else ["auto"]
    if "auto" in picks:
        return list(auto_set)
    return [p for p in dict.fromkeys(picks) if p in known] or list(auto_set)


def needs_analysis(templates: List[str], styles: List[str]) -> bool:
    return len(templates) > 1 or len(styles) > 1


def choose(job_id: str, templates: List[str], styles: List[str], f: Optional[ClipFeatures]) -> Tuple[str, str, str]:
    """Returns (template, style, reason) for one clip."""
    last_t, last_s = _last_choice.get(job_id, ("", ""))

    def best(pool, scorer, last):
        if len(pool) == 1 or f is None:
            return pool[0]
        scored = [(scorer(p, f) - (REPEAT_PENALTY if p == last else 0.0), -i, p) for i, p in enumerate(pool)]
        return max(scored)[2]

    t = best(templates, _template_score, last_t)
    s = best(styles, _style_score, last_s)
    _last_choice[job_id] = (t, s)
    reason = ""
    if f is not None:
        bits = [f.scene_label or f.scene, {"talking": "talking head", "facecam": "facecam overlay", "none": "no face"}[f.face]]
        if f.hyped:
            bits.append("hype moment")
        elif f.calm:
            bits.append("calm")
        if f.words:
            bits.append(f"{f.wps:.1f} words/s")
        reason = ", ".join(bits)
    logger.info(f"Style pick for {job_id}: template={t} (of {len(templates)}), subtitles={s} (of {len(styles)})"
                + (f" [{reason}]" if reason else ""))
    return t, s, reason
