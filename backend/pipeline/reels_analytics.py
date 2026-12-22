"""
Phase 1 & R2: Instagram Reels Analytics, Local Content Analysis SQLite/CSV persistence,
Top/Bottom Feature Report, Fail-Closed RULES.md Management, and Training Readiness.

Pulls official Instagram Graph API insights (via social_insights), persists metrics and
local FFmpeg+Whisper content features in SQLite + CSV, compares top vs. bottom Reels across
hook, transcript, cuts/min, length, caption density, loudness, music, silence, and posting
time, and updates ONLY the delimited "Suggested (needs approval)" section of RULES.md once
at least 10 Reels have 48h+ of post-publish data.
"""
from __future__ import annotations

import json
import csv
import hashlib
import logging
import os
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.config import (
    IG_MIN_ELIGIBLE_REELS,
    IG_MIN_REEL_AGE_HOURS,
    RULES_MD_PATH,
    SAMPLES_DIR,
    STORAGE_DIR,
    ensure_samples_dirs,
)

logger = logging.getLogger("autoshorts.reels_analytics")

ANALYTICS_DB_PATH = STORAGE_DIR / "reels_analytics.db"
ANALYTICS_CSV_PATH = STORAGE_DIR / "reels_analytics.csv"

SUGGESTED_START = "<!-- BEGIN_SUGGESTED_RULES -->"
SUGGESTED_END = "<!-- END_SUGGESTED_RULES -->"
SUGGESTED_HEADING_RE = re.compile(r"^##\s+Suggested\s*\(needs approval\)\s*$", re.M | re.I)

CSV_COLUMNS = [
    "post_id",
    "account_id",
    "account",
    "clip_id",
    "url",
    "title",
    "hook",
    "hook_type",
    "caption_style",
    "hashtag_count",
    "duration_sec",
    "length_bucket",
    "published_at",
    "posting_hour",
    "posting_weekday",
    "age_hours",
    "eligible_48h",
    "views",
    "reach",
    "watch_time_sec",
    "avg_watch_sec",
    "shares",
    "saved",
    "likes",
    "comments",
    "performance_score",
    "synced_at",
]

CONTENT_CSV_COLUMNS = [
    "hook_text",
    "transcript",
    "word_count",
    "cuts_per_minute",
    "length_seconds",
    "caption_density",
    "loudness_lufs",
    "music_present",
    "music_confidence",
    "silence_ratio",
    "language",
    "local_file_path",
    "source_video_path",
    "file_origin",
    "analyzed_at",
    "analysis_error",
]

ALL_CSV_COLUMNS = CSV_COLUMNS + CONTENT_CSV_COLUMNS

CONTENT_ANALYSIS_FIELDS = (
    "clip_id",
    "local_file_path",
    "source_video_path",
    "file_origin",
    "hook_text",
    "transcript",
    "word_count",
    "cuts_per_minute",
    "length_seconds",
    "caption_density",
    "loudness_lufs",
    "music_present",
    "music_confidence",
    "silence_ratio",
    "language",
    "analyzed_at",
)


def _db_path() -> Path:
    return STORAGE_DIR / "reels_analytics.db"


def _csv_path() -> Path:
    return STORAGE_DIR / "reels_analytics.csv"


