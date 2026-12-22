"""
Permanent clip library.

Every finished clip is moved into CLIPS_DIR (default O:\\ownclipping\\Clips) the moment it renders,
in a folder per job ("2026-11-16 19-21 GTA 5 The Final Drive"), next to a .json sidecar with its
metadata. Nothing here is ever deleted automatically: only delete_clip(), called when the user
deletes a clip in the app, removes files.

Because each clip is saved as soon as it is done, stopping a job, closing the app or restarting
the backend keeps every clip finished so far; on startup register_all() makes them playable again.
Live sessions also leave their full recording in the job's library folder.
"""

import json
import logging
import os
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import CLIPS_DIR

logger = logging.getLogger("autoshorts.clip_library")

_lock = threading.Lock()
_job_labels: Dict[str, str] = {}
_job_folders: Dict[str, Path] = {}


def _slug(text: str, max_len: int = 48) -> str:
    text = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:max_len].strip() or "clip"


def set_job_label(job_id: str, label: str) -> None:
    """Human name for the job's folder (video file name, stream title...). Later calls refine it
    until the folder has been created."""
    if label and job_id not in _job_folders:
        _job_labels[job_id] = _slug(label, 60)


def job_label(job_id: str) -> str:
    return _job_labels.get(job_id, "")


def job_folder(job_id: str) -> Path:
    with _lock:
        if job_id not in _job_folders:
            # After a restart: reuse the folder that already holds this job's clips.
            for sc in _sidecars():
                try:
                    if json.loads(sc.read_text(encoding="utf-8")).get("job_id") == job_id:
                        _job_folders[job_id] = sc.parent
                        return sc.parent
                except Exception:
                    continue
            # A finished live session with no clips left still has its folder (session.info):
            # a clip picked later on its timeline belongs there, next to the recording.
            for folder in CLIPS_DIR.iterdir() if CLIPS_DIR.exists() else []:
                info = folder / SESSION_INFO
                try:
                    if info.exists() and json.loads(info.read_text(encoding="utf-8")).get("job_id") == job_id:
                        _job_folders[job_id] = folder
                        return folder
                except Exception:
                    continue
            stamp = datetime.now().strftime("%Y-%m-%d %H-%M")
            name = f"{stamp} {_job_labels.get(job_id) or job_id[:8]}"
            folder = CLIPS_DIR / name
            folder.mkdir(parents=True, exist_ok=True)
            _job_folders[job_id] = folder
        # The folder can vanish while a live session still runs (e.g. its last clip was deleted,
        # which removes an empty folder): recreate it, or every later clip and the recording fail.
        _job_folders[job_id].mkdir(parents=True, exist_ok=True)
        return _job_folders[job_id]


def save_clip(job_id: str, clip_meta: Dict[str, Any], rendered_mp4: Path, c_num: int) -> Path:
    """Moves a finished clip into the library and writes its sidecar. Returns the new path."""
    folder = job_folder(job_id)
    base = f"clip_{c_num:02d} - {_slug(clip_meta.get('title') or 'clip')}"
    dest = folder / f"{base}.mp4"
    i = 2
    while dest.exists():
        dest = folder / f"{base} ({i}).mp4"
        i += 1
    shutil.move(str(rendered_mp4), str(dest))
    meta = {
        **clip_meta,
        "job_id": job_id,
        "job_label": _job_labels.get(job_id, ""),
        "file_path": str(dest),
        "folder": str(folder),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    sidecar = dest.with_suffix(".json")
    tmp = sidecar.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, sidecar)
    logger.info(f"Saved clip to library: {dest}")
    return dest


def save_recording(job_id: str, recording: Path) -> Optional[Path]:
    """Moves a live session's full recording into the job's library folder."""
    if not recording or not Path(recording).exists():
        return None
    dest = job_folder(job_id) / "full_recording.mp4"
    shutil.move(str(recording), str(dest))
    logger.info(f"Saved full recording to library: {dest}")
    return dest


def _sidecars() -> List[Path]:
    if not CLIPS_DIR.exists():
        return []
    return [p for p in CLIPS_DIR.rglob("*.json") if not p.name.endswith(".tmp")]


