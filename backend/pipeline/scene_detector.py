"""
What is on screen in a clip, so Auto can give each clip the 9:16 layout that fits it. A stream
that is gameplay for an hour and YouTube reactions after that gets different layouts per clip.

Kinds:
  gameplay      small facecam over a full-screen game (or no face at all)
  video         watching something: a YouTube/Netflix player in a browser window, or a
                full-screen video (hard scene cuts / letterbox bars), usually with a facecam
  video_call    two or more live webcams (Discord / Zoom / FaceTime grid)
  chatting      the camera is the stream: one big face (just chatting, IRL, podcast)

Signals, from ~16 frames across the clip (downscaled):
  faces         pipeline.facecam.locate_faces (real webcams only, HUD/game faces rejected)
  motion        per-pixel change over time outside the webcams. A video in a browser window
                moves inside a rectangle while the page around it stays still; a game moves
                almost everywhere.
  cuts          share of consecutive samples whose colour histograms barely match: films,
                shows and YouTube edits cut between shots, gameplay keeps one continuous scene.
  letterbox     black bars above/below the moving area (films, 21:9 videos).

content_rect is where the watched video/game is (source pixels), used by the Reaction layout to
fit the whole video instead of cropping it.
"""

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import List, Optional, Tuple

import numpy as np

logger = logging.getLogger("autoshorts.scene_detector")

W, H = 320, 180  # analysis resolution


@dataclass(frozen=True)
class Scene:
    kind: str                                   # gameplay | video | video_call | chatting
    content_rect: Tuple[int, int, int, int]     # x, y, w, h in source pixels
    vw: int
    vh: int
    faces: int
    motion_share: float                         # moving share of the frame (outside webcams)
    window_share: float                         # moving area's bounding box / frame
    cut_rate: float
    letterbox: bool
    reason: str = ""

    @property
    def label(self) -> str:
        return {
            "gameplay": "gameplay",
            "video": "watching a video",
            "video_call": "video call",
            "chatting": "just chatting",
        }.get(self.kind, self.kind)


def _hist(fr) -> np.ndarray:
    import cv2
    hsv = cv2.cvtColor(fr, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    return cv2.normalize(h, h).flatten()


@lru_cache(maxsize=64)
def detect_scene(video_path: str, start: float, duration: float) -> Optional[Scene]:
    import cv2
    from pipeline.facecam import _read_samples, locate_faces

    frames = _read_samples(video_path, start, max(0.5, duration))
    if len(frames) < 4:
        return None
    vh, vw = frames[0].shape[:2]
    sx, sy = W / vw, H / vh
    faces = locate_faces(video_path, start, duration)

    # Mask out the webcams so the person moving does not count as content motion.
    keep = np.ones((H, W), bool)
    for fc in faces:
        x, y, w, h = fc.rect
        keep[int(y * sy): int((y + h) * sy) + 1, int(x * sx): int((x + w) * sx) + 1] = False

    small = [cv2.resize(f, (W, H), interpolation=cv2.INTER_AREA) for f in frames]
    gray = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in small])
    std = gray.std(axis=0)
    moving = (std > 14.0) & keep
    moving = cv2.morphologyEx(moving.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    motion_share = float(moving.sum()) / float(keep.sum() or 1)

    if moving.sum() > 50:
        ys, xs = np.nonzero(moving)
        x0, x1 = np.percentile(xs, [2, 98])
        y0, y1 = np.percentile(ys, [2, 98])
    else:
        x0, y0, x1, y1 = 0, 0, W - 1, H - 1
    box_w, box_h = max(1.0, x1 - x0 + 1), max(1.0, y1 - y0 + 1)
    window_share = float(box_w * box_h) / float(W * H)
    density = float(moving[int(y0):int(y1) + 1, int(x0):int(x1) + 1].mean()) if moving.any() else 0.0

    # Hard cuts between consecutive samples, measured on the content area only.
    cx0, cy0, cx1, cy1 = int(x0), int(y0), int(x1) + 1, int(y1) + 1
    hists = [_hist(f[cy0:cy1, cx0:cx1]) for f in small]
    corr = [float(cv2.compareHist(a, b, cv2.HISTCMP_CORREL)) for a, b in zip(hists, hists[1:])]
    cut_rate = float(np.mean([c < 0.55 for c in corr])) if corr else 0.0

    # Letterbox: near-black, flat bands just above and below the moving area.
    mean_img = gray.mean(axis=0)
    band = max(2, int(box_h * 0.08))
    above = mean_img[max(0, cy0 - band):cy0, cx0:cx1]
    below = mean_img[cy1:min(H, cy1 + band), cx0:cx1]
    letterbox = bool(above.size and below.size and above.mean() < 18 and below.mean() < 18
                     and (cy1 - cy0) < H * 0.85)

    # Game HUD: small, fixed, non-black elements (minimap, ammo, health) inside the moving area.
    # Films and YouTube videos have almost none; shooters with fast scene changes still have them.
    content = np.zeros_like(keep)
    content[cy0:cy1, cx0:cx1] = True
    hud = (std < 4.0) & (mean_img > 25) & keep & content
    hud_share = float(hud.sum()) / float(content.sum() or 1)

    big_faces = [f for f in faces if f.kind == "talking"]
    windowed = window_share < 0.72 and density > 0.45 and motion_share > 0.04
    # Measured: GTA HUD 3%, fast DMZ shooter 0.2%, a documentary exactly 0%.
    film_like = cut_rate >= 0.5 or (cut_rate >= 0.3 and hud_share < 0.001)
    # Several webcams AND something moving outside them (a game or video they all watch) is a
    # squad / co-watch stream, not a plain call: viewers must see the cams and the content.
    content_visible = motion_share > 0.12 and float(keep.mean()) > 0.2
    if len(faces) >= 2 and content_visible:
        if windowed or film_like or letterbox:
            kind, why = "video", f"{len(faces)} webcams watching a video"
        else:
            kind, why = "gameplay", f"{len(faces)} webcams over gameplay"
    elif len(faces) >= 2:
        kind, why = "video_call", f"{len(faces)} webcams"
    elif big_faces and motion_share < 0.35:
        kind, why = "chatting", "camera fills the frame"
    elif windowed:
        kind, why = "video", f"video playing in a window ({window_share:.0%} of screen)"
    elif film_like or letterbox:
        kind, why = "video", ("letterboxed video" if letterbox else f"scene cuts in {cut_rate:.0%} of samples, no game HUD")
    elif big_faces:
        kind, why = "chatting", "camera fills the frame"
    else:
        kind, why = "gameplay", "continuous full-screen action"

    if kind == "video" and windowed:
        rect = (int(x0 / sx), int(y0 / sy), int(box_w / sx), int(box_h / sy))
    elif kind == "video" and letterbox:
        rect = (0, int(y0 / sy), vw, int(box_h / sy))
    else:
        rect = (0, 0, vw, vh)
    rect = (max(0, rect[0]) // 2 * 2, max(0, rect[1]) // 2 * 2,
            min(vw - rect[0], rect[2]) // 2 * 2, min(vh - rect[1], rect[3]) // 2 * 2)

    scene = Scene(kind=kind, content_rect=rect, vw=vw, vh=vh, faces=len(faces),
                  motion_share=round(motion_share, 3), window_share=round(window_share, 3),
                  cut_rate=round(cut_rate, 3), letterbox=letterbox, reason=why)
    logger.info(f"Scene: {scene.label} ({why}); faces={len(faces)} motion={motion_share:.2f} "
                f"window={window_share:.2f} cuts={cut_rate:.2f} hud={hud_share:.3f} letterbox={letterbox} content={rect}")
    return scene
