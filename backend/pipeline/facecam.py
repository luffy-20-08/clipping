"""
Facecam locator for the facecam layouts (Facecam + Gameplay, Split Screen, PiP) and the style picker.

A plain "best face per frame" is not enough on streams: game characters and HUD icons often score
as faces (Delta Force inventory icons hit 0.93 on YuNet). So:

1. Detect every face (score >= 0.75) in ~16 frames across the clip and cluster them by position.
   A facecam stays put; game characters move.
2. Validate each cluster as a real webcam face:
   - skin: enough skin-toned pixels (YCrCb) inside the face box, which rejects green/blue HUD icons
   - live: the face crop changes between samples like live video, which rejects frozen HUD art
3. Find the facecam overlay rectangle: on the average of the sampled frames, moving gameplay
   blurs away while the overlay's straight borders stay sharp. Starting next to the face, the
   nearest continuous vertical/horizontal edge on each side is taken as the border; a side with no
   border falls back to the frame edge (facecam in a corner) or a face-sized margin.

A manual position (top_left / top_right / bottom_left / bottom_right) restricts the search to
that corner and, if no face is found there, uses the corner region itself.

Results are cached per (video, start, duration, position) because the picker and the layout
builders ask for the same clip.
"""

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import List, Optional, Tuple

import numpy as np

logger = logging.getLogger("autoshorts.facecam")

SAMPLES = 16
MIN_SCORE = 0.75
MIN_COVERAGE = 0.4
CORNERS = {"top_left", "top_right", "bottom_left", "bottom_right"}


@dataclass(frozen=True)
class Facecam:
    face: Tuple[float, float, float, float]   # face box x, y, w, h (pixels)
    rect: Tuple[int, int, int, int]           # facecam region x, y, w, h (pixels)
    vw: int
    vh: int
    kind: str                                 # "facecam" (overlay) | "talking" (camera is the video)
    coverage: float
    source: str                               # "detected" | "manual-corner"

    @property
    def face_share(self) -> float:
        return self.face[3] / float(self.vh)


def _read_samples(video_path: str, start: float, duration: float) -> List[np.ndarray]:
    import cv2
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    for i in range(SAMPLES):
        t = start + duration * (i + 0.5) / SAMPLES
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, fr = cap.read()
        if ok and fr is not None:
            frames.append(fr)
    cap.release()
    return frames


def _detect_all(frame: np.ndarray) -> List[Tuple[float, float, float, float, float]]:
    from pipeline.face_tracker import face_tracker
    h, w = frame.shape[:2]
    out = []
    if face_tracker._yunet is not None:
        face_tracker._yunet.setInputSize((w, h))
        _, faces = face_tracker._yunet.detect(frame)
        for f in faces if faces is not None else []:
            if float(f[14]) >= MIN_SCORE and f[2] > 12 and f[3] > 12:
                out.append((float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])))
    elif face_tracker._cv_cascade is not None:
        import cv2
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        for (x, y, fw, fh) in face_tracker._cv_cascade.detectMultiScale(gray, 1.15, 5, minSize=(int(h * 0.04),) * 2):
            out.append((float(x), float(y), float(fw), float(fh), 0.8))
    return out


def _skin_ratio(frame: np.ndarray, box) -> float:
    import cv2
    x, y, w, h = [int(v) for v in box]
    # inner 60% of the box: cheeks/forehead, not hair or background
    x0, y0 = x + int(w * 0.2), y + int(h * 0.2)
    crop = frame[max(0, y0): y0 + int(h * 0.6), max(0, x0): x0 + int(w * 0.6)]
    if crop.size == 0:
        return 0.0
    ycc = cv2.cvtColor(crop, cv2.COLOR_BGR2YCrCb)
    cr, cb = ycc[..., 1], ycc[..., 2]
    skin = (cr >= 133) & (cr <= 180) & (cb >= 77) & (cb <= 135)
    return float(skin.mean())


def _liveness(frames: List[np.ndarray], box) -> float:
    """Mean absolute change of the face crop between consecutive samples (gray levels)."""
    import cv2
    x, y, w, h = [int(v) for v in box]
    crops = []
    for fr in frames:
        c = fr[max(0, y): y + h, max(0, x): x + w]
        if c.size:
            crops.append(cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (48, 48)).astype(np.float32))
    if len(crops) < 3:
        return 0.0
    return float(np.mean([np.abs(a - b).mean() for a, b in zip(crops, crops[1:])]))