def list_clips() -> List[Dict[str, Any]]:
    clips = []
    for sc in _sidecars():
        try:
            meta = json.loads(sc.read_text(encoding="utf-8"))
        except Exception:
            continue
        mp4 = sc.with_suffix(".mp4")
        if not mp4.exists():
            continue
        meta["file_path"] = str(mp4)
        meta["folder"] = str(sc.parent)
        meta["size_bytes"] = mp4.stat().st_size
        _follow_moved_source(meta)
        clips.append(meta)
    clips.sort(key=lambda m: m.get("created_at", ""), reverse=True)
    return clips


def _follow_moved_source(meta: Dict[str, Any]) -> None:
    """The sidecar stores the edit source's full path. After the project folder was moved, the file
    is still in today's edit_sources folder under the same name."""
    src = (meta.get("edit") or {}).get("source")
    if src and not Path(src).exists():
        here = _edit_dir() / re.split(r"[\\/]", str(src))[-1]
        if here.exists():
            meta["edit"]["source"] = str(here)


def find(clip_id: str) -> Optional[Dict[str, Any]]:
    return next((c for c in list_clips() if c.get("id") == clip_id), None)


def delete_clip(clip_id: str) -> bool:
    """User-requested permanent delete of one clip (video + sidecar). Never called automatically."""
    meta = find(clip_id)
    if not meta:
        return False
    _delete_meta(meta)
    return True


def delete_all_clips(keep_jobs: Optional[set] = None) -> Dict[str, Any]:
    """User-requested (twice-confirmed) delete of every clip in the library. Clips of live sessions
    still recording (keep_jobs) are kept, and so are full stream recordings."""
    keep_jobs = keep_jobs or set()
    deleted, kept, failed = [], 0, []
    for meta in list_clips():   # one scan, not one per clip (549 clips = 549 scans otherwise)
        if meta.get("job_id") in keep_jobs:
            kept += 1
            continue
        try:
            _delete_meta(meta)
            deleted.append(meta["id"])
        except OSError as e:
            failed.append({"id": meta.get("id"), "title": meta.get("title"), "error": str(e)[:200]})
    logger.info(f"Delete all clips at the user's request: {len(deleted)} deleted, {kept} kept (live), "
                f"{len(failed)} failed")
    return {"deleted": deleted, "kept_live": kept, "failed": failed}


def _delete_meta(meta: Dict[str, Any]) -> None:
    clip_id = meta.get("id")
    mp4 = Path(meta["file_path"])
    mp4.unlink(missing_ok=True)
    if meta.get("thumbnail_path"):
        Path(meta["thumbnail_path"]).unlink(missing_ok=True)
    mp4.with_suffix(".json").unlink(missing_ok=True)
    src = (meta.get("edit") or {}).get("source")
    if src:
        Path(src).unlink(missing_ok=True)   # its kept original footage for editing
    folder = mp4.parent
    try:
        if folder != CLIPS_DIR and not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass
    logger.info(f"Deleted clip {clip_id} at the user's request: {mp4}")


def register_all(job_manager) -> int:
    """Repairs the library (see reconcile) and makes every clip streamable/downloadable again."""
    from api.schemas import ClipInfo
    with _lock:
        try:
            reconcile()
        except Exception as e:
            logger.warning(f"Clip library repair failed: {e}")
    n = 0
    for meta in list_clips():
        try:
            fields = {k: meta.get(k) for k in ClipInfo.model_fields if k in meta}
            job_manager.register_clip(ClipInfo(**fields), Path(meta["file_path"]))
            n += 1
        except Exception as e:
            logger.debug(f"Could not register library clip {meta.get('id')}: {e}")
    logger.info(f"Clip library: {n} clip(s) in {CLIPS_DIR}")
    return n


