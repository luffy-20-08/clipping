"""
Template Registry for AutoShorts Video Engine.

Provides a registry of 9:16 vertical video templates:
- auto_crop: Full Screen Auto-Crop with face tracking fallback
- blurred_bg: 16:9 center video floating on aesthetic 9:16 blurred background
- split_screen: 50/50 vertical split
- stacked_podcast: Dual-speaker vertical stack (top & bottom speakers)
- gameplay_facecam: Gameplay on top (60%), facecam on bottom (40%)
- pip: Picture-in-Picture with rounded corner facecam
- zoom_punch: Dynamic rhythmic punch-in zoom on high-energy reaction moments
- speaker_tracking: Active face panning following the speaker
- top_title_bar: Centered video with hook headline on top and CTA banner on bottom
- cinematic_bars: 21:9 anamorphic letterbox centered in 9:16 frame
- progress_bar: Animated progress bar overlay filling across the duration
"""

import os
import re
import logging
from pathlib import Path
from typing import Dict, Any, Callable, Optional, Tuple

from pipeline.face_tracker import face_tracker

logger = logging.getLogger("autoshorts.template_registry")


def escape_filter_path(path_str: str) -> str:
    """Escapes path string for safe usage inside FFmpeg filter complex."""
    posix_path = Path(path_str).resolve().as_posix()
    # Normalize colons: remove existing \: before escaping to prevent double-escaping
    clean = posix_path.replace(r"\:", ":")
    return clean.replace(":", r"\:")


def escape_drawtext(text: str) -> str:
    """
    Escapes text string for safe usage inside FFmpeg drawtext filter option (text='...').
    Follows FFmpeg filter escaping rules:
    - Backslashes are escaped
    - Colons and commas are backslash-escaped (filter option & filterchain separators)
    - Semicolons and brackets are backslash-escaped
    - Single quotes inside single-quoted text='...' are escaped as '\\''' (end quote, escaped quote, resume quote)
    """
    clean = (text or "").replace("\\", r"\\\\")
    clean = clean.replace(":", r"\:")
    clean = clean.replace(",", r"\,")
    clean = clean.replace(";", r"\;")
    clean = clean.replace("[", r"\[")
    clean = clean.replace("]", r"\]")
    clean = clean.replace("'", r"'\''")
    return clean.strip()


def drawtext_text(text: str) -> str:
    """
    The drawtext option for `text`: textfile='...' pointing at a small UTF-8 file. Text written
    straight into text='...' goes through two layers of FFmpeg quoting (filtergraph, then filter
    options), and an apostrophe ("I'M") ended the quote early, so the rest of the filter options
    were drawn on the video as text. A file can hold any character.
    """
    import hashlib
    from core.config import STORAGE_DIR
    folder = STORAGE_DIR / "drawtext"
    folder.mkdir(parents=True, exist_ok=True)
    data = " ".join((text or "").split())
    f = folder / (hashlib.sha1(data.encode("utf-8")).hexdigest()[:20] + ".txt")
    if not f.exists():
        f.write_text(data, encoding="utf-8")
    return f"textfile='{escape_filter_path(str(f))}'"


def get_system_fontfile(custom_font_path: Optional[str] = None) -> str:
    """Escaped font file for drawtext: the custom font (file path or installed family name) or a bold default."""
    from pipeline.fonts import resolve_font
    resolved = resolve_font(custom_font_path)
    if resolved:
        return escape_filter_path(str(resolved[0]))
    win_fonts = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
    ]
    for wf in win_fonts:
        if Path(wf).exists():
            return escape_filter_path(wf)
    return ""


