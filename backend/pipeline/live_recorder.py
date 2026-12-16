"""
Whole-stream live recorder.

Records a live stream from "now" until it ends (or stop() is called) into 10-second MPEG-TS
segments named by wall-clock start time (seg_YYYYmmdd-HHMMSS.ts). Wall-clock names let chat
timestamps map straight onto video, survive FFmpeg restarts (HLS URLs expire after a few
hours), and let clips be cut from finished segments while recording continues.

Recording uses stream copy (no re-encode), so it is cheap enough to run for hours; the GPU
is used later when each clip is cut (NVENC) and rendered.
"""

import logging
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from pipeline.downloader import (
    get_ffmpeg_binary_path,
    is_nvenc_available,
    probe_live_status,
    resolve_live_stream_urls,
)

logger = logging.getLogger("autoshorts.live_recorder")

SEGMENT_SEC = 10
SEG_FMT = "seg_%Y%m%d-%H%M%S.ts"


def _seg_start(path: Path) -> float:
    return time.mktime(datetime.strptime(path.name, SEG_FMT).timetuple())


class LiveRecorder:
    def __init__(
        self,
        url: str,
        segments_dir: Path,
        max_quality: Optional[str] = "1080p",
        cookies_from_browser: Optional[str] = None,
        cookies_file: Optional[str] = None,
    ):
        self.url = url
        self.dir = Path(segments_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_quality = max_quality
        self.cookies_from_browser = cookies_from_browser
        self.cookies_file = cookies_file
        self.title = "Live Stream"
        self.started_at: Optional[float] = None
        self.ended = threading.Event()      # stream finished or stop() was called
        self.error: Optional[str] = None
        self._stop = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._ffmpeg = get_ffmpeg_binary_path() or "ffmpeg"

    # ------------------------------------------------------------------
    def start(self) -> None:
        """Resolves the stream synchronously (so errors surface immediately), then records in a thread."""
        res = resolve_live_stream_urls(self.url, self.max_quality, self.cookies_from_browser, self.cookies_file)
        self.title = res["title"]
        self._spawn(res)
        self.started_at = time.time()
        self._thread = threading.Thread(target=self._supervise, name="live-recorder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._terminate()
        if self._thread:
            self._thread.join(timeout=30)
        self.ended.set()

    # ------------------------------------------------------------------
    def _spawn(self, res: dict) -> None:
        # -copyts: keep each feed's broadcast timestamps. YouTube serves live video and audio as two
        # separate HLS feeds that FFmpeg joins at different points (measured 5 s apart); without
        # -copyts both are reset to 0 and the voice runs ahead of the lips by that gap.
        # Only for split feeds: a single muxed feed (Twitch, Kick) has no such gap, and there
        # -copyts keeps the timestamp jumps of stitched-in ad breaks, which wrecks the 10 s
        # segmenting (seen: a 233 s "60 s" cut, a 6 s one, and a moment with no video at all).
        cmd = [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
        if res.get("audio_url"):
            cmd += ["-copyts"]
        cmd += ["-i", res["video_url"]]
        if res.get("audio_url"):
            cmd += ["-i", res["audio_url"], "-map", "0:v:0", "-map", "1:a:0"]
        else:
            cmd += ["-map", "0:v:0?", "-map", "0:a:0?"]
        cmd += [
            "-c", "copy",
            "-f", "segment", "-segment_time", str(SEGMENT_SEC),
            "-reset_timestamps", "1", "-strftime", "1",
            str(self.dir / SEG_FMT),
        ]
        logger.info(f"[Recorder] Recording '{self.title}' into {self.dir}")
        # stderr goes to a file: an unread pipe would fill up over hours and freeze FFmpeg.
        self._log_path = self.dir / "ffmpeg_recorder.log"
        with open(self._log_path, "ab") as log:
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

    def _terminate(self) -> None:
        p = self._proc
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()

    def _supervise(self) -> None:
        """Restarts FFmpeg when it drops out while the stream is still live (expired HLS URL, network blip)."""
        failures = 0
        while not self._stop.is_set():
            rc = self._proc.wait() if self._proc else -1
            if self._stop.is_set():
                break
            err = ""
            try:
                err = self._log_path.read_bytes()[-300:].decode("utf-8", "replace").strip()
            except Exception:
                pass
            logger.warning(f"[Recorder] FFmpeg exited (code {rc}). {err}")
            live = probe_live_status(self.url, self.cookies_from_browser, self.cookies_file)
            if not live["is_live"]:
                logger.info("[Recorder] Stream is no longer live; recording finished.")
                break
            failures += 1
            if failures > 20:
                self.error = f"Recording kept failing: {err or 'FFmpeg exited'}"
                break
            self._stop.wait(min(30, 2 * failures))
            try:
                self._spawn(resolve_live_stream_urls(self.url, self.max_quality, self.cookies_from_browser, self.cookies_file))
            except Exception as e:
                logger.warning(f"[Recorder] Could not re-resolve stream: {e}")
        self.ended.set()

    # ------------------------------------------------------------------
    def segments(self) -> List[Tuple[Path, float, float]]:
        """
        Finished segments as (path, start_ts, end_ts), oldest first. While recording, the newest
        file is still being written and is excluded.
        """
        files = sorted(self.dir.glob("seg_*.ts"))
        out: List[Tuple[Path, float, float]] = []
        for i, f in enumerate(files):
            try:
                start = _seg_start(f)
            except ValueError:
                continue
            if i + 1 < len(files):
                end = min(_seg_start(files[i + 1]), start + SEGMENT_SEC * 3)
            elif self.ended.is_set():
                end = start + SEGMENT_SEC
            else:
                continue  # still being written
            out.append((f, start, end))
        return out

    def first_recorded_ts(self) -> Optional[float]:
        """Wall-clock start of the earliest segment on disk (the true start of the recording)."""
        files = sorted(self.dir.glob("seg_*.ts"))
        for f in files:
            try:
                return _seg_start(f)
            except ValueError:
                continue
        return None

    def recorded_until(self) -> float:
        segs = self.segments()
        return segs[-1][2] if segs else 0.0

    def cut(self, start_ts: float, end_ts: float, out_path: Path) -> Tuple[Path, float]:
        """
        Cuts [start_ts, end_ts) (wall-clock) into a frame-accurate MP4 starting at 0.
        Uses NVENC when available. Returns (path, duration).
        """
        segs = [s for s in self.segments() if s[2] > start_ts and s[1] < end_ts]
        if not segs:
            raise RuntimeError("No recorded video covers this moment yet")
        first_start = segs[0][1]
        offset = max(0.0, start_ts - first_start)
        duration = min(end_ts, segs[-1][2]) - max(start_ts, first_start)
        list_file = out_path.with_suffix(".txt")
        list_file.write_text("".join(f"file '{p.as_posix()}'\n" for p, _, _ in segs), encoding="utf-8")
        vcodec = ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"] if is_nvenc_available() \
            else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
        cmd = [
            self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-ss", f"{offset:.3f}", "-t", f"{duration:.3f}",
            *vcodec, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        list_file.unlink(missing_ok=True)
        if res.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"Clip cut failed: {res.stderr.strip()[-300:]}")
        try:
            from pipeline.video_processor import get_video_dimensions
            got = get_video_dimensions(str(out_path))[2]
            if got and abs(got - duration) > max(3.0, 0.25 * duration):
                logger.warning(f"[Recorder] Cut {out_path.name} is {got:.1f}s but {duration:.1f}s was asked: the "
                               f"recording's timestamps jumped here (ad break or stream hiccup)")
                duration = got
        except Exception:
            pass
        if out_path.stat().st_size < 50_000:
            # e.g. the disk filled up mid-write: a few hundred bytes that later steps choke on
            raise RuntimeError(f"Clip cut came out nearly empty ({out_path.stat().st_size} bytes). "
                               f"Is the disk full? Free some space on the drive with the Clips folder.")
        return out_path, round(duration, 2)

    def audio_wav(self, start_ts: float, end_ts: float, out_wav: Path):
        """16 kHz mono wav of [start_ts, end_ts) (wall clock). Returns the wall-clock time of its start or None."""
        segs = [s for s in self.segments() if s[2] > start_ts and s[1] < end_ts]
        if not segs:
            return None
        first_start = segs[0][1]
        offset = max(0.0, start_ts - first_start)
        list_file = out_wav.with_suffix(".txt")
        list_file.write_text("".join(f"file '{p.as_posix()}'\n" for p, _, _ in segs), encoding="utf-8")
        try:
            subprocess.run([self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
                            "-f", "concat", "-safe", "0", "-i", str(list_file), "-ss", f"{offset:.3f}",
                            "-t", f"{end_ts - max(start_ts, first_start):.3f}", "-vn", "-ac", "1", "-ar", "16000",
                            str(out_wav)], capture_output=True, timeout=120)
        finally:
            list_file.unlink(missing_ok=True)
        return max(start_ts, first_start) if out_wav.exists() else None

    def loudness(self, start_ts: float, end_ts: float):
        """(loudness dB every moment_finder.HOP s, wall-clock time of its first value) for a stretch."""
        from pipeline.moment_finder import loudness_db
        segs = [s for s in self.segments() if s[2] > start_ts and s[1] < end_ts]
        if not segs:
            return None, start_ts
        first_start = segs[0][1]
        offset = max(0.0, start_ts - first_start)
        list_file = self.dir / f"probe_{int(start_ts)}.txt"
        list_file.write_text("".join(f"file '{p.as_posix()}'\n" for p, _, _ in segs), encoding="utf-8")
        try:
            wav = self.dir / f"probe_{int(start_ts)}.wav"
            subprocess.run([self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
                            "-f", "concat", "-safe", "0", "-i", str(list_file), "-ss", f"{offset:.3f}",
                            "-t", f"{end_ts - max(start_ts, first_start):.3f}", "-vn", "-ac", "1", "-ar", "8000",
                            str(wav)], capture_output=True, timeout=120)
            db = loudness_db(str(wav)) if wav.exists() else None
            wav.unlink(missing_ok=True)
            return db, max(start_ts, first_start)
        finally:
            list_file.unlink(missing_ok=True)

    def delete_segments(self) -> int:
        """Removes the recorded segments (and the FFmpeg log) once every clip has been cut from them."""
        n = 0
        for f in list(self.dir.glob("seg_*.ts")) + list(self.dir.glob("*.log")) + list(self.dir.glob("*.txt")):
            try:
                f.unlink()
                n += 1
            except OSError:
                pass
        try:
            self.dir.rmdir()
        except OSError:
            pass
        logger.info(f"[Recorder] Deleted the stream recording ({n} files) in {self.dir}")
        return n

    def merge_full_recording(self, out_path: Path) -> Optional[Path]:
        """Joins every segment into one MP4 (stream copy) and deletes the segments on success."""
        segs = self.segments()
        if not segs:
            return None
        list_file = self.dir / "all_segments.txt"
        list_file.write_text("".join(f"file '{p.as_posix()}'\n" for p, _, _ in segs), encoding="utf-8")
        cmd = [
            self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy", "-movflags", "+faststart", str(out_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        list_file.unlink(missing_ok=True)
        if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            logger.warning(f"[Recorder] Could not merge full recording; segments kept in {self.dir}: {res.stderr[-300:]}")
            return None
        for p, _, _ in segs:
            p.unlink(missing_ok=True)
        try:
            self._log_path.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            self.dir.rmdir()
        except OSError:
            pass
        return out_path