def import_existing_outputs() -> int:
    """
    One-time move of finished shorts made before the library existed (storage/output/<job>/
    clip_N.mp4, 1080x1920) into the Clips folder, so earlier clips show up in My Clips too.
    Raw source sections and intermediates are left alone. Runs at every startup.
    """
    import subprocess
    from core.config import OUTPUT_DIR

    # Runs at every startup: also rescues clips and stream recordings that a job could not move
    # into the library (e.g. its Clips folder had been removed mid-session).
    for rec in sorted(OUTPUT_DIR.glob("*/full_recording.mp4")):
        try:
            save_recording(rec.parent.name, rec)
        except Exception as e:
            logger.warning(f"Could not move {rec} into the library: {e}")
    # Exclusive lock: the dev server's reloader can start two processes at once.
    lock = CLIPS_DIR / ".importing"
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > 600:
            lock.unlink()   # left behind by a crash: it would block every later startup
    except OSError:
        pass
    try:
        os.close(os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return 0
    moved = 0
    for mp4 in sorted(OUTPUT_DIR.glob("*/clip_*.mp4")):
        if not re.fullmatch(r"clip_\d+", mp4.stem):
            continue
        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=width,height:format=duration", "-of", "json", str(mp4)],
                capture_output=True, text=True, timeout=20)
            info = json.loads(probe.stdout or "{}")
            st = (info.get("streams") or [{}])[0]
            if (st.get("width"), st.get("height")) != (1080, 1920):
                continue
            job_id = mp4.parent.name
            c_num = int(mp4.stem.split("_")[1])
            made = datetime.fromtimestamp(mp4.stat().st_mtime)
            _job_labels.setdefault(job_id, f"recovered clips {job_id[:8]}")
            job_folder(job_id)   # the folder that already holds this job's clips, else a new one
            meta = {
                "id": f"{job_id}_clip_{c_num}",
                "title": f"Clip {c_num}",
                "duration": round(float((info.get("format") or {}).get("duration") or 0), 1),
                "highlight_score": 0.0,
                "transcript": "",
                "video_url": f"/api/clips/{job_id}_clip_{c_num}/stream",
                "download_url": f"/api/clips/{job_id}_clip_{c_num}/download",
                "template": "unknown",
                "subtitle_style": "unknown",
            }
            dest = save_clip(job_id, meta, mp4, c_num)
            sc = dest.with_suffix(".json")
            data = json.loads(sc.read_text(encoding="utf-8"))
            data["created_at"] = made.isoformat(timespec="seconds")  # keep the original date
            sc.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            moved += 1
        except Exception as e:
            logger.warning(f"Could not import earlier clip {mp4}: {e}")
    lock.unlink(missing_ok=True)
    logger.info(f"Clip library: imported {moved} earlier clip(s) into {CLIPS_DIR}")
    return moved


def _probe_duration(mp4: Path) -> float:
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return round(float(out or 0), 1)
    except Exception:
        return 0.0


def reconcile() -> None:
    """
    Startup repair so the library always matches what is on disk. Never deletes a video.
      - a clip video without its .json (e.g. the app stopped between saving the video and its
        info) gets a new .json, so it shows up in My Clips;
      - a .json whose video is gone is removed;
      - a job whose clips ended up in two folders is merged into its oldest folder.
    """
    from core.config import OUTPUT_DIR
    if not CLIPS_DIR.exists():
        return
    known_jobs = [d.name for d in OUTPUT_DIR.iterdir() if d.is_dir()] if OUTPUT_DIR.exists() else []
    metas = {}
    for sc in _sidecars():
        try:
            metas[sc] = json.loads(sc.read_text(encoding="utf-8"))
        except Exception:
            continue
    used_ids = {m.get("id") for m in metas.values()}

    for sc, meta in list(metas.items()):
        if not sc.with_suffix(".mp4").exists():
            sc.unlink(missing_ok=True)
            metas.pop(sc)
            logger.info(f"Clip library: removed info file with no video: {sc.name}")

    for mp4 in CLIPS_DIR.rglob("*.mp4"):
        if mp4.name.startswith("full_recording") or mp4.with_suffix(".json").exists():
            continue
        sibling = next((m for s, m in metas.items() if s.parent == mp4.parent and m.get("job_id")), None)
        job_id = sibling["job_id"] if sibling else None
        if not job_id:
            tail = mp4.parent.name.split(" ")[-1]
            job_id = next((j for j in known_jobs if j.startswith(tail)), None) or _slug(mp4.parent.name, 40)
        m = re.match(r"clip_(\d+)", mp4.stem)
        c_num = int(m.group(1)) if m else 0
        clip_id = f"{job_id}_clip_{c_num}"
        n = 2
        while clip_id in used_ids:
            clip_id = f"{job_id}_clip_{c_num}_{n}"
            n += 1
        used_ids.add(clip_id)
        meta = {
            "id": clip_id, "title": f"Clip {c_num}", "duration": _probe_duration(mp4), "highlight_score": 0.0,
            "transcript": "", "video_url": f"/api/clips/{clip_id}/stream", "download_url": f"/api/clips/{clip_id}/download",
            "template": (sibling or {}).get("template", "unknown"), "subtitle_style": (sibling or {}).get("subtitle_style", "unknown"),
            "job_id": job_id, "job_label": (sibling or {}).get("job_label", ""),
            "file_path": str(mp4), "folder": str(mp4.parent),
            "created_at": datetime.fromtimestamp(mp4.stat().st_mtime).isoformat(timespec="seconds"),
        }
        sc = mp4.with_suffix(".json")
        sc.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        metas[sc] = meta
        logger.info(f"Clip library: restored info file for {mp4.name}")

    by_job: Dict[str, List[Path]] = {}
    for sc, meta in metas.items():
        by_job.setdefault(meta.get("job_id", ""), []).append(sc)
    for job_id, scs in by_job.items():
        folders = sorted({s.parent for s in scs}, key=lambda p: p.name)
        if not job_id or len(folders) < 2:
            continue
        keep = folders[0]
        for folder in folders[1:]:
            for f in list(folder.iterdir()):
                dest = keep / f.name
                i = 2
                while dest.exists():
                    dest = keep / f"{f.stem} ({i}){f.suffix}"
                    i += 1
                shutil.move(str(f), str(dest))
                if dest.suffix == ".json":
                    d = json.loads(dest.read_text(encoding="utf-8"))
                    d["folder"] = str(keep)
                    d["file_path"] = str(dest.with_suffix(".mp4"))
                    dest.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
            try:
                folder.rmdir()
            except OSError:
                pass
        logger.info(f"Clip library: merged {len(folders)} folders of job {job_id[:8]} into '{keep.name}'")