def _even(v: float) -> int:
    return max(2, int(v) // 2 * 2)


def facecam_crop(
    video_path: Optional[str],
    start_time: float,
    duration: float,
    aspect: float,
    position: Optional[str] = "auto",
    zoom_face: bool = False,
) -> Optional[str]:
    """
    FFmpeg crop (source pixels) of the given aspect (w/h) showing the streamer's facecam: kept
    inside the detected facecam overlay so no gameplay bleeds in. None when the clip has no real
    webcam face (see pipeline/facecam.py). position = Facecam Location setting (auto / a corner).
    """
    if not video_path or not Path(video_path).exists():
        return None
    from pipeline.facecam import crop_for, locate_facecam
    try:
        fc = locate_facecam(str(video_path), round(float(start_time), 2), round(float(duration), 2), position or "auto")
    except Exception as e:
        logger.warning(f"Facecam locate failed: {e}")
        return None
    if not fc:
        return None
    return crop_for(fc, aspect, zoom_face=True) if zoom_face else crop_for(fc, aspect)


def gameplay_panel_crop(video_path: Optional[str], start_time: float, duration: float, aspect: float,
                        position: Optional[str] = "auto") -> str:
    """Gameplay crop for facecam layouts: centred, but kept clear of the facecam overlay."""
    from pipeline.facecam import gameplay_crop, locate_facecam
    fc = None
    if video_path and Path(video_path).exists():
        try:
            fc = locate_facecam(str(video_path), round(float(start_time), 2), round(float(duration), 2), position or "auto")
        except Exception:
            fc = None
    return gameplay_crop(fc, aspect) or center_crop(aspect)


def cam_scale(cam_crop: str, out_w: int, out_h: int) -> str:
    """
    Crop + scale for a facecam panel. Streamers' webcams are often tiny in the stream (IShowSpeed:
    about 200x180 source pixels blown up ~5x to 1080x960), which looked blocky and soft. When the
    panel is enlarged more than 2x, the small image is cleaned first (deblock + non-local-means
    denoise remove the compression blocks; cheap at this size), scaled with spline, then sharpened
    with contrast-adaptive sharpening.
    """
    try:
        ch = float(cam_crop.split("=", 1)[1].split(":")[1])
    except (IndexError, ValueError):
        ch = out_h
    if out_h / max(ch, 1.0) <= 2.0:
        return f"{cam_crop},scale={out_w}:{out_h}:flags=lanczos"
    return (f"{cam_crop},deblock=filter=strong:block=8,nlmeans=s=2.5:p=5:r=11,"
            f"scale={out_w}:{out_h}:flags=spline,cas=0.75,eq=contrast=1.04:saturation=1.06")


def center_crop(aspect: float) -> str:
    """Largest centred crop of the given aspect (w/h)."""
    return (f"crop='min(iw\\,ih*{aspect:.5f})':'min(ih\\,iw/{aspect:.5f})':"
            f"'(iw-min(iw\\,ih*{aspect:.5f}))/2':'(ih-min(ih\\,iw/{aspect:.5f}))/2'")


def audio_peaks(video_path: Optional[str], start_time: float, duration: float, max_peaks: int = 6) -> list:
    """Times (s, relative to clip start) of the loudest moments, at least 1.5 s apart."""
    import subprocess
    import numpy as np
    if not video_path or not Path(video_path).exists():
        return []
    try:
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{start_time:.3f}", "-t", f"{duration:.3f}", "-i", str(video_path),
             "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
            capture_output=True, timeout=60).stdout
    except Exception:
        return []
    a = np.frombuffer(raw, np.int16).astype(np.float32)
    hop = 400  # 50 ms at 8 kHz
    if len(a) < hop * 10:
        return []
    frames = a[: len(a) // hop * hop].reshape(-1, hop)
    power = (frames ** 2).mean(axis=1)
    rms = np.sqrt(np.convolve(power, np.ones(4) / 4, mode="same"))  # 200 ms smoothing
    thresh = max(np.median(rms) * 1.8, rms.mean() + 1.0 * rms.std())
    order = np.argsort(rms)[::-1]
    peaks: list = []
    for i in order:
        if rms[i] < thresh or len(peaks) >= max_peaks:
            break
        t = i * hop / 8000.0
        if 0.3 < t < duration - 0.3 and all(abs(t - p) >= 1.5 for p in peaks):
            peaks.append(round(float(t), 2))
    return sorted(peaks)


# ==============================================================================
# Filtergraph Builders (All guaranteed to output strictly 1080x1920 [outv])
# ==============================================================================

def build_smart_auto(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Smart Auto (Default):
    Analyzes clip: uses auto_crop with subject tracking if faces are found in >40% of samples
    and upscale <= 1.5x. Otherwise (gameplay, trailers, b-roll, or low resolution), uses blurred_bg.
    Never uses a plain center crop.
    """
    return build_auto_crop(
        video_path=video_path,
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
        **kwargs,
    )


def build_auto_crop(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Full Screen Auto-Crop (9:16) with subject tracking.
    Never uses a plain center crop: if face tracking returns None (faces <=40%, upscale >1.5x, or no face),
    falls back cleanly to build_blurred_bg.
    """
    crop_filter: Optional[str] = None
    if enable_face_tracking and video_path and Path(video_path).exists():
        try:
            crop_filter = face_tracker.generate_dynamic_crop_expression(
                video_path=video_path,
                start_time=start_time,
                duration=duration,
            )
        except Exception as e:
            logger.warning(f"Face tracking error ({e}); falling back to blurred_bg.")
            crop_filter = None

    if not crop_filter:
        logger.info("Auto-crop subject tracking unavailable; falling back to blurred_bg (never center crop).")
        return build_blurred_bg(video_path=video_path, start_time=start_time, duration=duration, **kwargs)

    return f"[0:v]{crop_filter},scale=1080:1920:flags=lanczos,setsar=1[vbase]"


def build_blurred_bg(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    **kwargs,
) -> str:
    """16:9 central video floating over 1080x1920 blurred background (Lanczos scaled, SAR 1:1, boxblur 20, brightness -0.1)."""
    return (
        "[0:v]split=2[bg_raw][fg_raw];"
        "[bg_raw]scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,boxblur=20:5,eq=brightness=-0.1[bg_blur];"
        "[fg_raw]scale=1080:-2:flags=lanczos[fg_scaled];"
        "[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2,setsar=1[vbase]"
    )


def build_split_screen(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    **kwargs,
) -> str:
    """
    50/50 split: the streamer's facecam on top, the gameplay/screen below (each 1080x960).
    Without a detectable face there is nothing to split, so it falls back to blurred_bg.
    """
    aspect = 1080 / 960
    reel = bool(kwargs.get("reel_format"))
    cam = facecam_crop(video_path, start_time, duration, aspect, kwargs.get("facecam_position"), zoom_face=reel)
    if not cam:
        if reel:   # the reel format never uses a blurred background
            logger.info("Split screen (reel): no facecam found; full-screen crop instead.")
            return build_auto_crop(video_path=video_path, start_time=start_time, duration=duration, **kwargs)
        logger.info("Split screen: no facecam found; falling back to blurred_bg.")
        return build_blurred_bg(video_path=video_path, start_time=start_time, duration=duration)
    if reel:
        # Reel: the middle 72 % of the picture, centred on the action. Stream overlays (chat,
        # alerts, the facecam frame) and the game's own subtitles sit at the edges and corners.
        game = f"crop='ih*0.72*{aspect:.5f}':'ih*0.72':'(iw-ow)/2':'(ih-oh)/2'"
        return (
            "[0:v]split=2[s_cam][s_game];"
            f"[s_cam]{cam_scale(cam, 1080, 960)}[top];"
            f"[s_game]{game},scale=1080:960:flags=lanczos[bottom];"
            "[top][bottom]vstack=inputs=2,setsar=1[vbase]"
        )
    return (
        "[0:v]split=2[s_cam][s_game];"
        f"[s_cam]{cam_scale(cam, 1080, 960)}[top];"
        f"[s_game]{gameplay_panel_crop(video_path, start_time, duration, aspect, kwargs.get('facecam_position'))},scale=1080:960:flags=lanczos[bottom];"
        "[top][bottom]vstack=inputs=2,setsar=1[vbase]"
    )


def build_stacked_podcast(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    **kwargs,
) -> str:
    """
    Stacked Podcast: Two speakers split horizontally and stacked vertically (Lanczos scaled).
    Top speaker: Left half of video.
    Bottom speaker: Right half of video.
    """
    return (
        "[0:v]crop=iw/2:ih:0:0,scale=1080:960:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:960[spk1];"
        "[0:v]crop=iw/2:ih:iw/2:0,scale=1080:960:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:960[spk2];"
        "[spk1][spk2]vstack=inputs=2,setsar=1[vbase]"
    )


def build_gameplay_facecam(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    facecam_ratio: float = 0.40,
    **kwargs,
) -> str:
    """
    Facecam + Gameplay: the streamer's facecam on TOP, gameplay BELOW.
    facecam_ratio (Facecam Height Ratio setting, 0.2-0.6, default 0.40) is the facecam's share of
    the height, so the default is facecam 40% / gameplay 60%.
    Without a real webcam face in the clip it falls back to blurred_bg.
    """
    ratio = min(0.6, max(0.2, float(facecam_ratio or 0.40)))
    cam_h = _even(1920 * ratio)
    game_h = 1920 - cam_h
    cam = facecam_crop(video_path, start_time, duration, 1080 / cam_h, kwargs.get("facecam_position"))
    if not cam:
        logger.info("Facecam + Gameplay: no facecam found; falling back to blurred_bg.")
        return build_blurred_bg(video_path=video_path, start_time=start_time, duration=duration)
    return (
        "[0:v]split=2[g_cam][g_game];"
        f"[g_cam]{cam_scale(cam, 1080, cam_h)}[cam];"
        f"[g_game]{gameplay_panel_crop(video_path, start_time, duration, 1080 / game_h, kwargs.get('facecam_position'))},scale=1080:{game_h}:flags=lanczos[game];"
        "[cam][game]vstack=inputs=2,setsar=1[vbase]"
    )


def build_pip(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    pip_corner: str = "bottom_right",
    **kwargs,
) -> str:
    """
    Picture-in-Picture: Full-screen gameplay (9:16) with small rounded facecam in corner (Lanczos scaled).
    Corners supported: bottom_right, bottom_left, top_right, top_left.
    """
    corners = {
        # Bottom badges sit below the subtitle line (subtitles are ~576 px above the bottom).
        "bottom_right": "W-w-36:H-h-60",
        "bottom_left": "36:H-h-60",
        "top_right": "W-w-36:120",
        "top_left": "36:120",
    }
    overlay_pos = corners.get((pip_corner or "bottom_right").lower().strip(), corners["bottom_right"])

    background = f"{center_crop(9 / 16)},scale=1080:1920:flags=lanczos"
    cam = facecam_crop(video_path, start_time, duration, 1.0, kwargs.get("facecam_position"))
    if not cam:
        logger.info("PiP: no facecam found; rendering full-screen gameplay without a badge.")
        return f"[0:v]{background},setsar=1[vbase]"
    # Facecam badge: square crop around the face with a 6 px white frame.
    return (
        "[0:v]split=2[p_bg][p_cam];"
        f"[p_bg]{background}[bg];"
        f"[p_cam]{cam},scale=348:348:flags=lanczos,pad=360:360:6:6:color=white[cam];"
        f"[bg][cam]overlay={overlay_pos},setsar=1[vbase]"
    )


def build_zoom_punch(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    **kwargs,
) -> str:
    """
    Zoom Punch-In: 9:16 crop (following the face when there is one) that snaps in ~20% on the
    loudest moments of the clip's audio and eases back out.
    fps=30 must come before zoompan: zoompan emits one frame per input frame, so a 60 fps
    source would otherwise come out twice as long.
    """
    base_crop = None
    if video_path and Path(video_path).exists():
        try:
            base_crop = face_tracker.generate_dynamic_crop_expression(
                video_path=video_path, start_time=start_time, duration=duration)
        except Exception:
            base_crop = None
    base_crop = base_crop or center_crop(9 / 16)

    peaks = audio_peaks(video_path, start_time, duration)
    if not peaks:  # no clear loud moments: punch on a steady beat instead of doing nothing
        peaks = [round(t, 2) for t in [1.0 + 3.0 * i for i in range(int(max(1.0, duration) // 3.0) + 1)] if t < duration - 0.3]
    logger.info(f"Zoom punch-in at {peaks}")
    # Each punch: snap in over 0.12 s, ease back out over 0.7 s.
    bumps = "+".join(
        f"if(between(it\\,{p - 0.12:.2f}\\,{p:.2f})\\,(it-{p - 0.12:.2f})/0.12\\,"
        f"if(between(it\\,{p:.2f}\\,{p + 0.7:.2f})\\,1-(it-{p:.2f})/0.7\\,0))"
        for p in peaks
    ) or "0"
    zoom = f"1+0.2*min(1\\,{bumps})"
    return (
        f"[0:v]{base_crop},scale=1080:1920:flags=lanczos,fps=30,"
        f"zoompan=z={zoom}:x=iw/2-(iw/zoom/2):y=ih/2-(ih/zoom/2):d=1:s=1080x1920:fps=30,"
        "setsar=1[vbase]"
    )


def build_speaker_tracking(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Speaker Tracking: Smooth horizontal panning following active speaker face.
    """
    return build_auto_crop(
        video_path=video_path,
        start_time=start_time,
        duration=duration,
        enable_face_tracking=True,
        **kwargs,
    )


def build_top_title_bar(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    hook_title: str = "WAIT FOR THE END...",
    cta_text: str = "FOLLOW FOR MORE",
    custom_font_path: Optional[str] = None,
    **kwargs,
) -> str:
    """
    Top Title Bar: Hook title header on top, centered video frame, and CTA banner on bottom.
    Places fontfile first in drawtext to guarantee proper font loading on Windows without fontconfig fallback.
    """
    clean_hook = escape_drawtext(hook_title or "WAIT FOR THE END...")
    clean_cta = escape_drawtext(cta_text or "FOLLOW FOR MORE")
    sys_font = get_system_fontfile(custom_font_path)
    font_prefix = f"fontfile='{sys_font}':" if sys_font else ""
    dur_val = max(1.0, float(duration))

    return (
        # 1. Base dark background 1080x1920
        f"color=c=0x0B0F19:s=1080x1920:d={dur_val:.2f}[canvas];"
        # 2. Scaled centered video 1080x1200
        "[0:v]scale=1080:1200:force_original_aspect_ratio=decrease:flags=lanczos,pad=1080:1200:(1080-iw)/2:(1200-ih)/2:color=black[midvid];"
        "[canvas][midvid]overlay=0:360:shortest=1[comp];"
        # 3. Top Hook Title text (fontfile prefix applied consistently with expansion=none)
        f"[comp]drawtext={font_prefix}expansion=none:{drawtext_text(hook_title or 'WAIT FOR THE END...')}:fontcolor=white:fontsize=52:"
        "x=(w-text_w)/2:y=180[topt];"
        # 4. Bottom CTA banner text (fontfile prefix applied consistently with expansion=none)
        f"[topt]drawtext={font_prefix}expansion=none:{drawtext_text(cta_text or 'FOLLOW FOR MORE')}:fontcolor=0xFCD34D:fontsize=40:"
        "x=(w-text_w)/2:y=h-190,setsar=1[vbase]"
    )


def build_reaction(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    facecam_ratio: float = 0.40,
    **kwargs,
) -> str:
    """
    Reaction: the streamer's facecam on top (Facecam Height share, default 40%) and the video they
    are watching below, cut out exactly (browser window or full screen, from scene_detector) and
    FITTED whole over a blurred fill, so nothing of the watched video is cropped away.
    Without a facecam the watched video fills the frame (fitted, blurred fill).
    """
    from pipeline.scene_detector import detect_scene
    scene = None
    if video_path and Path(video_path).exists():
        try:
            scene = detect_scene(str(video_path), round(float(start_time), 2), round(float(duration), 2))
        except Exception as e:
            logger.warning(f"Scene detection failed: {e}")
    if scene:
        x, y, w, h = scene.content_rect
        content = f"crop={w}:{h}:{x}:{y}"
    else:
        content = "null"

    ratio = min(0.6, max(0.2, float(facecam_ratio or 0.40)))
    cam = facecam_crop(video_path, start_time, duration, 1080 / _even(1920 * ratio), kwargs.get("facecam_position"))
    if not cam:
        return (
            f"[0:v]{content},split=2[r_bg][r_fg];"
            "[r_bg]scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,boxblur=20:5,eq=brightness=-0.15[r_blur];"
            "[r_fg]scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos[r_fit];"
            "[r_blur][r_fit]overlay=(W-w)/2:(H-h)/2,setsar=1[vbase]"
        )
    cam_h = _even(1920 * ratio)
    vid_h = 1920 - cam_h
    return (
        "[0:v]split=3[r_cam][r_bg][r_fg];"
        f"[r_cam]{cam},scale=1080:{cam_h}:flags=lanczos[top];"
        f"[r_bg]{content},scale=1080:{vid_h}:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:{vid_h},"
        "boxblur=20:5,eq=brightness=-0.15[r_blur];"
        f"[r_fg]{content},scale=1080:{vid_h}:force_original_aspect_ratio=decrease:flags=lanczos[r_fit];"
        "[r_blur][r_fit]overlay=(W-w)/2:(H-h)/2[bottom];"
        "[top][bottom]vstack=inputs=2,setsar=1[vbase]"
    )


# Rows of cams (cells per row) so every person stays visible and reasonably large.
CALL_ROWS = {2: [1, 1], 3: [1, 1, 1], 4: [2, 2], 5: [2, 2, 1], 6: [2, 2, 2]}   # full 9:16 screen
SQUAD_ROWS = {2: [2], 3: [3], 4: [2, 2], 5: [3, 2], 6: [3, 3]}                 # cam band above content


def _reading_order(cams):
    vh = cams[0].vh
    return sorted(cams, key=lambda c: (round((c.rect[1] + c.rect[3] / 2) / (vh / 3)), c.rect[0]))


def _cam_grid(cams, rows, width: int, height: int, prefix: str, src: str,
              border_colors: Optional[list] = None) -> Tuple[str, str]:
    """
    Filter chain putting each cam into a grid cell (rows = cells per row) of width x height,
    each cropped around its person inside their own camera region. Returns (chain, out_label).
    """
    from pipeline.facecam import crop_for
    n = sum(rows)
    parts = [f"{src}split={n}" + "".join(f"[{prefix}i{k}]" for k in range(n)) + ";"]
    row_h = [_even(height / len(rows))] * (len(rows) - 1)
    row_h.append(height - sum(row_h))
    k = 0
    row_labels = []
    for r, (count, rh) in enumerate(zip(rows, row_h)):
        cell_w = [_even(width / count)] * (count - 1)
        cell_w.append(width - sum(cell_w))
        cells = []
        for cw in cell_w:
            # Border in this person's caption colour, so viewers can tell who says what.
            frame = (f",drawbox=x=0:y=0:w=iw:h=ih:color=0x{border_colors[k % len(border_colors)].lstrip('#')}:t=8"
                     if border_colors else "")
            parts.append(f"[{prefix}i{k}]{crop_for(cams[k], cw / rh)},scale={cw}:{rh}:flags=lanczos{frame}[{prefix}c{k}];")
            cells.append(f"[{prefix}c{k}]")
            k += 1
        if count == 1:
            row_labels.append(cells[0])
        else:
            parts.append("".join(cells) + f"hstack=inputs={count}[{prefix}r{r}];")
            row_labels.append(f"[{prefix}r{r}]")
    out = f"[{prefix}grid]"
    if len(row_labels) == 1:
        parts.append(f"{row_labels[0]}null{out};")
    else:
        parts.append("".join(row_labels) + f"vstack=inputs={len(row_labels)}{out};")
    return "".join(parts), out


def build_multi_cam(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Video Call: every person on camera (Discord / Zoom / OME.TV, 2-6 people) gets a cell: 2-3 people
    stacked full width, 4-6 in a 2-column grid. Each cell shows that person's own panel.
    With fewer than two webcams it falls back to the face-tracking crop.
    """
    from pipeline.facecam import locate_cams
    cams = []
    if video_path and Path(video_path).exists():
        try:
            cams = list(locate_cams(str(video_path), round(float(start_time), 2), round(float(duration), 2), call=True))
        except Exception as e:
            logger.warning(f"Video call panel detection failed: {e}")
    if len(cams) < 2:
        logger.info("Video Call: fewer than two webcams; using the face-tracking crop.")
        return build_auto_crop(video_path=video_path, start_time=start_time, duration=duration,
                               enable_face_tracking=enable_face_tracking)
    cams = _reading_order(cams[:6])
    chain, out = _cam_grid(cams, CALL_ROWS[len(cams)], 1080, 1920, "mc", "[0:v]", kwargs.get("speaker_colors"))
    return chain + f"{out}setsar=1[vbase]"


def build_squad(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    **kwargs,
) -> str:
    """
    Squad Cams: 2-6 webcams over a game or a video they watch together. All cams in a grid on top,
    the content below: a watched video is fitted whole (blurred fill), gameplay fills its panel.
    The cam band grows with the number of people (40% for 2-3, 45% for 4, 50% for 5-6).
    """
    from pipeline.facecam import locate_cams
    from pipeline.scene_detector import detect_scene
    cams, scene = [], None
    if video_path and Path(video_path).exists():
        try:
            scene = detect_scene(str(video_path), round(float(start_time), 2), round(float(duration), 2))
            cams = list(locate_cams(str(video_path), round(float(start_time), 2), round(float(duration), 2),
                                    call=bool(scene and scene.kind == "video_call")))
        except Exception as e:
            logger.warning(f"Squad cam detection failed: {e}")
    if len(cams) < 2:
        logger.info("Squad Cams: fewer than two webcams; using the single-facecam layout.")
        if scene and scene.kind == "video":
            return build_reaction(video_path=video_path, start_time=start_time, duration=duration, **kwargs)
        return build_gameplay_facecam(video_path=video_path, start_time=start_time, duration=duration, **kwargs)
    cams = _reading_order(cams[:6])
    n = len(cams)
    band_h = _even(1920 * (0.40 if n <= 3 else 0.45 if n == 4 else 0.50))
    content_h = 1920 - band_h
    x, y, w, h = scene.content_rect if scene else (0, 0, cams[0].vw, cams[0].vh)
    content = f"crop={w}:{h}:{x}:{y}"
    chain, grid = _cam_grid(cams, SQUAD_ROWS[n], 1080, band_h, "sq", "[sq_cams]", kwargs.get("speaker_colors"))
    if scene and scene.kind == "video":   # show the watched video whole
        below = (
            f"[sq_bg]{content},scale=1080:{content_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop=1080:{content_h},boxblur=20:5,eq=brightness=-0.15[sq_blur];"
            f"[sq_fg]{content},scale=1080:{content_h}:force_original_aspect_ratio=decrease:flags=lanczos[sq_fit];"
            "[sq_blur][sq_fit]overlay=(W-w)/2:(H-h)/2[sq_content];"
        )
        head = "[0:v]split=3[sq_cams][sq_bg][sq_fg];"
    else:                                 # gameplay fills its panel
        below = f"[sq_bg]{content},{center_crop(1080 / content_h)},scale=1080:{content_h}:flags=lanczos[sq_content];"
        head = "[0:v]split=2[sq_cams][sq_bg];"
    return head + chain + below + f"{grid}[sq_content]vstack=inputs=2,setsar=1[vbase]"


def build_cinematic_bars(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    **kwargs,
) -> str:
    """
    Cinematic Bars: 2.35:1 letterbox video centered in 9:16 frame with subtle dark vignette edges.
    """
    dur_val = max(1.0, float(duration))
    return (
        f"color=c=0x080B10:s=1080x1920:d={dur_val:.2f}[cbase];"
        "[0:v]scale=1080:800:force_original_aspect_ratio=decrease:flags=lanczos,pad=1080:800:(1080-iw)/2:(800-ih)/2:color=black[vid_wide];"
        "[cbase][vid_wide]overlay=0:(H-h)/2:shortest=1,setsar=1[vbase]"
    )


def build_progress_bar_only(
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    **kwargs,
) -> str:
    """Auto-crop with progress bar overlay."""
    base = build_auto_crop(video_path=video_path, start_time=start_time, duration=duration, **kwargs)
    return base


# ==============================================================================
# Visual Template Registry
# ==============================================================================

TEMPLATE_REGISTRY: Dict[str, Dict[str, Any]] = {
    "auto": {
        "id": "auto",
        "name": "Smart Auto",
        "category": "general",
        "tag": "AI Choice",
        "description": "Automatically selects subject-tracking crop when faces are detected (>40%), falls back to aesthetic blurred background for b-roll/gameplay.",
        "builder": build_smart_auto,
    },
    "auto_crop": {
        "id": "auto_crop",
        "name": "Full Screen Auto-Crop",
        "category": "general",
        "tag": "Portrait",
        "description": "Portrait crop with active speaker face tracking and automatic center-framing fallback.",
        "builder": build_auto_crop,
    },
    "blurred_bg": {
        "id": "blurred_bg",
        "name": "Blurred Background",
        "category": "general",
        "tag": "Aesthetic",
        "description": "16:9 center frame floating smoothly over an aesthetic, soft-blurred 9:16 background.",
        "builder": build_blurred_bg,
    },
    "split_screen": {
        "id": "split_screen",
        "name": "Split Screen (50/50)",
        "category": "reaction",
        "tag": "Reaction",
        "description": "Dual-camera layout for streamer reaction facecams and live events.",
        "builder": build_split_screen,
    },
    "stacked_podcast": {
        "id": "stacked_podcast",
        "name": "Stacked Podcast",
        "category": "podcast",
        "tag": "Interview",
        "description": "Two speakers stacked on top and bottom, switching focus to the active conversational speaker.",
        "builder": build_stacked_podcast,
    },
    "gameplay_facecam": {
        "id": "gameplay_facecam",
        "name": "Facecam + Gameplay",
        "category": "gaming",
        "tag": "Gaming 60/40",
        "description": "High-octane gaming on top (60%) with webcam reaction on bottom (40%).",
        "builder": build_gameplay_facecam,
    },
    "pip": {
        "id": "pip",
        "name": "Picture-in-Picture",
        "category": "gaming",
        "tag": "PiP Badge",
        "description": "Full-screen gameplay with a clean, rounded facecam badge floating in the corner.",
        "builder": build_pip,
    },
    "zoom_punch": {
        "id": "zoom_punch",
        "name": "Zoom Punch-In",
        "category": "reaction",
        "tag": "Dynamic",
        "description": "Auto zoom-in snap on loud/high-energy punchlines with smooth ease-out transitions.",
        "builder": build_zoom_punch,
    },
    "speaker_tracking": {
        "id": "speaker_tracking",
        "name": "Speaker Tracking",
        "category": "podcast",
        "tag": "AI Pan",
        "description": "Smooth horizontal AI pan following the active face across the studio.",
        "builder": build_speaker_tracking,
    },
    "top_title_bar": {
        "id": "top_title_bar",
        "name": "Top Title Bar",
        "category": "general",
        "tag": "Hook & CTA",
        "description": "Centered video frame with editable viral hook title on top and CTA banner on bottom.",
        "builder": build_top_title_bar,
    },
    "cinematic_bars": {
        "id": "cinematic_bars",
        "name": "Cinematic Bars",
        "category": "general",
        "tag": "2.35:1 Anamorphic",
        "description": "Clean letterbox bars with centered video for high-production storytelling.",
        "builder": build_cinematic_bars,
    },
    "reaction_stack": {
        "id": "reaction_stack",
        "name": "Reaction",
        "category": "reaction",
        "tag": "Facecam + Video",
        "description": "Your facecam on top and the YouTube/Netflix video you are watching below, shown whole (fitted, not cropped).",
        "builder": build_reaction,
    },
    "multi_cam": {
        "id": "multi_cam",
        "name": "Video Call",
        "category": "reaction",
        "tag": "2-3 Webcams",
        "description": "Discord / Zoom calls and co-streams: every person's webcam stacked in its own panel.",
        "builder": build_multi_cam,
    },
    "squad": {
        "id": "squad",
        "name": "Squad Cams",
        "category": "reaction",
        "tag": "All Cams + Game",
        "description": "Several people on camera playing or watching together: every webcam in a grid on top, the game or video below.",
        "builder": build_squad,
    },
    "progress_bar": {
        "id": "progress_bar",
        "name": "Progress Bar Overlay",
        "category": "general",
        "tag": "Retention",
        "description": "Thin animated progress line at the bottom indicating remaining clip duration.",
        "builder": build_progress_bar_only,
    },
}

# Template Aliases for normalization
TEMPLATE_ALIASES = {
    "smart_auto": "auto",
    "smart": "auto",
    "ai_auto": "auto",
    "smart auto": "auto",
    "fullscreen_crop": "auto_crop",
    "full_screen_crop": "auto_crop",
    "full screen auto-crop": "auto_crop",
    "full screen auto crop": "auto_crop",
    "crop": "auto_crop",
    "blur": "blurred_bg",
    "blurred": "blurred_bg",
    "blurred background": "blurred_bg",
    "split": "split_screen",
    "split screen": "split_screen",
    "split screen (50/50)": "split_screen",
    "podcast": "stacked_podcast",
    "stacked podcast": "stacked_podcast",
    "gameplay": "gameplay_facecam",
    "gameplay_facecam": "gameplay_facecam",
    "facecam + gameplay": "gameplay_facecam",
    "facecam": "gameplay_facecam",
    "picture_in_picture": "pip",
    "picture in picture": "pip",
    "picture-in-picture": "pip",
    "pip": "pip",
    "zoom": "zoom_punch",
    "zoom_punch": "zoom_punch",
    "zoom punch": "zoom_punch",
    "zoom punch-in": "zoom_punch",
    "zoom punch in": "zoom_punch",
    "tracking": "speaker_tracking",
    "speaker tracking": "speaker_tracking",
    "speaker_tracking": "speaker_tracking",
    "title_bar": "top_title_bar",
    "top_title_bar": "top_title_bar",
    "top title bar": "top_title_bar",
    "cinematic": "cinematic_bars",
    "cinematic bars": "cinematic_bars",
    "cinematic_bars": "cinematic_bars",
    "progress_bar": "progress_bar",
    "progress bar": "progress_bar",
    "progress bar overlay": "progress_bar",
    "reaction": "reaction_stack",
    "react": "reaction_stack",
    "video_call": "multi_cam",
    "video call": "multi_cam",
    "call": "multi_cam",
    "discord": "multi_cam",
    "squad_cams": "squad",
    "squad cams": "squad",
    "group": "squad",
    "co-stream": "squad",
}


def resolve_template(template_name: str) -> Dict[str, Any]:
    """Resolves template entry with alias support, defaulting to auto (Smart Auto)."""
    norm = (template_name or "auto").lower().strip()
    norm = TEMPLATE_ALIASES.get(norm, norm)
    cleaned = norm.replace(" ", "_").replace("-", "_")
    canonical = TEMPLATE_ALIASES.get(cleaned, cleaned)
    return TEMPLATE_REGISTRY.get(canonical) or TEMPLATE_REGISTRY.get(norm) or TEMPLATE_REGISTRY["auto"]


def resolve_effective_template(
    template: str,
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
) -> str:
    """
    Resolves the layout template to be rendered.
    CRITICAL RULE:
    - If user explicitly selected any template other than 'auto' (e.g. split_screen, pip, blurred_bg, etc.),
      ALWAYS respect and return the explicit choice. Never run face-ratio heuristic override on it.
    - If and ONLY if the user selected 'auto' (Smart Auto):
      Analyzes clip: uses auto_crop with subject tracking if faces are found in >40% of samples
      and upscale factor <= 1.5x. Otherwise (gameplay, trailers, b-roll, or low resolution),
      dynamically resolves to blurred_bg. Never uses a plain center crop.
    """
    norm = (template or "auto").lower().strip()
    norm = TEMPLATE_ALIASES.get(norm, norm)
    cleaned = norm.replace(" ", "_").replace("-", "_")
    canonical = TEMPLATE_ALIASES.get(cleaned, cleaned)
    if canonical not in TEMPLATE_REGISTRY:
        canonical = "auto"

    if canonical == "auto":
        if enable_face_tracking and video_path and Path(video_path).exists():
            try:
                crop_expr = face_tracker.generate_dynamic_crop_expression(
                    video_path=video_path,
                    start_time=start_time,
                    duration=duration,
                )
                if crop_expr:
                    logger.info("Smart Auto: Faces detected in >40% of samples (upscale <= 1.5x). Resolved to 'auto_crop'.")
                    return "auto_crop"
                else:
                    logger.info("Smart Auto: Faces <=40% or upscale >1.5x (b-roll, gameplay). Resolved to 'blurred_bg'.")
                    return "blurred_bg"
            except Exception as e:
                logger.warning(f"Smart Auto face detection error ({e}). Defaulting to 'blurred_bg'.")
                return "blurred_bg"
        logger.info("Smart Auto: No local video or face tracking disabled. Defaulting to 'blurred_bg'.")
        return "blurred_bg"

    return canonical


def _wrap(text: str, width: int) -> list:
    """
    Wraps a title for drawtext (which cannot wrap by itself) into at most two balanced lines:
    "WELL, MMI BEING / GTA 6..." rather than "WELL, MMI BEING GTA / 6...".
    """
    words = text.split()
    if len(text) <= width or len(words) < 2:
        return [text]
    best = min(range(1, len(words)),
               key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
    return [" ".join(words[:best]), " ".join(words[best:])]


RASTER_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _resolve_watermark(spec: Optional[str]) -> Optional[Path]:
    """Local image path, or an http(s) URL downloaded once into storage/assets/watermarks."""
    if not spec or not str(spec).strip():
        return None
    spec = str(spec).strip().strip('"')
    if spec.lower().startswith(("http://", "https://")):
        import hashlib
        import httpx
        from core.config import STORAGE_DIR
        cache = STORAGE_DIR / "assets" / "watermarks"
        cache.mkdir(parents=True, exist_ok=True)
        ext = Path(spec.split("?")[0]).suffix.lower()
        dest = cache / (hashlib.sha1(spec.encode()).hexdigest()[:16] + (ext if ext in RASTER_EXTS else ".png"))
        if not dest.exists():
            try:
                r = httpx.get(spec, timeout=20, follow_redirects=True)
                r.raise_for_status()
                dest.write_bytes(r.content)
            except Exception as e:
                logger.warning(f"Watermark download failed ({e}); rendering without a logo.")
                return None
        return dest
    p = Path(spec)
    if not p.is_file():
        logger.warning(f"Watermark file not found: {spec}; rendering without a logo.")
        return None
    if p.suffix.lower() not in RASTER_EXTS:
        logger.warning(f"Watermark must be PNG/JPG/WEBP/BMP (got {p.suffix}); rendering without a logo.")
        return None
    return p


def build_composite_filtergraph(
    template: str,
    subtitle_ass_path: Optional[str] = None,
    video_path: Optional[str] = None,
    start_time: float = 0.0,
    duration: float = 60.0,
    enable_face_tracking: bool = True,
    enable_progress_bar: bool = False,
    progress_bar_color: str = "#2E7D32",
    hook_title: Optional[str] = None,
    cta_text: Optional[str] = None,
    pip_corner: str = "bottom_right",
    facecam_ratio: float = 0.40,
    watermark_path: Optional[str] = None,
    **kwargs,
) -> str:
    """
    Main entry point for building complete FFmpeg complex filter graphs.
    1. Executes the registry builder function for the chosen 9:16 layout.
    2. Overlays SubStation Alpha (.ass) subtitles if provided.
    3. Overlays dynamic animated progress bar if enabled.
    4. Overlays optional watermark logo.
    Outputs final stream [outv] guaranteed to be 1080x1920.
    """
    tmpl_entry = resolve_template(template)
    builder_fn = tmpl_entry["builder"]

    # Build layout filter yielding [vbase]
    base_graph = builder_fn(
        video_path=video_path,
        start_time=start_time,
        duration=duration,
        enable_face_tracking=enable_face_tracking,
        hook_title=hook_title,
        cta_text=cta_text,
        pip_corner=pip_corner,
        facecam_ratio=facecam_ratio,
        **kwargs,
    )

    current_node = "[vbase]"
    pipeline_steps = []
    custom_font = kwargs.get("custom_font_path")
    dur_total = max(1.0, float(duration))

    # 1. Subtitles filter (fontsdir lets libass use a custom font that is not installed)
    if subtitle_ass_path and Path(subtitle_ass_path).exists():
        escaped_sub = escape_filter_path(subtitle_ass_path)
        fontsdir = ""
        from pipeline.fonts import resolve_font
        resolved = resolve_font(custom_font)
        if resolved:
            fontsdir = f":fontsdir='{escape_filter_path(str(resolved[0].parent))}'"
        else:
            from pipeline.fonts import APP_FONTS_DIR
            if APP_FONTS_DIR.is_dir():  # the caption styles' own display fonts
                fontsdir = f":fontsdir='{escape_filter_path(str(APP_FONTS_DIR))}'"
        next_node = "[vsubs]"
        pipeline_steps.append(f"{current_node}subtitles=filename='{escaped_sub}'{fontsdir}{next_node}")
        current_node = next_node

    # 2. Hook title (first 3.5 s, bottom middle) and CTA banner (last 4 s, bottom) on every layout.
    #    Top Title Bar already shows both permanently in its own header/footer.
    if tmpl_entry["id"] != "top_title_bar":
        font = get_system_fontfile(custom_font)
        font_prefix = f"fontfile='{font}':" if font else ""
        overlays = []
        if hook_title and hook_title.strip():
            lines = _wrap(hook_title.strip().upper(), 20)[:2]
            size = 72 if max(len(l) for l in lines) <= 14 else 60
            fade = "alpha='if(lt(t\\,3.0)\\,1\\,max(0\\,(3.5-t)/0.5))'"
            for i, line in enumerate(lines):
                overlays.append(
                    f"drawtext={font_prefix}expansion=none:{drawtext_text(line)}:fontcolor=white:"
                    f"fontsize={size}:box=1:boxcolor=black@0.7:boxborderw=22:{fade}:"
                    f"x=(w-text_w)/2:y=h-{330 + (len(lines) - 1 - i) * (size + 48)}:enable='lt(t\\,3.5)'"
                )
        if cta_text and cta_text.strip():
            cta_from = max(0.0, dur_total - 4.0)
            overlays.append(
                f"drawtext={font_prefix}expansion=none:{drawtext_text(cta_text.strip().upper()[:32])}:"
                f"fontcolor=white:fontsize=54:box=1:boxcolor=0x2E7D32@0.92:boxborderw=26:"
                f"x=(w-text_w)/2:y=h-440:enable='gte(t\\,{cta_from:.2f})'"
            )
        if overlays:
            pipeline_steps.append(f"{current_node}{','.join(overlays)}[vtext]")
            current_node = "[vtext]"

    # 3. Watermark / channel logo (top-right, 180 px wide, 85% opacity)
    logo = _resolve_watermark(watermark_path)
    if logo:
        pipeline_steps.append(
            f"movie=filename='{escape_filter_path(str(logo))}',scale=180:-1,format=rgba,"
            f"colorchannelmixer=aa=0.85[wm];{current_node}[wm]overlay=W-w-40:40[vwm]"
        )
        current_node = "[vwm]"

    # 4. Progress bar overlay (thin animated bar at bottom: grows from 0 to 1080px over clip duration)
    # Check if template is progress_bar OR enable_progress_bar toggle is True
    if enable_progress_bar or tmpl_entry["id"] == "progress_bar":
        clean_col = progress_bar_color.replace("#", "").strip()
        if not clean_col:
            clean_col = "2E7D32"
        dur_val = max(1.0, float(duration))
        # Generates a solid 1080x14 color bar and overlays it using eval=frame
        # At t=0 -> x=-1080 (0px visible), smoothly advancing to x=0 at t=dur (1080px full width)
        pbar_color = f"color=c=0x{clean_col}:s=1080x14:d={dur_val:.2f}:r=30[pbar]"
        pbar_overlay = f"{current_node}[pbar]overlay=x='-1080+min(1080\\,1080*(t/{dur_val:.2f}))':y=1894:eval=frame:shortest=1[vpbar]"
        pipeline_steps.append(f"{pbar_color};{pbar_overlay}")
        current_node = "[vpbar]"

    # Combine pipeline steps to yield final [outv]
    if pipeline_steps:
        extra_graph = ";".join(pipeline_steps)
        if extra_graph.endswith(current_node):
            extra_graph = extra_graph[:-len(current_node)] + "[outv]"
            return f"{base_graph};{extra_graph}"
        else:
            return f"{base_graph};{extra_graph};{current_node}copy[outv]"
    else:
        # Alias [vbase] to [outv]
        return f"{base_graph};{current_node}copy[outv]"
