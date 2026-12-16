"""
Active Speaker Face Tracking Module for AutoShorts.

Uses OpenCV and MediaPipe Face Detection to scan video clips and track the primary speaker's
face coordinates. Generates a dynamic, smoothed FFmpeg crop expression that smoothly pans
the 9:16 vertical frame left or right to keep the speaker centered at all times.
"""

import logging
import math
import shutil
import threading
from pathlib import Path
from typing import List, Tuple, Optional, Dict, Any
import numpy as np

logger = logging.getLogger("autoshorts.face_tracker")


class FaceTracker:
    def __init__(self, min_detection_confidence: float = 0.5):
        self.min_detection_confidence = min_detection_confidence
        # YuNet keeps per-call state (input size, buffers): one detector shared by several live
        # sessions crashed with "buf.shape() == m.shape()" when two threads used it at once, so
        # every thread gets its own (see the _yunet property).
        self._yunet_model: Optional[str] = None
        self._local = threading.local()
        self._cv_cascade = None
        self._mp_detector = None
        self._init_detectors()

    def _init_detectors(self):
        """Initializes OpenCV YuNet neural face detector with OpenCV Haar Cascade fallback."""
        # 1. OpenCV YuNet (high accuracy, fast neural face detection)
        try:
            import cv2
            base_storage = Path(__file__).resolve().parent.parent / "storage" / "models"
            yunet_model = base_storage / "face_detection_yunet_2023mar.onnx"
            if yunet_model.exists():
                self._yunet_model = str(yunet_model)
                if self._yunet is not None:   # create this thread's detector now to surface errors early
                    logger.info(f"OpenCV YuNet face detector initialized from {yunet_model.name}")
        except Exception as e:
            logger.warning(f"YuNet initialization failed ({e}). Checking Haar cascade...")

        # 2. OpenCV Haar Cascade fallback
        try:
            import cv2
            base_storage = Path(__file__).resolve().parent.parent / "storage" / "models"
            haar_path = base_storage / "haarcascade_frontalface_default.xml"
            if not haar_path.exists() and hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
                haar_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            if haar_path.exists():
                self._cv_cascade = cv2.CascadeClassifier(str(haar_path))
                logger.info("OpenCV Haar Cascade fallback initialized successfully.")
        except Exception as e:
            logger.debug(f"OpenCV Cascade fallback initialization: {e}")

        # 3. MediaPipe fallback
        try:
            import mediapipe as mp
            if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_detection"):
                self._mp_detector = mp.solutions.face_detection.FaceDetection(
                    model_selection=1,
                    min_detection_confidence=self.min_detection_confidence,
                )
                logger.info("MediaPipe Face Detection initialized successfully.")
        except Exception as e:
            logger.debug(f"MediaPipe initialization skipped: {e}")

    @property
    def _yunet(self):
        """This thread's YuNet detector (created on first use), or None when YuNet is unavailable."""
        if not self._yunet_model:
            return None
        det = getattr(self._local, "yunet", None)
        if det is None:
            import cv2
            det = cv2.FaceDetectorYN.create(self._yunet_model, "", (320, 320),
                                            score_threshold=max(0.4, self.min_detection_confidence),
                                            nms_threshold=0.3, top_k=5000)
            self._local.yunet = det
        return det

    def detect_face_in_frame(self, frame_bgr: np.ndarray) -> Optional[Tuple[float, float, float, float]]:
        """
        Detects primary face in frame.
        Returns normalized bounding box: (center_x, center_y, width, height) in range [0.0, 1.0],
        or None if no face detected.
        """
        h, w = frame_bgr.shape[:2]
        if h == 0 or w == 0:
            return None

        # 1. Try OpenCV YuNet
        if self._yunet is not None:
            try:
                self._yunet.setInputSize((w, h))
                _, faces = self._yunet.detect(frame_bgr)
                if faces is not None and len(faces) > 0:
                    best_face = None
                    best_score = -1.0
                    for f in faces:
                        fx, fy, fw, fh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
                        score = float(f[14]) if len(f) > 14 else 0.5
                        area = (fw * fh) / float(w * h)
                        metric = score * 0.7 + min(1.0, area * 4.0) * 0.3
                        if metric > best_score:
                            best_score = metric
                            best_face = (fx, fy, fw, fh)
                    if best_face:
                        fx, fy, fw, fh = best_face
                        cx = (fx + fw / 2.0) / float(w)
                        cy = (fy + fh / 2.0) / float(h)
                        return (
                            max(0.0, min(1.0, cx)),
                            max(0.0, min(1.0, cy)),
                            fw / float(w),
                            fh / float(h),
                        )
            except Exception as e:
                logger.debug(f"YuNet frame detection error: {e}")

        # 2. Try OpenCV Haar Cascade Fallback
        if self._cv_cascade is not None:
            try:
                import cv2
                gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
                faces = self._cv_cascade.detectMultiScale(
                    gray, scaleFactor=1.15, minNeighbors=4, minSize=(int(h * 0.08), int(h * 0.08))
                )
                if len(faces) > 0:
                    best_face = max(faces, key=lambda f: f[2] * f[3])
                    fx, fy, fw, fh = best_face
                    cx = (fx + fw / 2.0) / float(w)
                    cy = (fy + fh / 2.0) / float(h)
                    return (
                        max(0.0, min(1.0, cx)),
                        max(0.0, min(1.0, cy)),
                        float(fw) / float(w),
                        float(fh) / float(h),
                    )
            except Exception as e:
                logger.debug(f"OpenCV Cascade detection error: {e}")

        # 3. Try MediaPipe Fallback
        if self._mp_detector is not None:
            try:
                import cv2
                rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                results = self._mp_detector.process(rgb)
                if results and results.detections:
                    best_det = None
                    max_score = -1.0
                    for det in results.detections:
                        score = det.score[0] if det.score else 0.5
                        bb = det.location_data.relative_bounding_box
                        area = bb.width * bb.height
                        metric = score * 0.7 + min(1.0, area * 4.0) * 0.3
                        if metric > max_score:
                            max_score = metric
                            best_det = bb
                    if best_det:
                        cx = best_det.xmin + (best_det.width / 2.0)
                        cy = best_det.ymin + (best_det.height / 2.0)
                        return (
                            max(0.0, min(1.0, cx)),
                            max(0.0, min(1.0, cy)),
                            best_det.width,
                            best_det.height,
                        )
            except Exception as e:
                logger.debug(f"MediaPipe frame detection error: {e}")

        return None

    def scan_clip_faces(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        sample_fps: float = 2.0,  # ~1 frame per 0.5s of the clip
    ) -> Tuple[List[Tuple[float, float]], float, int, int]:
        """
        Scans video clip at sample_fps (~1 frame per 0.5s) and extracts smoothed speaker X positions.
        Returns:
            (smoothed_points, face_ratio, video_w, video_h)
            where face_ratio is the proportion of sampled frames containing a detected face.
        """
        try:
            import cv2
        except ImportError:
            logger.warning("OpenCV not installed; skipping face scan.")
            return [], 0.0, 1920, 1080

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            logger.warning(f"Could not open video file: {video_path}")
            return [], 0.0, 1920, 1080

        native_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        video_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
        video_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080

        start_frame = max(0, int(start_time * native_fps))
        end_frame = min(total_frames, int((start_time + duration) * native_fps))
        frame_step = max(1, int(native_fps / sample_fps))

        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        current_frame = start_frame

        raw_points: List[Tuple[float, float]] = []  # (rel_sec, norm_cx)
        total_samples = 0
        face_samples = 0
        prev_cx = 0.5  # default to center

        while current_frame < end_frame:
            ret, frame = cap.read()
            if not ret or frame is None:
                break

            total_samples += 1
            rel_sec = (current_frame - start_frame) / native_fps
            face_bb = self.detect_face_in_frame(frame)

            if face_bb:
                face_samples += 1
                cx = face_bb[0]
                prev_cx = cx
            else:
                cx = prev_cx  # hold last known position

            raw_points.append((rel_sec, cx))

            current_frame += frame_step
            cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame)

        cap.release()

        face_ratio = (face_samples / float(total_samples)) if total_samples > 0 else 0.0

        if not raw_points:
            return [], 0.0, video_w, video_h

        # Smooth trajectory with Exponential Moving Average (alpha=0.20 for smooth cinematic pan)
        smoothed_points: List[Tuple[float, float]] = []
        alpha = 0.20
        smoothed_cx = raw_points[0][1]

        for t, cx in raw_points:
            smoothed_cx = alpha * cx + (1.0 - alpha) * smoothed_cx
            smoothed_points.append((t, smoothed_cx))

        logger.info(
            f"Face scan: {face_samples}/{total_samples} samples had faces ({face_ratio*100:.1f}%). "
            f"Keyframes: {len(smoothed_points)} across {duration:.1f}s (source {video_w}x{video_h})."
        )
        return smoothed_points, face_ratio, video_w, video_h

    def generate_dynamic_crop_expression(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        video_width: int = 1920,
        video_height: int = 1080,
    ) -> Optional[str]:
        """
        Builds a dynamic FFmpeg crop expression that smoothly reframes the video to 9:16
        with active speaker tracking.
        
        Returns:
            Optional[str]: An FFmpeg crop parameter if valid, or None if:
              - Face ratio <= 40% (gameplay, trailers, b-roll)
              - Upscale > 1.5x (source height < 720p)
              - No faces detected
            When returning None, caller falls back to blurred_bg (never a plain center crop).
        """
        points, face_ratio, vw, vh = self.scan_clip_faces(
            video_path=video_path,
            start_time=start_time,
            duration=duration,
            sample_fps=2.0,  # ~1 frame per 0.5s of the clip
        )

        vw = vw or video_width or 1920
        vh = vh or video_height or 1080

        # Cap the upscale: if the crop would be scaled more than 1.5x (e.g. source height < 720p), fall back to blurred_bg
        upscale_factor = 1080.0 / float(vh) if vh > 0 else 2.0
        if vh < 720 or upscale_factor > 1.5:
            logger.info(
                f"Subject-tracking crop: Upscale factor {upscale_factor:.2f}x > 1.5x (source height {vh}p < 720p). "
                "Falling back to blurred_bg."
            )
            return None

        # If faces are found in <= 40% of samples (gameplay, trailers, b-roll), fall back to blurred_bg
        if face_ratio <= 0.40 or not points:
            logger.info(
                f"Subject-tracking crop: Face ratio {face_ratio*100:.1f}% <= 40% (b-roll, gameplay, or no faces). "
                "Falling back to blurred_bg."
            )
            return None

        # Target 9:16 dimensions
        crop_w = int(vh * (9.0 / 16.0))
        max_x = max(0, vw - crop_w)

        # Convert normalized center_x to pixel crop_x
        # crop_x = clamp(center_x * W - crop_w / 2, 0, max_x)
        pixel_points = []
        for t, norm_cx in points:
            ideal_x = norm_cx * vw - (crop_w / 2.0)
            clamped_x = max(0.0, min(float(max_x), ideal_x))
            pixel_points.append((round(t, 2), round(clamped_x, 1)))

        # If camera movement is minimal (< 60px variation), use stable fixed median X
        x_values = [p[1] for p in pixel_points]
        x_span = max(x_values) - min(x_values)
        if x_span < 60.0:
            median_x = round(float(np.median(x_values)), 1)
            logger.info(f"Face is stationary (span={x_span:.1f}px). Using locked crop at x={median_x}.")
            return f"crop={crop_w}:{vh}:{median_x}:0"

        # Build smooth piecewise linear expression for FFmpeg
        # Format: if(lte(t, t1), x0 + (x1-x0)*(t-t0)/(t1-t0), if(lte(t, t2), ...))
        # Subsample to at most 12 keyframes so the expression remains compact and fast
        if len(pixel_points) > 12:
            step = len(pixel_points) / 10.0
            reduced = [pixel_points[int(i * step)] for i in range(10)]
            if pixel_points[-1] not in reduced:
                reduced.append(pixel_points[-1])
            pixel_points = reduced

        # Construct nested IF expressions
        expr = f"{pixel_points[-1][1]}"
        for i in range(len(pixel_points) - 2, -1, -1):
            t0, x0 = pixel_points[i]
            t1, x1 = pixel_points[i + 1]
            dt = max(0.01, t1 - t0)
            linear_segment = f"{x0}+({x1}-{x0})*(t-{t0})/{dt:.2f}"
            expr = f"if(lte(t,{t1}),{linear_segment},{expr})"

        crop_filter = f"crop=w={crop_w}:h={vh}:x='min(max(0,{expr}),{max_x})':y=0"
        logger.info(f"Generated dynamic face-tracking crop filter with {len(pixel_points)} keyframes.")
        return crop_filter


# Global singleton instance
face_tracker = FaceTracker()