# ------------------------------------------------------------------------------
# Editing: each new clip keeps its unedited cut (storage/edit_sources, outside the library
# folder so library scans never see it) plus the inputs it was rendered with, in its sidecar.
# ------------------------------------------------------------------------------
def _edit_dir() -> Path:
    from core.config import STORAGE_DIR
    d = STORAGE_DIR / "edit_sources"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_sidecar(sidecar: Path, meta: Dict[str, Any]) -> None:
    tmp = sidecar.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, sidecar)


def save_edit_source(clip_id: str, clip_path: Path, edit_inputs: Dict[str, Any], *, src_video: str,
                     src_start: float, src_dur: float, cutter, pad_cut=None) -> Optional[Path]:
    """
    Cuts the moment into edit_sources and records it, with EDIT_PAD_SEC extra seconds on each
    side (as far as the source has them) so the trim handles can make the clip longer later.
    pad_cut(dest) -> seconds of padding before the clip: a live session cuts from its recording.
    The edit words stay relative to the clip start; pad_before says where that is in the source.
    """
    from core.config import EDIT_PAD_SEC
    dest = _edit_dir() / f"{re.sub(r'[^A-Za-z0-9_-]', '_', clip_id)}.mp4"
    src = Path(src_video)
    pad_before = 0.0
    if pad_cut is not None:
        try:
            pad_before = float(pad_cut(dest))
        except Exception as e:
            logger.warning(f"Padded edit source for {clip_id} failed ({e}); keeping the exact cut")
            pad_cut = None
    if pad_cut is None:
        if src.name.startswith("live_src_") and src_start <= 0.01:
            shutil.copy2(src, dest)          # a live clip's source is already exactly its cut
        else:
            start = max(0.0, src_start - EDIT_PAD_SEC)
            pad_before = src_start - start
            cutter(str(src), start, pad_before + src_dur + EDIT_PAD_SEC, dest)
    sidecar = Path(clip_path).with_suffix(".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    meta["edit"] = {**edit_inputs, "source": str(dest), "render_start": 0.0,
                    "pad_before": round(pad_before, 3), "source_dur": round(_probe_duration(dest) or 0.0, 3)}
    _write_sidecar(sidecar, meta)
    return dest