def _rules_path() -> Path:
    env_p = os.getenv("RULES_MD_PATH")
    if env_p:
        return Path(env_p).resolve()
    return RULES_MD_PATH


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    p = Path(db_path or _db_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reels_metrics (
            post_id TEXT PRIMARY KEY,
            account_id TEXT,
            account TEXT,
            clip_id TEXT,
            url TEXT,
            title TEXT,
            caption TEXT,
            hook TEXT,
            hook_type TEXT,
            caption_style TEXT,
            hashtag_count INTEGER,
            duration_sec REAL,
            length_bucket TEXT,
            published_at TEXT,
            posting_hour INTEGER,
            posting_weekday TEXT,
            age_hours REAL,
            eligible_48h INTEGER,
            views INTEGER,
            reach INTEGER,
            watch_time_sec REAL,
            avg_watch_sec REAL,
            shares INTEGER,
            saved INTEGER,
            likes INTEGER,
            comments INTEGER,
            performance_score REAL,
            synced_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reels_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id TEXT NOT NULL,
            synced_at TEXT NOT NULL,
            views INTEGER,
            reach INTEGER,
            watch_time_sec REAL,
            avg_watch_sec REAL,
            shares INTEGER,
            saved INTEGER,
            likes INTEGER,
            comments INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reels_content_analysis (
            post_id TEXT PRIMARY KEY,
            clip_id TEXT,
            local_file_path TEXT,
            source_video_path TEXT,
            file_origin TEXT,
            hook_text TEXT,
            transcript TEXT,
            word_count INTEGER,
            cuts_per_minute REAL,
            length_seconds REAL,
            caption_density REAL,
            loudness_lufs REAL,
            music_present INTEGER,
            music_confidence REAL,
            silence_ratio REAL,
            language TEXT,
            analyzed_at TEXT NOT NULL,
            error TEXT
        )
        """
    )
    conn.commit()
    return conn


# ------------------------------------------------------------------------------
# Feature classification & scoring
# ------------------------------------------------------------------------------
def classify_hook_type(text: Optional[str]) -> str:
    s = (text or "").strip()
    if not s:
        return "none"
    low = s.lower()
    if "?" in s or re.match(r"^(why|how|what|who|when|where|would you|can you|did you)\b", low):
        return "question"
    if re.search(r"\b(pov|bro|nobody|when you)\b", low):
        return "pov_bro"
    if re.search(r"\b(wait|watch|ending|secret|turns out|regret|unexpected)\b", low):
        return "suspense_wait"
    if "!" in s or re.search(r"\b(no way|crazy|insane|unbelievable|omg|wtf|mind[- ]blowing)\b", low):
        return "shock_reaction"
    return "statement"


def classify_caption_style(caption: Optional[str]) -> Tuple[str, int]:
    cap = (caption or "").strip()
    tags = re.findall(r"#\w+", cap)
    if not cap:
        return "none", 0
    no_tags = re.sub(r"#\w+", "", cap).strip()
    lines = [ln.strip() for ln in no_tags.splitlines() if ln.strip()]
    low = no_tags.lower()
    if "?" in no_tags or any(k in low for k in ("comment", "follow", "save this", "share this", "tag ", "let me know")):
        return "cta_question", len(tags)
    if len(lines) >= 2 or len(no_tags) >= 100:
        return "story_multiline", len(tags)
    if len(tags) >= 6 and len(no_tags) < 60:
        return "hashtag_heavy", len(tags)
    return "short_punchy", len(tags)


def classify_length_bucket(duration_sec: Optional[float]) -> str:
    if duration_sec is None:
        return "unknown"
    d = float(duration_sec)
    if d < 15.0:
        return "short (<15s)"
    if d <= 30.0:
        return "medium (15-30s)"
    return "long (>30s)"


def parse_published_time(
    published_at: Optional[str],
    now: Optional[datetime] = None,
) -> Tuple[Optional[int], Optional[str], Optional[float]]:
    if not published_at:
        return None, None, None
    s = str(published_at).strip()
    m = re.match(r"^(.*T\d{2}:\d{2}:\d{2})([+-]\d{2})(\d{2})$", s)
    if m:
        s = f"{m.group(1)}{m.group(2)}:{m.group(3)}"
    elif s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None, None, None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    age_hours = max(0.0, (ref - dt.astimezone(timezone.utc)).total_seconds() / 3600.0)
    local_dt = dt.astimezone()
    return local_dt.hour, local_dt.strftime("%A"), round(age_hours, 2)


def compute_performance_score(row: Dict[str, Any]) -> float:
    views = float(row.get("views") or 0)
    reach = float(row.get("reach") or 0)
    avg_watch = float(row.get("avg_watch_sec") if row.get("avg_watch_sec") is not None else (row.get("avg_view_sec") or 0))
    shares = float(row.get("shares") or 0)
    saved = float(row.get("saved") or 0)
    comments = float(row.get("comments") or 0)
    likes = float(row.get("likes") or 0)
    score = (
        views * 1.0
        + reach * 0.5
        + avg_watch * 25.0
        + shares * 40.0
        + saved * 35.0
        + comments * 20.0
        + likes * 5.0
    )
    return round(score, 2)


def _enrich_item(item: Dict[str, Any], synced_at: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    caption = (item.get("caption") or item.get("title") or "").strip()
    hook = (item.get("hook") or item.get("title") or "").strip()
    hook_type = classify_hook_type(hook)
    caption_style, tag_count = classify_caption_style(caption)
    dur = item.get("duration_sec")
    dur_val = round(float(dur), 2) if dur is not None else None
    length_bucket = classify_length_bucket(dur_val)
    hour, weekday, age_h = parse_published_time(item.get("published_at"), now=now)
    eligible = 1 if (age_h is not None and age_h >= IG_MIN_REEL_AGE_HOURS) else 0
    avg_watch = item.get("avg_view_sec")
    watch_sec = item.get("watch_time_sec")
    if watch_sec is None and item.get("watch_minutes") is not None:
        watch_sec = round(float(item["watch_minutes"]) * 60.0, 2)
    row = {
        "post_id": str(item["post_id"]),
        "account_id": item.get("account_id"),
        "account": item.get("account"),
        "clip_id": item.get("clip_id"),
        "url": item.get("url"),
        "title": item.get("title"),
        "caption": caption,
        "hook": hook or None,
        "hook_type": hook_type,
        "caption_style": caption_style,
        "hashtag_count": tag_count,
        "duration_sec": dur_val,
        "length_bucket": length_bucket,
        "published_at": item.get("published_at"),
        "posting_hour": hour,
        "posting_weekday": weekday,
        "age_hours": age_h,
        "eligible_48h": eligible,
        "views": item.get("views"),
        "reach": item.get("reach"),
        "watch_time_sec": watch_sec,
        "avg_watch_sec": avg_watch,
        "shares": item.get("shares"),
        "saved": item.get("saved"),
        "likes": item.get("likes"),
        "comments": item.get("comments"),
        "synced_at": synced_at,
    }
    row["performance_score"] = compute_performance_score(row)
    return row


# ------------------------------------------------------------------------------
# Content Analysis Persistence (SQLite)
# ------------------------------------------------------------------------------
def _normalize_analysis_row(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    if out.get("music_present") is not None:
        out["music_present"] = bool(out["music_present"])
    return out


def save_content_analysis(
    record: Dict[str, Any],
    *,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Upserts one reel's local content analysis into reels_content_analysis."""
    post_id = str(record.get("post_id") or "").strip()
    if not post_id:
        raise ValueError("post_id is required for save_content_analysis")

    analyzed_at = str(record.get("analyzed_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    music_val = None if record.get("music_present") is None else (1 if record.get("music_present") else 0)
    params = {
        "post_id": post_id,
        "clip_id": record.get("clip_id"),
        "local_file_path": record.get("local_file_path"),
        "source_video_path": record.get("source_video_path"),
        "file_origin": record.get("file_origin"),
        "hook_text": record.get("hook_text"),
        "transcript": record.get("transcript"),
        "word_count": record.get("word_count"),
        "cuts_per_minute": record.get("cuts_per_minute"),
        "length_seconds": record.get("length_seconds"),
        "caption_density": record.get("caption_density"),
        "loudness_lufs": record.get("loudness_lufs"),
        "music_present": music_val,
        "music_confidence": record.get("music_confidence"),
        "silence_ratio": record.get("silence_ratio"),
        "language": record.get("language"),
        "analyzed_at": analyzed_at,
        "error": record.get("error"),
    }

    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO reels_content_analysis (
                post_id, clip_id, local_file_path, source_video_path, file_origin,
                hook_text, transcript, word_count, cuts_per_minute, length_seconds,
                caption_density, loudness_lufs, music_present, music_confidence,
                silence_ratio, language, analyzed_at, error
            ) VALUES (
                :post_id, :clip_id, :local_file_path, :source_video_path, :file_origin,
                :hook_text, :transcript, :word_count, :cuts_per_minute, :length_seconds,
                :caption_density, :loudness_lufs, :music_present, :music_confidence,
                :silence_ratio, :language, :analyzed_at, :error
            )
            ON CONFLICT(post_id) DO UPDATE SET
                clip_id=COALESCE(excluded.clip_id, reels_content_analysis.clip_id),
                local_file_path=COALESCE(excluded.local_file_path, reels_content_analysis.local_file_path),
                source_video_path=COALESCE(excluded.source_video_path, reels_content_analysis.source_video_path),
                file_origin=COALESCE(excluded.file_origin, reels_content_analysis.file_origin),
                hook_text=excluded.hook_text,
                transcript=excluded.transcript,
                word_count=excluded.word_count,
                cuts_per_minute=excluded.cuts_per_minute,
                length_seconds=excluded.length_seconds,
                caption_density=excluded.caption_density,
                loudness_lufs=excluded.loudness_lufs,
                music_present=excluded.music_present,
                music_confidence=excluded.music_confidence,
                silence_ratio=excluded.silence_ratio,
                language=excluded.language,
                analyzed_at=excluded.analyzed_at,
                error=excluded.error
            """,
            params,
        )
        conn.commit()
        row = conn.execute("SELECT * FROM reels_content_analysis WHERE post_id = ?", (post_id,)).fetchone()
        return _normalize_analysis_row(dict(row))
    finally:
        conn.close()


def get_content_analysis(post_id: str, *, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    p = Path(db_path or _db_path())
    if not p.exists():
        return None
    conn = _connect(p)
    try:
        row = conn.execute("SELECT * FROM reels_content_analysis WHERE post_id = ?", (str(post_id),)).fetchone()
        return _normalize_analysis_row(dict(row)) if row else None
    finally:
        conn.close()


def list_content_analysis(*, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    p = Path(db_path or _db_path())
    if not p.exists():
        return []
    conn = _connect(p)
    try:
        rows = conn.execute("SELECT * FROM reels_content_analysis ORDER BY analyzed_at DESC").fetchall()
        return [_normalize_analysis_row(dict(r)) for r in rows]
    finally:
        conn.close()


def list_analysis_joined(*, db_path: Optional[Path] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Returns all reels_content_analysis rows left-joined with reels_metrics (and synced reels missing analysis)."""
    p = Path(db_path or _db_path())
    if not p.exists():
        return []
    metrics_rows = load_saved_reels(db_path=p, now=now)
    metrics_ids = {str(r["post_id"]) for r in metrics_rows}
    analyses = list_content_analysis(db_path=p)
    out = list(metrics_rows)
    for a in analyses:
        if str(a["post_id"]) not in metrics_ids:
            rec = dict(a)
            rec["analysis_error"] = rec.pop("error", None)
            out.append(rec)
    return out


# ------------------------------------------------------------------------------
# Persistence (SQLite + CSV)
# ------------------------------------------------------------------------------
_JOINED_SELECT = """
    SELECT
        rm.*,
        COALESCE(rm.clip_id, rca.clip_id) AS clip_id,
        rca.local_file_path AS local_file_path,
        rca.source_video_path AS source_video_path,
        rca.file_origin AS file_origin,
        rca.hook_text AS hook_text,
        rca.transcript AS transcript,
        rca.word_count AS word_count,
        rca.cuts_per_minute AS cuts_per_minute,
        rca.length_seconds AS length_seconds,
        rca.caption_density AS caption_density,
        rca.loudness_lufs AS loudness_lufs,
        rca.music_present AS music_present,
        rca.music_confidence AS music_confidence,
        rca.silence_ratio AS silence_ratio,
        rca.language AS language,
        rca.analyzed_at AS analyzed_at,
        rca.error AS analysis_error
    FROM reels_metrics rm
    LEFT JOIN reels_content_analysis rca ON rm.post_id = rca.post_id
    ORDER BY rm.published_at DESC, rm.synced_at DESC
"""


def _normalize_joined_row(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    if out.get("music_present") is not None:
        out["music_present"] = bool(out["music_present"])
    return out


def save_analytics(
    items: Sequence[Dict[str, Any]],
    *,
    db_path: Optional[Path] = None,
    csv_path: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Persists Instagram Reels insights to local SQLite and exports CSV."""
    ref = now or datetime.now(timezone.utc)
    synced_at = ref.isoformat(timespec="seconds")
    enriched = [_enrich_item(it, synced_at=synced_at, now=ref) for it in items if it.get("post_id")]

    conn = _connect(db_path)
    try:
        for r in enriched:
            conn.execute(
                """
                INSERT INTO reels_metrics (
                    post_id, account_id, account, clip_id, url, title, caption, hook,
                    hook_type, caption_style, hashtag_count, duration_sec, length_bucket,
                    published_at, posting_hour, posting_weekday, age_hours, eligible_48h,
                    views, reach, watch_time_sec, avg_watch_sec, shares, saved, likes,
                    comments, performance_score, synced_at
                ) VALUES (
                    :post_id, :account_id, :account, :clip_id, :url, :title, :caption, :hook,
                    :hook_type, :caption_style, :hashtag_count, :duration_sec, :length_bucket,
                    :published_at, :posting_hour, :posting_weekday, :age_hours, :eligible_48h,
                    :views, :reach, :watch_time_sec, :avg_watch_sec, :shares, :saved, :likes,
                    :comments, :performance_score, :synced_at
                )
                ON CONFLICT(post_id) DO UPDATE SET
                    account_id=excluded.account_id,
                    account=excluded.account,
                    clip_id=COALESCE(excluded.clip_id, reels_metrics.clip_id),
                    url=COALESCE(excluded.url, reels_metrics.url),
                    title=COALESCE(excluded.title, reels_metrics.title),
                    caption=COALESCE(excluded.caption, reels_metrics.caption),
                    hook=COALESCE(excluded.hook, reels_metrics.hook),
                    hook_type=excluded.hook_type,
                    caption_style=excluded.caption_style,
                    hashtag_count=excluded.hashtag_count,
                    duration_sec=COALESCE(excluded.duration_sec, reels_metrics.duration_sec),
                    length_bucket=CASE WHEN excluded.duration_sec IS NOT NULL THEN excluded.length_bucket ELSE reels_metrics.length_bucket END,
                    published_at=COALESCE(excluded.published_at, reels_metrics.published_at),
                    posting_hour=COALESCE(excluded.posting_hour, reels_metrics.posting_hour),
                    posting_weekday=COALESCE(excluded.posting_weekday, reels_metrics.posting_weekday),
                    age_hours=excluded.age_hours,
                    eligible_48h=excluded.eligible_48h,
                    views=COALESCE(excluded.views, reels_metrics.views),
                    reach=COALESCE(excluded.reach, reels_metrics.reach),
                    watch_time_sec=COALESCE(excluded.watch_time_sec, reels_metrics.watch_time_sec),
                    avg_watch_sec=COALESCE(excluded.avg_watch_sec, reels_metrics.avg_watch_sec),
                    shares=COALESCE(excluded.shares, reels_metrics.shares),
                    saved=COALESCE(excluded.saved, reels_metrics.saved),
                    likes=COALESCE(excluded.likes, reels_metrics.likes),
                    comments=COALESCE(excluded.comments, reels_metrics.comments),
                    performance_score=excluded.performance_score,
                    synced_at=excluded.synced_at
                """,
                r,
            )
            conn.execute(
                """
                INSERT INTO reels_snapshots (
                    post_id, synced_at, views, reach, watch_time_sec, avg_watch_sec,
                    shares, saved, likes, comments
                ) VALUES (
                    :post_id, :synced_at, :views, :reach, :watch_time_sec, :avg_watch_sec,
                    :shares, :saved, :likes, :comments
                )
                """,
                r,
            )
        conn.commit()
        rows = [_normalize_joined_row(dict(row)) for row in conn.execute(_JOINED_SELECT).fetchall()]
    finally:
        conn.close()

    export_csv(rows, csv_path=csv_path)
    return rows


def load_saved_reels(db_path: Optional[Path] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    p = Path(db_path or _db_path())
    if not p.exists():
        return []
    conn = _connect(p)
    try:
        rows = [_normalize_joined_row(dict(row)) for row in conn.execute(_JOINED_SELECT).fetchall()]
    finally:
        conn.close()
    ref = now or datetime.now(timezone.utc)
    for r in rows:
        hour, weekday, age_h = parse_published_time(r.get("published_at"), now=ref)
        if age_h is not None:
            r["age_hours"] = age_h
            r["eligible_48h"] = 1 if age_h >= IG_MIN_REEL_AGE_HOURS else 0
            r["posting_hour"] = r.get("posting_hour") if r.get("posting_hour") is not None else hour
            r["posting_weekday"] = r.get("posting_weekday") or weekday
    return rows


def _attach_content_analysis(
    rows: Sequence[Dict[str, Any]],
    *,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    p = Path(db_path or _db_path())
    by_id: Dict[str, Dict[str, Any]] = {}
    if p.exists():
        for a in list_content_analysis(db_path=p):
            by_id[str(a["post_id"])] = a
    out: List[Dict[str, Any]] = []
    for row in rows:
        r = dict(row)
        pid = str(r.get("post_id") or "")
        a = by_id.get(pid)
        if a:
            for k in CONTENT_ANALYSIS_FIELDS:
                if r.get(k) is None and a.get(k) is not None:
                    r[k] = a[k]
            if "analysis_error" not in r and a.get("error") is not None:
                r["analysis_error"] = a["error"]
        if r.get("music_present") is not None:
            r["music_present"] = bool(r["music_present"])
        out.append(r)
    return out


def export_csv(rows: Sequence[Dict[str, Any]], csv_path: Optional[Path] = None) -> Path:
    dest = Path(csv_path or _csv_path())
    dest.parent.mkdir(parents=True, exist_ok=True)
    enriched = _attach_content_analysis(rows)
    tmp = dest.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ALL_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in enriched:
            writer.writerow(r)
    tmp.replace(dest)
    return dest


# ------------------------------------------------------------------------------
# Report generation (Top vs Bottom + Content Feature Insights)
# ------------------------------------------------------------------------------
def _mode(values: Sequence[Any], skip: Sequence[Any] = ("none", "unknown", None, "")) -> Optional[Any]:
    filtered = [v for v in values if v not in skip]
    if not filtered:
        return None
    return Counter(filtered).most_common(1)[0][0]


def _avg(values: Sequence[Optional[float]], digits: int = 2) -> Optional[float]:
    nums = [float(v) for v in values if v is not None]
    return round(sum(nums) / len(nums), digits) if nums else None


def _is_analyzed(row: Dict[str, Any]) -> bool:
    return bool(row.get("analyzed_at")) and not row.get("analysis_error") and not row.get("error")


def _summarize_group(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {
            "count": 0,
            "common_hook_type": None,
            "hook_types": {},
            "avg_duration_sec": None,
            "common_length_bucket": None,
            "common_caption_style": None,
            "avg_hashtag_count": None,
            "common_posting_hours": [],
            "common_posting_weekdays": [],
            "avg_views": None,
            "avg_reach": None,
            "avg_watch_sec": None,
            "avg_shares": None,
            "avg_saved": None,
            "avg_comments": None,
        }
    hours = [r["posting_hour"] for r in rows if r.get("posting_hour") is not None]
    weekdays = [r["posting_weekday"] for r in rows if r.get("posting_weekday")]
    return {
        "count": len(rows),
        "common_hook_type": _mode([r.get("hook_type") for r in rows]),
        "hook_types": dict(Counter(r.get("hook_type") or "none" for r in rows)),
        "avg_duration_sec": _avg([r.get("duration_sec") for r in rows]),
        "common_length_bucket": _mode([r.get("length_bucket") for r in rows]),
        "common_caption_style": _mode([r.get("caption_style") for r in rows]),
        "avg_hashtag_count": _avg([r.get("hashtag_count") for r in rows]),
        "common_posting_hours": [h for h, _ in Counter(hours).most_common(3)],
        "common_posting_weekdays": [w for w, _ in Counter(weekdays).most_common(2)],
        "avg_views": _avg([r.get("views") for r in rows]),
        "avg_reach": _avg([r.get("reach") for r in rows]),
        "avg_watch_sec": _avg([r.get("avg_watch_sec") for r in rows]),
        "avg_shares": _avg([r.get("shares") for r in rows]),
        "avg_saved": _avg([r.get("saved") for r in rows]),
        "avg_comments": _avg([r.get("comments") for r in rows]),
    }


def _summarize_content_features(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    analyzed = [r for r in rows if _is_analyzed(r)]
    if not analyzed:
        return {
            "analyzed_count": 0,
            "sample_hooks": [],
            "avg_hook_words": None,
            "avg_word_count": None,
            "avg_transcript_chars": None,
            "avg_cuts_per_minute": None,
            "avg_length_seconds": None,
            "avg_caption_density": None,
            "avg_loudness_lufs": None,
            "music_present_rate": None,
            "avg_music_confidence": None,
            "avg_silence_ratio": None,
        }
    hooks = [str(r.get("hook_text") or "").strip() for r in analyzed if str(r.get("hook_text") or "").strip()]
    music_vals = [1.0 if r.get("music_present") else 0.0 for r in analyzed if r.get("music_present") is not None]
    return {
        "analyzed_count": len(analyzed),
        "sample_hooks": hooks[:3],
        "avg_hook_words": _avg([len(str(r.get("hook_text") or "").split()) for r in analyzed]),
        "avg_word_count": _avg([r.get("word_count") for r in analyzed]),
        "avg_transcript_chars": _avg([len(str(r.get("transcript") or "")) for r in analyzed]),
        "avg_cuts_per_minute": _avg([r.get("cuts_per_minute") for r in analyzed]),
        "avg_length_seconds": _avg([r.get("length_seconds") for r in analyzed]),
        "avg_caption_density": _avg([r.get("caption_density") for r in analyzed], digits=3),
        "avg_loudness_lufs": _avg([r.get("loudness_lufs") for r in analyzed]),
        "music_present_rate": round(sum(music_vals) / len(music_vals), 3) if music_vals else None,
        "avg_music_confidence": _avg([r.get("music_confidence") for r in analyzed], digits=3),
        "avg_silence_ratio": _avg([r.get("silence_ratio") for r in analyzed], digits=3),
    }


def _delta(a: Optional[float], b: Optional[float], digits: int = 2) -> Optional[float]:
    if a is None or b is None:
        return None
    return round(a - b, digits)


def _build_feature_comparisons(top_f: Dict[str, Any], bot_f: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "hook_text": {
            "top_samples": top_f["sample_hooks"],
            "bottom_samples": bot_f["sample_hooks"],
            "top_avg_words": top_f["avg_hook_words"],
            "bottom_avg_words": bot_f["avg_hook_words"],
        },
        "transcript": {
            "top_avg_word_count": top_f["avg_word_count"],
            "bottom_avg_word_count": bot_f["avg_word_count"],
            "top_avg_chars": top_f["avg_transcript_chars"],
            "bottom_avg_chars": bot_f["avg_transcript_chars"],
        },
        "cuts_per_minute": {
            "top_avg": top_f["avg_cuts_per_minute"],
            "bottom_avg": bot_f["avg_cuts_per_minute"],
            "delta": _delta(top_f["avg_cuts_per_minute"], bot_f["avg_cuts_per_minute"]),
        },
        "length_seconds": {
            "top_avg": top_f["avg_length_seconds"],
            "bottom_avg": bot_f["avg_length_seconds"],
            "delta": _delta(top_f["avg_length_seconds"], bot_f["avg_length_seconds"]),
        },
        "caption_density": {
            "top_avg": top_f["avg_caption_density"],
            "bottom_avg": bot_f["avg_caption_density"],
            "delta": _delta(top_f["avg_caption_density"], bot_f["avg_caption_density"], digits=3),
        },
        "loudness_lufs": {
            "top_avg": top_f["avg_loudness_lufs"],
            "bottom_avg": bot_f["avg_loudness_lufs"],
            "delta": _delta(top_f["avg_loudness_lufs"], bot_f["avg_loudness_lufs"]),
        },
        "music_present": {
            "top_rate": top_f["music_present_rate"],
            "bottom_rate": bot_f["music_present_rate"],
            "top_avg_confidence": top_f["avg_music_confidence"],
            "bottom_avg_confidence": bot_f["avg_music_confidence"],
            "delta": _delta(top_f["music_present_rate"], bot_f["music_present_rate"], digits=3),
        },
        "silence_ratio": {
            "top_avg": top_f["avg_silence_ratio"],
            "bottom_avg": bot_f["avg_silence_ratio"],
            "delta": _delta(top_f["avg_silence_ratio"], bot_f["avg_silence_ratio"], digits=3),
        },
    }


def _brief_row(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "post_id": r["post_id"],
        "clip_id": r.get("clip_id"),
        "url": r.get("url"),
        "title": r.get("hook") or r.get("title") or "Untitled Reel",
        "hook_type": r.get("hook_type"),
        "caption_style": r.get("caption_style"),
        "hashtag_count": r.get("hashtag_count"),
        "duration_sec": r.get("duration_sec"),
        "length_bucket": r.get("length_bucket"),
        "published_at": r.get("published_at"),
        "posting_hour": r.get("posting_hour"),
        "age_hours": r.get("age_hours"),
        "eligible_48h": bool(r.get("eligible_48h")),
        "views": r.get("views"),
        "reach": r.get("reach"),
        "watch_time_sec": r.get("watch_time_sec"),
        "avg_watch_sec": r.get("avg_watch_sec"),
        "shares": r.get("shares"),
        "saved": r.get("saved"),
        "comments": r.get("comments"),
        "performance_score": r.get("performance_score"),
        "hook_text": r.get("hook_text"),
        "transcript": r.get("transcript"),
        "word_count": r.get("word_count"),
        "cuts_per_minute": r.get("cuts_per_minute"),
        "length_seconds": r.get("length_seconds"),
        "caption_density": r.get("caption_density"),
        "loudness_lufs": r.get("loudness_lufs"),
        "music_present": r.get("music_present"),
        "music_confidence": r.get("music_confidence"),
        "silence_ratio": r.get("silence_ratio"),
        "file_origin": r.get("file_origin"),
        "analyzed_at": r.get("analyzed_at"),
        "analysis_error": r.get("analysis_error"),
    }


def generate_report(
    rows: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    db_path: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Builds the Top vs. Bottom Reels report, feature insights, and checks the 10-reel 48h+ learning gate."""
    raw_rows = list(rows) if rows is not None else load_saved_reels(db_path=db_path, now=now)
    all_rows = _attach_content_analysis(raw_rows, db_path=db_path)
    ranked = sorted(
        all_rows,
        key=lambda r: (float(r.get("performance_score") or 0), float(r.get("views") or 0)),
        reverse=True,
    )
    eligible = [r for r in ranked if r.get("eligible_48h")]

    n = len(ranked)
    k = min(5, max(1, n // 3)) if n >= 2 else n
    top_rows = ranked[:k] if n else []
    bottom_rows = list(reversed(ranked[-k:])) if n >= 2 else []

    source_for_time = eligible[: max(1, min(5, len(eligible) // 2 or 1))] if eligible else top_rows
    top_summary = _summarize_group(top_rows)
    bottom_summary = _summarize_group(bottom_rows)
    elig_k = min(5, max(1, len(eligible) // 3)) if len(eligible) >= 2 else len(eligible)
    elig_top_rows = eligible[:elig_k] if eligible else []
    elig_bottom_rows = list(reversed(eligible[-elig_k:])) if len(eligible) >= 2 else []
    elig_top_summary = _summarize_group(elig_top_rows)
    elig_bottom_summary = _summarize_group(elig_bottom_rows)

    feat_top = _summarize_content_features(top_rows)
    feat_bottom = _summarize_content_features(bottom_rows)
    feat_elig_top = _summarize_content_features(elig_top_rows)
    feat_elig_bottom = _summarize_content_features(elig_bottom_rows)
    comp_top = feat_elig_top if feat_elig_top["analyzed_count"] > 0 and feat_elig_bottom["analyzed_count"] > 0 else feat_top
    comp_bot = feat_elig_bottom if feat_elig_top["analyzed_count"] > 0 and feat_elig_bottom["analyzed_count"] > 0 else feat_bottom
    analyzed_total = sum(1 for r in all_rows if _is_analyzed(r))

    best_hours = _summarize_group(source_for_time)["common_posting_hours"]
    best_hour = best_hours[0] if best_hours else 18
    suggested_posting_time = f"{int(best_hour):02d}:00"

    unlocked = len(eligible) >= IG_MIN_ELIGIBLE_REELS
    return {
        "generated_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "total_reels": n,
        "eligible_48h_reels": len(eligible),
        "rule_gate": {
            "min_eligible_reels": IG_MIN_ELIGIBLE_REELS,
            "min_age_hours": IG_MIN_REEL_AGE_HOURS,
            "eligible_count": len(eligible),
            "total_count": n,
            "unlocked": unlocked,
            "message": (
                f"Ready: {len(eligible)}/{IG_MIN_ELIGIBLE_REELS} reels have {int(IG_MIN_REEL_AGE_HOURS)}h+ of data."
                if unlocked
                else f"Need {IG_MIN_ELIGIBLE_REELS - len(eligible)} more reel(s) with {int(IG_MIN_REEL_AGE_HOURS)}h+ of data "
                     f"({len(eligible)}/{IG_MIN_ELIGIBLE_REELS} eligible) before generating learned rules."
            ),
        },
        "top_reels": [_brief_row(r) for r in top_rows],
        "bottom_reels": [_brief_row(r) for r in bottom_rows],
        "patterns": {
            "top": top_summary,
            "bottom": bottom_summary,
            "eligible_top": elig_top_summary,
            "eligible_bottom": elig_bottom_summary,
        },
        "feature_insights": {
            "analyzed_count": analyzed_total,
            "total_reels": n,
            "top": feat_top,
            "bottom": feat_bottom,
            "eligible_top": feat_elig_top,
            "eligible_bottom": feat_elig_bottom,
            "comparisons": _build_feature_comparisons(comp_top, comp_bot),
        },
        "suggested_posting_time": suggested_posting_time,
        "csv_path": str(_csv_path()),
        "db_path": str(_db_path()),
    }


# ------------------------------------------------------------------------------
# RULES.md safe update, fail-closed parsing, approve/reject & deduplication
# ------------------------------------------------------------------------------
_DEFAULT_RULES_HEADER = """# Reels Editing Rules

## Approved Rules (Hand-Written — Never Auto-Overwritten)
<!-- Add your own editing rules here, or promote approved suggestions from below. -->
<!-- The analytics updater ONLY edits inside BEGIN_SUGGESTED_RULES / END_SUGGESTED_RULES. -->

- Keep the hook clear in the first 1.5 seconds.
"""

_BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(.+)$")
_APPROVED_HEADING_RE = re.compile(r"^##\s+Approved Rules.*$", re.M | re.I)


def _normalize_rule_text(text: str) -> str:
    s = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", str(text or "").strip())
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"\s+", " ", s).strip().rstrip(".,;:!").lower()
    return s


def _rule_id(text: str) -> str:
    norm = _normalize_rule_text(text)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def _is_placeholder_suggestion(text: str) -> bool:
    low = _normalize_rule_text(text)
    return (
        not low
        or "pending data threshold" in low
        or low.startswith("waiting for instagram analytics")
        or low.startswith("move any rule you agree with")
    )


def _split_fail_closed(text: str) -> Tuple[str, str]:
    """
    Splits RULES.md into (approved_region, suggested_region) fail-closed:
    - If BEGIN_SUGGESTED_RULES exists:
      - With END_SUGGESTED_RULES after it: suggested is inside markers, approved is pre + post.
      - Without END_SUGGESTED_RULES (truncated): suggested is start..EOF, approved is pre only!
    - Else if `## Suggested (needs approval)` heading exists:
      - Strips from that heading to END_SUGGESTED_RULES (if present) or EOF!
    """
    if SUGGESTED_START in text:
        pre, rest = text.split(SUGGESTED_START, 1)
        if SUGGESTED_END in rest:
            inside, post = rest.split(SUGGESTED_END, 1)
            return pre + "\n" + post, inside
        return pre, rest

    m = SUGGESTED_HEADING_RE.search(text)
    if m:
        pre = text[: m.start()]
        rest = text[m.start() :]
        if SUGGESTED_END in rest:
            inside, post = rest.split(SUGGESTED_END, 1)
            return pre + "\n" + post, inside
        return pre, rest

    return text, ""


def _extract_bullets(region_text: str, *, skip_placeholders: bool = False) -> List[Dict[str, str]]:
    cleaned = re.sub(r"<!--.*?-->", "", region_text, flags=re.DOTALL)
    items: List[Dict[str, str]] = []
    seen_ids = set()
    for raw_line in cleaned.splitlines():
        m = _BULLET_RE.match(raw_line)
        if not m:
            continue
        txt = m.group(1).strip()
        if not txt:
            continue
        if skip_placeholders and _is_placeholder_suggestion(txt):
            continue
        rid = _rule_id(txt)
        if rid in seen_ids:
            continue
        seen_ids.add(rid)
        items.append({"id": rid, "text": txt})
    return items


def parse_rules_sections(rules_path: Optional[Path] = None) -> Dict[str, List[Dict[str, str]]]:
    """Parses RULES.md into approved_list and suggested_list ({id, text})."""
    path = Path(rules_path or _rules_path())
    if not path.is_file():
        return {"approved_list": [], "suggested_list": []}
    text = path.read_text(encoding="utf-8")
    approved_region, suggested_region = _split_fail_closed(text)
    return {
        "approved_list": _extract_bullets(approved_region, skip_placeholders=False),
        "suggested_list": _extract_bullets(suggested_region, skip_placeholders=True),
    }


HOOK_WORDS = {
    "question": "a question", "pov_bro": "a \"POV\" or \"Bro ...\" line", "suspense_wait": "a \"wait for it\" line",
    "shock_reaction": "a shocked reaction", "statement": "a plain statement",
}
CAPTION_WORDS = {
    "cta_question": "captions that ask a question or ask people to act", "story_multiline": "captions that tell a short story",
    "hashtag_heavy": "short captions with many hashtags", "short_punchy": "short captions of one line",
}


def _differs(top: Any, bottom: Any, share: float = 0.1) -> bool:
    """True when two averages are at least `share` apart. Closer than that is noise, not a lesson."""
    if top is None or bottom is None:
        return False
    a, b = float(top), float(bottom)
    return abs(a - b) >= share * max(abs(a), abs(b), 1e-9)


def _candidate_suggested_lines(report: Dict[str, Any]) -> List[str]:
    """Plain-language rules, only for things the best and weakest Reels really do differently."""
    etop = report["patterns"]["eligible_top"]
    ebot = report["patterns"]["eligible_bottom"]
    candidates: List[str] = []

    hook, bot_hook = etop.get("common_hook_type"), ebot.get("common_hook_type")
    if hook in HOOK_WORDS and hook != bot_hook:
        weak = f" The weakest mostly open with {HOOK_WORDS[bot_hook]}." if bot_hook in HOOK_WORDS else ""
        candidates.append(f"- **Hook type**: Open with {HOOK_WORDS[hook]}. Your best Reels mostly do.{weak}")
    if _differs(etop.get("avg_duration_sec"), ebot.get("avg_duration_sec")):
        candidates.append(
            f"- **Clip length**: Keep clips around {float(etop['avg_duration_sec']):.0f} seconds. "
            f"Your weakest Reels average {float(ebot['avg_duration_sec']):.0f} seconds."
        )
    style, bot_style = etop.get("common_caption_style"), ebot.get("common_caption_style")
    if style in CAPTION_WORDS and style != bot_style:
        weak = f" The weakest mostly use {CAPTION_WORDS[bot_style]}." if bot_style in CAPTION_WORDS else ""
        candidates.append(f"- **Caption style**: Write {CAPTION_WORDS[style]}.{weak}")
    hours = [int(h) for h in etop.get("common_posting_hours") or []]
    if hours and set(hours) != {int(h) for h in ebot.get("common_posting_hours") or []}:
        times = " or ".join(f"{h:02d}:00" for h in hours)
        candidates.append(f"- **Posting window**: Post around {times}. Your best Reels went out at those times.")

    # Local FFmpeg + Whisper content features
    fi = report.get("feature_insights") or {}
    if int(fi.get("analyzed_count") or 0) >= 2:
        comps = fi.get("comparisons") or {}
        cpm = comps.get("cuts_per_minute") or {}
        if _differs(cpm.get("top_avg"), cpm.get("bottom_avg")):
            candidates.append(
                f"- **Cutting pace**: Aim for about {float(cpm['top_avg']):.0f} cuts per minute. "
                f"Your weakest Reels have {float(cpm['bottom_avg']):.0f}."
            )
        lufs = comps.get("loudness_lufs") or {}
        if lufs.get("top_avg") is not None and lufs.get("bottom_avg") is not None \
                and abs(float(lufs["top_avg"]) - float(lufs["bottom_avg"])) >= 1.0:
            candidates.append(
                f"- **Audio loudness**: Make the sound about {float(lufs['top_avg']):.0f} LUFS loud. "
                f"Your weakest Reels are at {float(lufs['bottom_avg']):.0f} LUFS."
            )
        music = comps.get("music_present") or {}
        if music.get("top_rate") is not None and music.get("bottom_rate") is not None \
                and abs(float(music["top_rate"]) - float(music["bottom_rate"])) >= 0.2:
            more = float(music["top_rate"]) > float(music["bottom_rate"])
            candidates.append(
                f"- **Music bed**: {'Add quiet background music' if more else 'Leave out background music'}. "
                f"{round(float(music['top_rate']) * 100)}% of your best Reels have music, "
                f"and {round(float(music['bottom_rate']) * 100)}% of the weakest."
            )
        sil = comps.get("silence_ratio") or {}
        if sil.get("top_avg") is not None and sil.get("bottom_avg") is not None \
                and abs(float(sil["top_avg"]) - float(sil["bottom_avg"])) >= 0.03:
            candidates.append(
                f"- **Dead air / silence**: Keep silence near {float(sil['top_avg']) * 100:.0f}% of the clip. "
                f"Your weakest Reels have {float(sil['bottom_avg']) * 100:.0f}%."
            )
        cd = comps.get("caption_density") or {}
        if _differs(cd.get("top_avg"), cd.get("bottom_avg")):
            candidates.append(
                f"- **Spoken pacing**: Aim for about {float(cd['top_avg']):.1f} spoken words per second. "
                f"Your weakest Reels have {float(cd['bottom_avg']):.1f}."
            )

    return candidates


REJECTED_RULE_DAYS = 30


def _rule_topic(text: str) -> str:
    """"**Cutting pace**: Aim for ..." -> "cutting pace". The numbers change with every sync, the topic does not."""
    return _normalize_rule_text(text).split(":", 1)[0].strip()


def _rejected_rules_path() -> Path:
    return STORAGE_DIR / "reels_rejected_rules.json"


def _load_rejected_topics() -> Dict[str, float]:
    """Topics the user said no to in the last REJECTED_RULE_DAYS days, with the time they did."""
    try:
        data = json.loads(_rejected_rules_path().read_text(encoding="utf-8"))
        oldest = datetime.now(timezone.utc).timestamp() - REJECTED_RULE_DAYS * 86400
        return {str(k): float(v) for k, v in data.items() if float(v) >= oldest}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _remember_rejected(text: str) -> None:
    path = _rejected_rules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {**_load_rejected_topics(), _rule_topic(text): datetime.now(timezone.utc).timestamp()}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _render_suggested_block(
    report: Dict[str, Any],
    approved_list: Optional[Sequence[Dict[str, str]]] = None,
) -> str:
    gate = report["rule_gate"]
    approved_norms = {_normalize_rule_text(item.get("text", "")) for item in (approved_list or [])}
    lines = [
        SUGGESTED_START,
        "## Suggested (needs approval)",
        "",
        f"_Last analytics check: {report['generated_at']} | Eligible 48h+ reels: {gate['eligible_count']}/{gate['min_eligible_reels']} (total synced: {gate['total_count']})_",
        "",
    ]
    if not gate["unlocked"]:
        lines.append(
            f"- **Pending data threshold**: Waiting for at least **{gate['min_eligible_reels']} reels with "
            f"{int(gate['min_age_hours'])}h+ of post-publish data** before generating learned editing rules "
            f"({gate['eligible_count']}/{gate['min_eligible_reels']} ready so far)."
        )
    else:
        lines.append("Move any rule you agree with into **Approved Rules** above to apply it to future edits:")
        lines.append("")
        added = 0
        rejected = _load_rejected_topics()
        for cand in _candidate_suggested_lines(report):
            if _normalize_rule_text(cand) in approved_norms or _rule_topic(cand) in rejected:
                continue
            lines.append(cand)
            added += 1
        if added == 0:
            lines.append("_Nothing new to suggest: your best and weakest Reels are alike, or you already approved these rules._")
    lines.append("")
    lines.append(SUGGESTED_END)
    return "\n".join(lines)


def update_rules_md(report: Dict[str, Any], rules_path: Optional[Path] = None) -> Dict[str, Any]:
    """Updates ONLY the Suggested (needs approval) block in RULES.md; hand-written text is preserved untouched."""
    path = Path(rules_path or _rules_path())
    approved_list = parse_rules_sections(path)["approved_list"] if path.exists() else []
    block = _render_suggested_block(report, approved_list=approved_list)
    if not path.exists():
        content = _DEFAULT_RULES_HEADER.rstrip() + "\n\n" + block + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    else:
        existing = path.read_text(encoding="utf-8")
        if SUGGESTED_START in existing:
            pre, rest = existing.split(SUGGESTED_START, 1)
            if SUGGESTED_END in rest:
                _, post = rest.split(SUGGESTED_END, 1)
                content = pre + block + post
            else:
                content = pre + block + "\n"
        else:
            sep = "" if not existing.strip() else "\n\n"
            content = existing.rstrip() + sep + block + "\n"
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    return {
        "rules_path": str(path),
        "unlocked": report["rule_gate"]["unlocked"],
        "eligible_count": report["rule_gate"]["eligible_count"],
        "min_eligible_reels": report["rule_gate"]["min_eligible_reels"],
    }


def _match_suggested_rule(suggested_list: Sequence[Dict[str, str]], rule_text_or_id: str) -> Optional[Dict[str, str]]:
    query = str(rule_text_or_id or "").strip()
    if not query:
        return None
    norm_q = _normalize_rule_text(query)
    for item in suggested_list:
        if item["id"] == query or item["text"].strip() == query or _normalize_rule_text(item["text"]) == norm_q:
            return dict(item)
    return None


def _remove_bullet_from_suggested(text: str, target_text: str) -> str:
    target_norm = _normalize_rule_text(target_text)
    if SUGGESTED_START in text:
        pre, rest = text.split(SUGGESTED_START, 1)
        if SUGGESTED_END in rest:
            inside, post = rest.split(SUGGESTED_END, 1)
            new_inside_lines = [
                ln for ln in inside.splitlines()
                if not (_BULLET_RE.match(ln) and _normalize_rule_text(ln) == target_norm)
            ]
            return pre + SUGGESTED_START + "\n".join(new_inside_lines) + SUGGESTED_END + post
        new_rest_lines = [
            ln for ln in rest.splitlines()
            if not (_BULLET_RE.match(ln) and _normalize_rule_text(ln) == target_norm)
        ]
        return pre + SUGGESTED_START + "\n".join(new_rest_lines)

    m = SUGGESTED_HEADING_RE.search(text)
    if m:
        pre = text[: m.start()]
        rest = text[m.start() :]
        new_rest_lines = [
            ln for ln in rest.splitlines()
            if not (_BULLET_RE.match(ln) and _normalize_rule_text(ln) == target_norm)
        ]
        return pre + "\n".join(new_rest_lines)
    return text


def approve_suggested_rule(rule_text_or_id: str, rules_path: Optional[Path] = None) -> Dict[str, Any]:
    """Promotes a suggested rule into Approved Rules and removes it from Suggested (needs approval)."""
    query = str(rule_text_or_id or "").strip()
    if not query or _is_placeholder_suggestion(query):
        raise ValueError("Cannot approve an empty or placeholder rule.")

    path = Path(rules_path or _rules_path())
    if not path.is_file():
        raise KeyError(f"RULES.md not found; suggested rule not found: {query}")

    sections = parse_rules_sections(path)
    matched = _match_suggested_rule(sections["suggested_list"], query)
    if not matched:
        raise KeyError(f"Suggested rule not found: {query}")

    text = path.read_text(encoding="utf-8")
    updated_text = _remove_bullet_from_suggested(text, matched["text"])

    bullet_line = f"- {matched['text']}"
    already_approved = any(
        _normalize_rule_text(a["text"]) == _normalize_rule_text(matched["text"])
        for a in sections["approved_list"]
    )

    if not already_approved:
        # Split before suggested block to locate Approved Rules insertion point
        if SUGGESTED_START in updated_text:
            split_idx = updated_text.index(SUGGESTED_START)
        else:
            hm = SUGGESTED_HEADING_RE.search(updated_text)
            split_idx = hm.start() if hm else len(updated_text)

        pre = updated_text[:split_idx]
        tail = updated_text[split_idx:]

        app_m = _APPROVED_HEADING_RE.search(pre)
        if app_m:
            after_head = pre[app_m.end() :]
            next_h = re.search(r"^##\s+", after_head, re.M)
            if next_h:
                insert_at = app_m.end() + next_h.start()
                sec_body = pre[:insert_at].rstrip()
                rest_pre = pre[insert_at:].lstrip("\n")
                pre = sec_body + "\n" + bullet_line + "\n\n" + rest_pre
            else:
                pre = pre.rstrip() + "\n" + bullet_line + "\n\n"
        else:
            # Hand-written RULES.md without an explicit '## Approved Rules' heading:
            # insert immediately before BEGIN_SUGGESTED_RULES preserving all existing bullets.
            pre = pre.rstrip() + "\n" + bullet_line + "\n\n"

        updated_text = pre + tail

    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(updated_text, encoding="utf-8")
    tmp.replace(path)

    new_sections = parse_rules_sections(path)
    return {
        "rules_path": str(path),
        "approved": matched,
        **new_sections,
    }


def reject_suggested_rule(rule_text_or_id: str, rules_path: Optional[Path] = None) -> Dict[str, Any]:
    """Removes a suggested rule from Suggested (needs approval) without adding it to Approved Rules."""
    query = str(rule_text_or_id or "").strip()
    if not query or _is_placeholder_suggestion(query):
        raise ValueError("Cannot reject an empty or placeholder rule.")

    path = Path(rules_path or _rules_path())
    if not path.is_file():
        raise KeyError(f"RULES.md not found; suggested rule not found: {query}")

    sections = parse_rules_sections(path)
    matched = _match_suggested_rule(sections["suggested_list"], query)
    if not matched:
        raise KeyError(f"Suggested rule not found: {query}")

    text = path.read_text(encoding="utf-8")
    updated_text = _remove_bullet_from_suggested(text, matched["text"])

    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(updated_text, encoding="utf-8")
    tmp.replace(path)
    _remember_rejected(matched["text"])

    new_sections = parse_rules_sections(path)
    return {
        "rules_path": str(path),
        "rejected": matched,
        **new_sections,
    }


def load_approved_rules(rules_path: Optional[Path] = None) -> str:
    """
    Returns ONLY the user's hand-written / approved rules from RULES.md.
    Fail-closed: strips from BEGIN_SUGGESTED_RULES (or '## Suggested (needs approval)')
    to END_SUGGESTED_RULES or EOF if the closing marker is missing/truncated.
    """
    path = Path(rules_path or _rules_path())
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    approved_region, _ = _split_fail_closed(text)
    cleaned = re.sub(r"<!--.*?-->", "", approved_region, flags=re.DOTALL)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return "\n".join(lines)[:2000]


# ------------------------------------------------------------------------------
# Training Readiness Checklist & Samples Inventory
# ------------------------------------------------------------------------------
def get_training_readiness(
    *,
    db_path: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Computes exact 5 training readiness counts, targets checklist, 0-100 progress meter,
    and gitignored samples/ layout & drop instructions.
    """
    from core.clip_library import find as find_clip, list_clips
    from core.post_queue import get_state as get_queue_state
    from pipeline.reels_content_analyzer import (
        _discover_unlinked_sample_exports,
        _find_source_video,
        _ig_shortcode,
        resolve_reel_media,
    )
    from pipeline.reels_publisher import _db_path as publish_db_path

    samples_root = ensure_samples_dirs()
    saved_metrics = load_saved_reels(db_path=db_path, now=now)
    metrics_by_id = {str(r["post_id"]): r for r in saved_metrics if r.get("post_id")}

    # Collect unique posted reels across reels_metrics, publish_log(published), and post_queue(ig posted)
    posted_records: Dict[str, Dict[str, Any]] = {}
    clip_to_posted_key: Dict[str, str] = {}
    sc_to_posted_key: Dict[str, str] = {}

    for pid, r in metrics_by_id.items():
        posted_records[pid] = dict(r)
        if r.get("clip_id"):
            clip_to_posted_key[str(r["clip_id"])] = pid
        sc = _ig_shortcode(r.get("url"))
        if sc:
            sc_to_posted_key[sc] = pid

    pub_db = publish_db_path()
    if pub_db.is_file():
        conn = sqlite3.connect(str(pub_db))
        conn.row_factory = sqlite3.Row
        try:
            pub_rows = conn.execute(
                "SELECT draft_id, clip_id, reel_path, post_id, permalink, caption_used, suggested_time "
                "FROM publish_log WHERE result_status = 'published'"
            ).fetchall()
            for pr in pub_rows:
                pid = str(pr["post_id"] or "").strip()
                cid = str(pr["clip_id"] or "").strip() or None
                sc = _ig_shortcode(pr["permalink"])
                key = None
                if pid and pid in posted_records:
                    key = pid
                elif sc and sc in sc_to_posted_key:
                    key = sc_to_posted_key[sc]
                elif cid and cid in clip_to_posted_key:
                    key = clip_to_posted_key[cid]
                else:
                    key = pid or (f"sc:{sc}" if sc else None) or (f"clip:{cid}" if cid else None) or f"pub:{pr['draft_id']}"
                if key not in posted_records:
                    posted_records[key] = {
                        "post_id": pid or key,
                        "clip_id": cid,
                        "url": pr["permalink"],
                        "caption": pr["caption_used"],
                        "published_at": pr["suggested_time"],
                        "reel_path": pr["reel_path"],
                    }
                    if cid:
                        clip_to_posted_key[cid] = key
                    if sc:
                        sc_to_posted_key[sc] = key
        except Exception as e:
            logger.debug(f"publish_log scan in readiness skipped: {e}")
        finally:
            conn.close()

    try:
        for qi in get_queue_state().get("items") or []:
            cid = str(qi.get("clip_id") or "").strip() or None
            for res in (qi.get("results") or {}).values():
                if not isinstance(res, dict):
                    continue
                if res.get("platform") != "instagram" or res.get("status") != "posted":
                    continue
                pid = str(res.get("post_id") or "").strip()
                sc = _ig_shortcode(res.get("url"))
                key = None
                if pid and pid in posted_records:
                    key = pid
                elif sc and sc in sc_to_posted_key:
                    key = sc_to_posted_key[sc]
                elif cid and cid in clip_to_posted_key:
                    key = clip_to_posted_key[cid]
                else:
                    key = pid or (f"sc:{sc}" if sc else None) or (f"clip:{cid}" if cid else None) or f"queue:{qi.get('id')}"
                if key not in posted_records:
                    posted_records[key] = {
                        "post_id": pid or key,
                        "clip_id": cid,
                        "url": res.get("url"),
                        "caption": qi.get("caption"),
                        "published_at": res.get("at") or qi.get("posted_at"),
                    }
                    if cid:
                        clip_to_posted_key[cid] = key
                    if sc:
                        sc_to_posted_key[sc] = key
    except Exception as e:
        logger.debug(f"post_queue scan in readiness skipped: {e}")

    # Resolve local files, sources, and transcripts for posted reels
    analyses_by_id = {str(a["post_id"]): a for a in list_content_analysis(db_path=db_path)}
    clips_by_id = {str(c["id"]): c for c in list_clips() if c.get("id")}
    resolved_paths: set[str] = set()
    matched_local_reels = 0
    missing_source_ids: List[str] = []
    missing_transcript_ids: List[str] = []

    for key, rec in posted_records.items():
        pid = str(rec.get("post_id") or key)
        cid = rec.get("clip_id")
        local_p, src_p, _ = resolve_reel_media(pid, rec)
        if not local_p and rec.get("reel_path") and Path(str(rec["reel_path"])).is_file():
            local_p = str(Path(str(rec["reel_path"])).resolve())
        if local_p and Path(local_p).is_file():
            matched_local_reels += 1
            resolved_paths.add(str(Path(local_p).resolve()))

        cmeta = clips_by_id.get(str(cid)) if cid else find_clip(cid) if cid else None
        if not src_p:
            src_p = _find_source_video(
                clip_id=cid,
                post_id=pid,
                shortcode=_ig_shortcode(rec.get("url")),
                clip_meta=cmeta,
            )
        if not src_p:
            missing_source_ids.append(pid)

        ana = analyses_by_id.get(pid) or {}
        has_tr = bool(str(ana.get("transcript") or "").strip()) or bool(str((cmeta or {}).get("transcript") or "").strip())
        if not has_tr:
            missing_transcript_ids.append(pid)

    # Also include unlinked sample exports dropped directly into samples/exports/
    unlinked_exports = _discover_unlinked_sample_exports(saved_metrics, resolved_paths)
    for u in unlinked_exports:
        pid = str(u["post_id"])
        cid = u.get("clip_id")
        cmeta = clips_by_id.get(str(cid)) if cid else None
        if not u.get("source_video_path"):
            missing_source_ids.append(pid)
        ana = analyses_by_id.get(pid) or {}
        has_tr = bool(str(ana.get("transcript") or "").strip()) or bool(str((cmeta or {}).get("transcript") or "").strip())
        if not has_tr:
            missing_transcript_ids.append(pid)

    posted_reels_count = len(posted_records)
    unlinked_count = len(unlinked_exports)
    local_reels_count = matched_local_reels + unlinked_count
    reels_with_48h_count = sum(1 for r in saved_metrics if r.get("eligible_48h"))
    missing_source_count = len(missing_source_ids)
    missing_transcript_count = len(missing_transcript_ids)
    total_known_reels = posted_reels_count + unlinked_count

    # High & low performer mix check + caption/posting-time check
    scores = [float(r.get("performance_score") or 0.0) for r in saved_metrics]
    has_high_low_mix = len(scores) >= 4 and (max(scores) > min(scores) * 1.25 if min(scores) > 0 else max(scores) > 0)
    with_caption_and_time = sum(
        1
        for r in posted_records.values()
        if str(r.get("caption") or "").strip() and str(r.get("published_at") or "").strip()
    )
    with_source = max(0, total_known_reels - missing_source_count)
    with_transcript = max(0, total_known_reels - missing_transcript_count)

    # Progress meter (0-100) weighted toward 20 reels with 48h+ metrics, local files, transcripts, sources
    target_reels = 20
    if total_known_reels == 0:
        progress_percent = 0
    else:
        p_metrics = min(1.0, reels_with_48h_count / target_reels) * 45.0
        p_local = min(1.0, local_reels_count / target_reels) * 25.0
        p_trans = min(1.0, with_transcript / target_reels) * 15.0
        p_sources = min(1.0, with_source / target_reels) * 15.0
        progress_percent = max(0, min(100, int(round(p_metrics + p_local + p_trans + p_sources))))

    analyzed_valid = sum(1 for a in analyses_by_id.values() if _is_analyzed(a))

    return {
        "counts": {
            "posted_reels": posted_reels_count,
            "local_reels": local_reels_count,
            "reels_with_48h_metrics": reels_with_48h_count,
            "reels_missing_source_video": missing_source_count,
            "reels_missing_transcript": missing_transcript_count,
        },
        "details": {
            "matched_local_reels": matched_local_reels,
            "unlinked_sample_exports": unlinked_count,
            "analyzed_reels": analyzed_valid,
            "total_known_reels": total_known_reels,
            "with_source_video": with_source,
            "with_transcript": with_transcript,
            "with_caption_and_time": with_caption_and_time,
            "has_high_low_mix": has_high_low_mix,
            "missing_source_ids": missing_source_ids[:50],
            "missing_transcript_ids": missing_transcript_ids[:50],
        },
        "progress_percent": progress_percent,
        "targets": [
            {
                "id": "metrics_48h",
                "label": "20 to 30 Reels with 2 days of numbers",
                "current": reels_with_48h_count,
                "target": 20,
                "ideal_max": 30,
                "met": reels_with_48h_count >= 20,
                "note": "Connect Instagram, then press “Get new numbers”. A Reel counts once it has been up for 48 hours.",
            },
            {
                "id": "performer_mix",
                "label": "Both hits and flops",
                "current": len(scores),
                "target": 4,
                "met": has_high_low_mix,
                "note": "The agent compares your best Reels with your weakest, so it needs both.",
            },
            {
                "id": "exports_and_sources",
                "label": "Finished Reels and their original videos",
                "current": min(local_reels_count, with_source),
                "target": 20,
                "met": local_reels_count >= 20 and missing_source_count == 0,
                "note": "Put finished Reels in samples/exports and the videos they came from in samples/sources.",
            },
            {
                "id": "captions_and_times",
                "label": "Captions and posting times",
                "current": with_caption_and_time,
                "target": 20,
                "met": with_caption_and_time >= 20,
                "note": "These come with the Instagram numbers. Or put a CSV or JSON in samples/metadata.",
            },
        ],
        "samples_dir": str(samples_root),
        "samples_folders": {
            "exports": str(samples_root / "exports"),
            "sources": str(samples_root / "sources"),
            "metadata": str(samples_root / "metadata"),
        },
        "drop_instructions": (
            f"Drop final exported Reel .mp4 files in {samples_root / 'exports'} (named by IG post_id, shortcode, or clip_id), "
            f"original unedited source videos in {samples_root / 'sources'}, and optional caption/posting-time JSON/CSV "
            f"manifests in {samples_root / 'metadata'}. Then click 'Analyze Local Reels'."
        ),
    }


def sync_and_analyze(
    *,
    force_refresh: bool = True,
    analyze_local: bool = False,
) -> Dict[str, Any]:
    """Pulls Instagram Graph API insights, persists SQLite+CSV, optionally runs local analysis, generates report, and updates RULES.md."""
    from pipeline.social_insights import get_insights

    data = get_insights(force=force_refresh)
    ig = data.get("instagram") or {}
    items = ig.get("items") or []
    rows = save_analytics(items) if items else load_saved_reels()

    analysis_summary = None
    if analyze_local:
        from pipeline.reels_content_analyzer import run_analysis

        analysis_summary = run_analysis(download_missing=False, force=False)
        rows = load_saved_reels()

    report = generate_report(rows)
    rules_info = update_rules_md(report)
    readiness = get_training_readiness()
    return {
        "instagram_state": ig.get("state"),
        "instagram_message": ig.get("message"),
        "instagram_analytics": ig.get("analytics"),
        "token_health": ig.get("token_health"),
        "synced_count": len(items),
        "report": report,
        "feature_insights": report.get("feature_insights"),
        "training_readiness": readiness,
        "analysis": analysis_summary,
        "rules": rules_info,
    }