def _cluster(dets_per_frame: List[List[tuple]]):
    clusters: List[dict] = []
    for fi, dets in enumerate(dets_per_frame):
        for (x, y, w, h, s) in dets:
            cx, cy = x + w / 2, y + h / 2
            for c in clusters:
                if abs(cx - c["cx"]) < 0.6 * c["w"] and abs(cy - c["cy"]) < 0.6 * c["h"] and fi not in c["frames"]:
                    c["boxes"].append((x, y, w, h))
                    c["frames"].add(fi)
                    bx = np.median(np.array(c["boxes"]), axis=0)
                    c["cx"], c["cy"], c["w"], c["h"] = bx[0] + bx[2] / 2, bx[1] + bx[3] / 2, bx[2], bx[3]
                    break
            else:
                clusters.append({"cx": cx, "cy": cy, "w": w, "h": h, "boxes": [(x, y, w, h)], "frames": {fi}})
    return clusters


def _border(profile_fn, positions) -> Optional[int]:
    """First position (nearest the face) whose edge continuity is high: a straight overlay border."""
    for p in positions:
        if profile_fn(p) >= 0.7:
            return p
    return None


def _find_rect(frames: List[np.ndarray], face, vw: int, vh: int) -> Tuple[int, int, int, int]:
    import cv2
    fx, fy, fw, fh = face
    mean = np.mean([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames], axis=0)
    gx = np.abs(cv2.Sobel(mean, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(mean, cv2.CV_32F, 0, 1, ksize=3))
    T = 40.0

    ry0, ry1 = int(max(0, fy - fh)), int(min(vh, fy + 2 * fh))
    rx0, rx1 = int(max(0, fx - fw)), int(min(vw, fx + 2 * fw))

    def vcont(x):  # share of rows in the face band with a strong vertical edge at x
        if x <= 1 or x >= vw - 2:
            return 0.0
        return float((gx[ry0:ry1, x - 1:x + 2].max(axis=1) > T).mean())

    def hcont(y):
        if y <= 1 or y >= vh - 2:
            return 0.0
        return float((gy[y - 1:y + 2, rx0:rx1].max(axis=0) > T).mean())

    reach_x, reach_y = int(3.5 * fw), int(3.0 * fh)
    # Start right at the face box: in tight facecams the border is only a few px past the chin
    # (Delta Force cam: border 8 px below the face box). Starting further out skips it and grabs
    # the next strong line, e.g. a HUD panel.
    gap_x, gap_y = int(0.08 * fw), int(0.08 * fh)
    left = _border(vcont, range(int(fx - gap_x), max(1, int(fx - reach_x)), -1))
    right = _border(vcont, range(int(fx + fw + gap_x), min(vw - 2, int(fx + fw + reach_x))))
    top = _border(hcont, range(int(fy - gap_y), max(1, int(fy - reach_y)), -1))
    bottom = _border(hcont, range(int(fy + fh + gap_y), min(vh - 2, int(fy + fh + reach_y))))

    # No border on a side: if the frame edge is within reach, the facecam sits against it;
    # otherwise use a face-sized margin.
    left = left if left is not None else (0 if fx < reach_x else int(fx - 1.3 * fw))
    right = right if right is not None else (vw if vw - (fx + fw) < reach_x else int(fx + fw + 1.3 * fw))
    top = top if top is not None else (0 if fy < reach_y else int(fy - 1.0 * fh))
    bottom = bottom if bottom is not None else (vh if vh - (fy + fh) < reach_y else int(fy + fh + 1.6 * fh))
    x0, y0 = max(0, left + 3), max(0, top + 3)          # step inside the border line itself
    x1, y1 = min(vw, right - 2), min(vh, bottom - 2)
    return int(x0), int(y0), int(max(2, x1 - x0)), int(max(2, y1 - y0))


def _corner_region(position: str, vw: int, vh: int) -> Tuple[int, int, int, int]:
    w, h = int(vw * 0.34), int(vh * 0.40)
    x = 0 if "left" in position else vw - w
    y = 0 if "top" in position else vh - h
    return x, y, w, h


def _valid_clusters(frames: List[np.ndarray], region: Tuple[int, int, int, int]) -> List[tuple]:
    """Real webcam faces in the region: (box, coverage, skin, live), best coverage first."""
    rx, ry, rw, rh = region
    dets = []
    for fr in frames:
        sub = fr[ry:ry + rh, rx:rx + rw]
        dets.append([(x + rx, y + ry, w, h, s) for (x, y, w, h, s) in _detect_all(sub)])
    found = []
    for c in _merge_moving(_cluster(dets)):
        coverage = len(c["frames"]) / len(frames)
        if coverage < MIN_COVERAGE:
            continue
        box = tuple(float(v) for v in np.median(np.array(c["boxes"]), axis=0))
        mid = frames[sorted(c["frames"])[len(c["frames"]) // 2]]
        skin = _skin_ratio(mid, box)
        live = _liveness([frames[i] for i in sorted(c["frames"])], box)
        ok = skin >= 0.2 and live >= 2.5
        logger.debug(f"face cluster at ({c['cx']:.0f},{c['cy']:.0f}) cov={coverage:.2f} skin={skin:.2f} live={live:.1f} ok={ok}")
        if ok:
            found.append((box, coverage, skin, live, frozenset(c["frames"])))
    found.sort(key=lambda b: (-b[1], -b[0][3]))
    return found


def _merge_moving(clusters: List[dict]) -> List[dict]:
    """
    One person who moves around their camera splits into several small position clusters (each
    under the coverage threshold). Nearby clusters (within 2.5 face widths) that are never on screen
    at the same time are the same person: merge them before coverage is judged.
    """
    merged: List[dict] = []
    for c in sorted(clusters, key=lambda c: -len(c["frames"])):
        for m in merged:
            near = abs(c["cx"] - m["cx"]) <= 2.5 * max(c["w"], m["w"]) and abs(c["cy"] - m["cy"]) <= 2.5 * max(c["h"], m["h"])
            together = len(c["frames"] & m["frames"]) > 0.25 * min(len(c["frames"]), len(m["frames"]))
            if near and not together:
                m["boxes"] += c["boxes"]
                m["frames"] |= c["frames"]
                bx = np.median(np.array(m["boxes"]), axis=0)
                m["cx"], m["cy"], m["w"], m["h"] = bx[0] + bx[2] / 2, bx[1] + bx[3] / 2, bx[2], bx[3]
                break
        else:
            merged.append({**c, "boxes": list(c["boxes"]), "frames": set(c["frames"])})
    return merged


def _people(clusters: List[tuple]) -> List[tuple]:
    """
    Merges face clusters that are the same person. Two clusters are different people only if they
    are on screen at the same time (in at least a quarter of the smaller one's samples); a person who
    moves between two spots never is. (On random-chat apps successive strangers in the same panel
    also never co-occur, so they become one "stranger" slot.) Keeps the best-covered position.
    """
    people: List[tuple] = []
    for c in clusters:
        frames_c = c[4]
        for i, p in enumerate(people):
            overlap = len(frames_c & p[4])
            if overlap < 0.25 * min(len(frames_c), len(p[4])):
                merged = p if p[1] >= c[1] else c
                people[i] = (merged[0], min(1.0, p[1] + c[1]), merged[2], merged[3], p[4] | frames_c)
                break
        else:
            people.append(c)
    return people


def _to_facecam(frames, box, coverage, vw, vh, source="detected") -> Facecam:
    if box[3] / vh >= 0.18:
        kind, rect = "talking", (0, 0, vw, vh)
    else:
        rect = _find_rect(frames, box, vw, vh)
        kind = "facecam"
        if rect[2] * rect[3] > 0.55 * vw * vh:  # "overlay" covering most of the frame = camera stream
            kind, rect = "talking", (0, 0, vw, vh)
    return Facecam(face=box, rect=rect, vw=vw, vh=vh, kind=kind, coverage=coverage, source=source)


@lru_cache(maxsize=64)
def locate_faces(video_path: str, start: float, duration: float) -> Tuple[Facecam, ...]:
    """
    Every real webcam face in the clip (e.g. each person in a Discord/Zoom call grid), largest
    coverage first, each with its own camera tile/overlay region.
    """
    frames = _read_samples(video_path, start, max(0.5, duration))
    if not frames:
        return ()
    vh, vw = frames[0].shape[:2]
    out = []
    for box, coverage, _, _, _ in _people(_valid_clusters(frames, (0, 0, vw, vh))):
        fc = _to_facecam(frames, box, coverage, vw, vh)
        out.append(fc)
    return tuple(out)


@lru_cache(maxsize=64)
def locate_facecam(video_path: str, start: float, duration: float, position: str = "auto") -> Optional[Facecam]:
    frames = _read_samples(video_path, start, max(0.5, duration))
    if not frames:
        return None
    vh, vw = frames[0].shape[:2]
    position = (position or "auto").lower().strip()
    region = _corner_region(position, vw, vh) if position in CORNERS else (0, 0, vw, vh)
    rx, ry, rw, rh = region

    clusters = _valid_clusters(frames, region)
    if not clusters:
        if position in CORNERS:
            fx, fy = rx + rw * 0.35, ry + rh * 0.25
            logger.info(f"Facecam: no face in the {position} corner; using that corner region as the facecam.")
            return Facecam(face=(fx, fy, rw * 0.3, rh * 0.45), rect=region, vw=vw, vh=vh,
                           kind="facecam", coverage=0.0, source="manual-corner")
        logger.info("Facecam: no real webcam face found (rejected HUD/game-character detections).")
        return None

    box, coverage, skin, live, _ = clusters[0]
    fc = _to_facecam(frames, box, coverage, vw, vh)
    logger.info(f"Facecam: {fc.kind} face {tuple(int(v) for v in box)} in {int(coverage * 100)}% of samples "
                f"(skin {skin:.2f}, live {live:.1f}); region {fc.rect}")
    return fc


def gameplay_crop(fc: Optional[Facecam], aspect: float) -> Optional[str]:
    """
    Largest crop of the given aspect for the gameplay panel, centred but slid sideways (or
    vertically) away from the facecam overlay when it would overlap, so no facecam border or
    webcam slivers show up in the gameplay. None = use a plain centre crop.
    """
    if fc is None or fc.kind != "facecam":
        return None
    vw, vh = fc.vw, fc.vh
    if vw / vh > aspect:
        ch, cw = vh, int(vh * aspect) // 2 * 2
    else:
        cw, ch = vw, int(vw / aspect) // 2 * 2
    x, y = (vw - cw) // 2, (vh - ch) // 2
    # Pad the facecam box: overlay borders are a few px thick and sit just outside the detected box.
    pad = 14
    rx, ry, rw, rh = fc.rect
    rx, ry = max(0, rx - pad), max(0, ry - pad)
    rw, rh = min(vw - rx, rw + 2 * pad), min(vh - ry, rh + 2 * pad)
    if x < rx + rw and rx < x + cw:  # horizontal overlap with the facecam
        if rx + rw / 2 < vw / 2 and rx + rw + cw <= vw:
            x = rx + rw
        elif rx + rw / 2 >= vw / 2 and rx - cw >= 0:
            x = rx - cw
    if y < ry + rh and ry < y + ch and not (x >= rx + rw or x + cw <= rx):
        if ry + rh / 2 < vh / 2 and ry + rh + ch <= vh:
            y = ry + rh
        elif ry + rh / 2 >= vh / 2 and ry - ch >= 0:
            y = ry - ch
    return f"crop={cw}:{ch}:{int(x)}:{int(y)}"


def crop_for(fc: Facecam, aspect: float, max_face_height_share: float = 0.42, zoom_face: bool = False) -> str:
    """
    FFmpeg crop with the given aspect (w/h) that stays inside the facecam region (so no gameplay
    bleeds in) and keeps the face centred-ish and not too tightly zoomed.
    """
    rx, ry, rw, rh = fc.rect
    fx, fy, fw, fh = fc.face
    # largest crop of this aspect that fits in the region
    if rw / rh > aspect:
        ch, cw = rh, rh * aspect
    else:
        cw, ch = rw, rw / aspect
    # for a full-frame camera, don't show the whole room: frame the face
    if fc.kind == "talking":
        ch = min(ch, max(fh / max_face_height_share, 160.0))
        cw = ch * aspect
    if zoom_face and ch > 360:
        # reel format: the face fills the frame (face about 55 % of the height). Not on a small
        # webcam (under 360 source pixels high): zooming further only makes it blurrier.
        ch = min(ch, max(fh / 0.55, 360.0))
        cw = ch * aspect
    cw, ch = int(cw) // 2 * 2, int(ch) // 2 * 2
    cx, cy = fx + fw / 2, fy + fh / 2
    x = min(max(rx, cx - cw / 2), rx + rw - cw)
    y = min(max(ry, cy - ch * 0.45), ry + rh - ch)
    return f"crop={cw}:{ch}:{int(x)}:{int(y)}"


@lru_cache(maxsize=32)
def locate_call_tiles(video_path: str, start: float, duration: float) -> Tuple[Facecam, ...]:
    """
    Video calls (Discord / Zoom / OME.TV / Omegle): each person's whole video panel.

    The panel borders are found on the averaged frame (moving video blurs out, the app's panel
    dividers and button bars stay sharp): between two people the strongest continuous line in the
    gap between them is the divider (fallback: half-way); above/below each person the nearest
    line spanning the whole panel is its top/bottom edge (e.g. OME.TV's button bar).
    Returned rects are the panels; layouts show the panel, not a tight face crop, because callers
    move around and random-chat partners change every few seconds.
    """
    import cv2
    faces = list(locate_faces(video_path, start, duration))
    if len(faces) < 2:
        return ()
    frames = _read_samples(video_path, start, max(0.5, duration))
    vh, vw = frames[0].shape[:2]
    mean = np.mean([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames], axis=0)
    gx = np.abs(cv2.Sobel(mean, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(mean, cv2.CV_32F, 0, 1, ksize=3))
    T = 40.0

    def vline(x0, x1, y0, y1):
        best, best_c = None, 0.0
        for x in range(max(2, int(x0)), min(vw - 2, int(x1))):
            c = float((gx[int(y0):int(y1), x - 1:x + 2].max(axis=1) > T).mean())
            if c > best_c:
                best, best_c = x, c
        return best if best_c >= 0.6 else None

    def hline(y_from, y_to, x0, x1, step):
        for y in range(int(y_from), int(y_to), step):
            if 2 <= y < vh - 2 and float((gy[y - 1:y + 2, int(x0):int(x1)].max(axis=0) > T).mean()) >= 0.75:
                return y
        return None

    faces = faces[:6]
    tiles = []
    for i, f in enumerate(faces):
        fx, fy, fw, fh = f.face
        cx, cy = fx + fw / 2, fy + fh / 2
        x0, y0, x1, y1 = 0.0, 0.0, float(vw), float(vh)
        for j, g in enumerate(faces):
            if i == j:
                continue
            gx_, gy_, gw, gh = g.face
            gcx, gcy = gx_ + gw / 2, gy_ + gh / 2
            if abs(gcx - cx) >= abs(gcy - cy):  # side by side: vertical divider
                lo, hi = (fx + fw, gx_) if gcx > cx else (gx_ + gw, fx)
                band_y0, band_y1 = max(0, min(fy, gy_) - fh), min(vh, max(fy + fh, gy_ + gh) + fh)
                x = vline(lo, hi, band_y0, band_y1) or (cx + gcx) / 2
                x0, x1 = (x0, min(x1, x)) if gcx > cx else (max(x0, x), x1)
            else:  # stacked: horizontal divider
                lo, hi = (fy + fh, gy_) if gcy > cy else (gy_ + gh, fy)
                y = hline(lo, hi, max(0, min(fx, gx_)), min(vw, max(fx + fw, gx_ + gw)), 1) or (cy + gcy) / 2
                y0, y1 = (y0, min(y1, y)) if gcy > cy else (max(y0, y), y1)
        # top / bottom edges of this panel (e.g. a button bar under side-by-side videos)
        bottom = hline(fy + fh * 1.2, y1, x0 + 4, x1 - 4, 1)
        top = hline(fy - fh * 0.3, y0, x0 + 4, x1 - 4, -1)
        y1 = bottom if bottom is not None else y1
        y0 = top + 2 if top is not None else y0
        rx, ry = int(x0) + 2, int(y0)
        rect = (rx, ry, max(2, int(x1) - 2 - rx), max(2, int(y1) - 2 - ry))
        tiles.append(Facecam(face=f.face, rect=rect, vw=vw, vh=vh, kind="facecam", coverage=f.coverage, source="call"))
    logger.info(f"Video call panels: {[t.rect for t in tiles]}")
    return tuple(tiles)


def locate_cams(video_path: str, start: float, duration: float, call: bool) -> Tuple[Facecam, ...]:
    """
    Every person's camera region, up to 6: for a pure video call the app panels
    (locate_call_tiles); for cams overlaid on a game / video, each webcam overlay box.
    """
    if call:
        tiles = locate_call_tiles(video_path, start, duration)
        if len(tiles) >= 2:
            return tiles
    return tuple(locate_faces(video_path, start, duration)[:6])