def edit_window(ed: Dict[str, Any]) -> List[float]:
    """Where the clip sits in its edit source, in source seconds: [start, end]."""
    pad = float(ed.get("pad_before") or 0.0)
    if ed.get("trim"):
        return [float(ed["trim"][0]), float(ed["trim"][1])]
    fw = ed.get("final_window")
    if fw:
        return [pad + float(fw[0]), pad + float(fw[0]) + float(fw[1])]
    return [pad, pad + float(ed.get("clip_dur") or 0.0)]


def update_meta(clip_id: str, fields: Dict[str, Any]) -> None:
    """Merges top-level fields into a clip's sidecar."""
    meta = find(clip_id)
    if not meta:
        return
    sidecar = Path(meta["file_path"]).with_suffix(".json")
    if sidecar.exists():
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        data.update(fields)
        _write_sidecar(sidecar, data)


def update_edit(clip_id: str, updates: Dict[str, Any]) -> None:
    """Merges fields into a clip's edit inputs (trim, Studio layers, words of the whole source)."""
    meta = find(clip_id)
    if not meta:
        return
    sidecar = Path(meta["file_path"]).with_suffix(".json")
    if not sidecar.exists():
        return
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    data["edit"] = {**(data.get("edit") or {}), **updates}
    _write_sidecar(sidecar, data)


def edit_info(clip_id: str) -> Optional[Dict[str, Any]]:
    meta = find(clip_id)
    if not meta:
        return None
    ed = meta.get("edit") or {}
    ok = bool(ed.get("source")) and Path(ed["source"]).exists()
    if ok and not ed.get("source_dur"):
        # clips from before the trim handles: measure the kept footage once (no extra seconds around it)
        dur = _probe_duration(Path(ed["source"]))
        if dur:
            ed["source_dur"] = dur
            ed.setdefault("pad_before", 0.0)
            try:
                update_edit(clip_id, {"source_dur": dur, "pad_before": ed["pad_before"]})
            except Exception as e:
                logger.debug(f"Could not store the footage length of {clip_id}: {e}")
    return {"meta": meta, "edit": ed if ok else None}


