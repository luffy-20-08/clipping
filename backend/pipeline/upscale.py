"""
AI upscaling of small facecams (Real-ESRGAN, ncnn-vulkan build in storage/models/realesrgan).

Many streamers' webcams are tiny in the stream (IShowSpeed: about 200x180 source pixels), and the
facecam layouts blow them up ~5x. Plain scaling looks blocky or soft. After the clip is rendered,
the webcam crop is upscaled 2x with the realesr-animevideov3 model (20 fps on an RTX 2050, about
46 s for a 25 s clip while a live session also uses the GPU), scaled to the panel with spline and
laid over the rendered facecam panel. Measured alternatives: realesrgan-x4plus looks a bit more
natural but runs at 1 fps (12 min a clip); the same model at 4x gives faces a painted look.

One upscale at a time (all sessions share the GPU). Any failure keeps the normal render.
"""

import logging
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger("autoshorts.upscale")

ESRGAN_DIR = Path(__file__).resolve().parent.parent / "storage" / "models" / "realesrgan"
ESRGAN_EXE = ESRGAN_DIR / "realesrgan-ncnn-vulkan.exe"
MODEL = "realesr-animevideov3"
SCALE = 2
MIN_UPSCALE = 2.0          # only webcams enlarged more than this get AI upscaling
MAX_SECONDS = 90.0         # longer clips keep the plain cleanup (time)
_gpu = threading.Semaphore(1)


def available() -> bool:
    return ESRGAN_EXE.is_file() and (ESRGAN_DIR / "models" / f"{MODEL}-x{SCALE}.param").is_file()


def _crop_h(crop: str) -> float:
    try:
        return float(crop.split("=", 1)[1].split(":")[1])
    except (IndexError, ValueError):
        return 0.0


def needs_upscale(crop: Optional[str], panel_h: int) -> bool:
    h = _crop_h(crop or "")
    return bool(crop) and h > 0 and panel_h / h > MIN_UPSCALE


def upscale_panel(rendered: Path, source: str, start: float, dur: float, crop: str,
                  panel_w: int, panel_h: int, work_dir: Path) -> bool:
    """
    Replaces the facecam panel (top-left panel_w x panel_h of `rendered`) with an AI-upscaled
    version of `crop` taken from `source` [start, start+dur). True when the clip was updated.
    """
    if not available() or dur > MAX_SECONDS:
        return False
    frames = work_dir / "esr_in"
    upsc = work_dir / "esr_out"
    for d in (frames, upsc):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    try:
        # same timeline as the render: decode-accurate seek, 30 fps (the reel output rate)
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
                            "-i", source, "-vf", f"{crop},fps=30", str(frames / "f_%05d.png")],
                           capture_output=True, text=True, timeout=300)
        n = len(list(frames.glob("*.png")))
        if r.returncode != 0 or n == 0:
            logger.warning(f"AI upscale: could not read the webcam frames ({r.stderr.strip()[-150:]})")
            return False
        with _gpu:
            r = subprocess.run([str(ESRGAN_EXE), "-i", str(frames), "-o", str(upsc), "-n", MODEL,
                                "-s", str(SCALE), "-f", "png"], capture_output=True, text=True,
                               timeout=900, cwd=str(ESRGAN_DIR))
        if len(list(upsc.glob("*.png"))) < n:
            logger.warning(f"AI upscale failed ({(r.stderr or '').strip()[-150:]}); keeping the normal facecam")
            return False
        from pipeline.video_processor import get_best_video_encoder
        codec, enc = get_best_video_encoder()
        tmp = rendered.with_name(rendered.stem + "_esr.mp4")
        graph = (f"[1:v]scale={panel_w}:{panel_h}:flags=spline,cas=0.4,setpts=PTS-STARTPTS[cam];"
                 "[0:v][cam]overlay=0:0:eof_action=pass:format=auto[v]")
        x264 = ["-c:v", "libx264", "-preset", "medium", "-crf", "17"]
        nvenc = ["-c:v", codec, "-preset", "p6", "-rc", "vbr", "-cq", "17", "-b:v", "14M", "-maxrate", "20M",
                 "-bufsize", "40M"]

        def encode(vargs):
            return subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(rendered), "-framerate", "30",
                                   "-i", str(upsc / "f_%05d.png"), "-filter_complex", graph, "-map", "[v]",
                                   "-map", "0:a?", *vargs, "-pix_fmt", "yuv420p", "-c:a", "copy",
                                   "-movflags", "+faststart", str(tmp)], capture_output=True, text=True, timeout=600)

        r = encode(nvenc if "nvenc" in codec else x264)
        if r.returncode != 0 and "nvenc" in codec:
            r = encode(x264)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 50_000:
            logger.warning(f"AI upscale: overlay failed ({r.stderr.strip()[-150:]})")
            tmp.unlink(missing_ok=True)
            return False
        tmp.replace(rendered)
        return True
    except Exception as e:
        logger.warning(f"AI upscale skipped: {e}")
        return False
    finally:
        shutil.rmtree(frames, ignore_errors=True)
        shutil.rmtree(upsc, ignore_errors=True)