def replace_clip_render(old_meta: Dict[str, Any], new_mp4: Path, new_fields: Dict[str, Any],
                        settings: Dict[str, Any]) -> Path:
    """An edited render replaces the clip file in place; its sidecar keeps id, post and source."""
    dest = Path(old_meta["file_path"])
    # Move next to the clip first (may cross drives), then swap in atomically. ".part" is not
    # an .mp4, so a library scan running meanwhile never mistakes it for a clip.
    part = dest.with_suffix(".part")
    shutil.move(str(new_mp4), str(part))
    os.replace(str(part), str(dest))
    sidecar = dest.with_suffix(".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else dict(old_meta)
    for k in ("template", "subtitle_style", "duration", "style_reason", "low_quality_warning",
              "hook_caption", "alt_hooks", "post_title", "hashtags"):
        if k in new_fields:
            meta[k] = new_fields[k]
    if meta.get("edit"):
        meta["edit"]["settings"] = settings
    meta["edited_at"] = datetime.now().isoformat(timespec="seconds")
    _write_sidecar(sidecar, meta)
    # The thumbnail showed the old look: redraw it with the same words.
    try:
        from pipeline.post_writer import make_thumbnail
        thumb = dest.with_name(dest.stem + " - thumbnail.jpg")
        from core.config import POST_ASSETS
        if POST_ASSETS and meta.get("thumbnail_text"):
            make_thumbnail(dest, thumb, meta["thumbnail_text"], float(meta.get("duration") or 30))
    except Exception as e:
        logger.warning(f"Thumbnail refresh after edit failed: {e}")
    logger.info(f"Edited clip saved over {dest.name}")
    return dest



# ------------------------------------------------------------------------------
# Live sessions: a session folder holds its clips, full_recording.mp4 (kept by default) and
# session.info (JSON summary; not ".json", so library scans never take it for a clip).
# ------------------------------------------------------------------------------
SESSION_INFO = "session.info"


def save_session_info(job_id: str, info: Dict[str, Any]) -> Path:
    path = job_folder(job_id) / SESSION_INFO
    data = {**info, "job_id": job_id, "job_label": _job_labels.get(job_id, info.get("title", ""))}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def _session_folders() -> Dict[str, Path]:
    """job_id -> folder for every live session in the library."""
    out: Dict[str, Path] = {}
    if not CLIPS_DIR.exists():
        return out
    for folder in CLIPS_DIR.iterdir():
        if not folder.is_dir():
            continue
        info = folder / SESSION_INFO
        if info.exists():
            try:
                out[json.loads(info.read_text(encoding="utf-8"))["job_id"]] = folder
                continue
            except Exception:
                pass
        # older sessions: no info file, but a recording or chat-spike clips
        for sc in folder.glob("*.json"):
            try:
                m = json.loads(sc.read_text(encoding="utf-8"))
            except Exception:
                continue
            if m.get("source") == "chat_reaction" or (folder / "full_recording.mp4").exists():
                out.setdefault(m.get("job_id") or folder.name, folder)
                break
        else:
            if (folder / "full_recording.mp4").exists():
                out.setdefault(folder.name, folder)
    return out


def list_sessions() -> List[Dict[str, Any]]:
    """Completed live sessions with their clips and full recording, newest first."""
    clips = list_clips()
    sessions = []
    for job_id, folder in _session_folders().items():
        info: Dict[str, Any] = {}
        try:
            info = json.loads((folder / SESSION_INFO).read_text(encoding="utf-8"))
        except Exception:
            pass
        mine = [c for c in clips if c.get("job_id") == job_id or Path(c.get("folder", "")) == folder]
        rec = folder / "full_recording.mp4"
        recording = None
        if rec.exists():
            recording = {"size_bytes": rec.stat().st_size, "duration": _probe_duration(rec),
                         "file_path": str(rec),
                         "created_at": datetime.fromtimestamp(rec.stat().st_mtime).isoformat(timespec="seconds")}
        title = info.get("title") or info.get("job_label") or (mine[0].get("job_label") if mine else "") \
            or re.sub(r"^\d{4}-\d{2}-\d{2} \d{2}-\d{2} ", "", folder.name)
        started = info.get("started_at")
        sessions.append({
            "job_id": job_id, "title": title, "url": info.get("url", ""), "platform": info.get("platform", ""),
            "folder": str(folder), "started_at": started, "ended_at": info.get("ended_at"),
            "recorded_sec": info.get("recorded_sec"), "clip_count": len(mine),
            "clip_ids": [c["id"] for c in mine], "chat_messages": info.get("chat_messages"),
            "spikes_detected": info.get("spikes_detected"), "stop_reason": info.get("stop_reason", ""),
            "recording": recording,
            # session folders all start with "YYYY-MM-DD HH-MM", so the name sorts by date
            "sort": folder.name,
        })
    sessions.sort(key=lambda s: str(s["sort"]), reverse=True)
    return sessions


def session_recording(job_id: str) -> Optional[Path]:
    folder = _session_folders().get(job_id)
    rec = folder / "full_recording.mp4" if folder else None
    return rec if rec and rec.exists() else None


def _unlink_retry(path: Path, tries: int = 8) -> None:
    """Windows refuses to delete a file that is still open (a player finishing its last read):
    retry for a few seconds, then let PermissionError reach the caller."""
    import time
    for i in range(tries):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.5)


def delete_session_recording(job_id: str) -> bool:
    """User-requested: deletes only the full stream recording of a session (clips stay)."""
    rec = session_recording(job_id)
    if not rec:
        return False
    _unlink_retry(rec)
    logger.info(f"Deleted the stream recording of session {job_id} at the user's request: {rec}")
    return True


def delete_session(job_id: str) -> Dict[str, int]:
    """User-requested: deletes a whole session (every clip, their edit sources, the recording, the folder)."""
    folder = _session_folders().get(job_id)
    if not folder:
        return {"clips": 0, "recording": 0, "found": 0}
    n = 0
    for c in list_clips():
        if Path(c.get("folder", "")) == folder:
            if delete_clip(c["id"]):
                n += 1
    rec = folder / "full_recording.mp4"
    had_rec = int(rec.exists())
    _unlink_retry(rec)
    for f in list(folder.iterdir()) if folder.exists() else []:
        if f.suffix.lower() in (".info", ".jpg", ".tmp", ".part"):
            f.unlink(missing_ok=True)
    try:
        folder.rmdir()
    except OSError:
        pass
    logger.info(f"Deleted session {job_id} at the user's request: {n} clip(s), recording={bool(had_rec)}")
    return {"clips": n, "recording": had_rec, "found": 1}
