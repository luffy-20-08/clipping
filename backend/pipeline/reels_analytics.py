"""
Phase 1: Instagram Reels Analytics, SQLite/CSV persistence, Top/Bottom Report, and RULES.md writer.

Pulls official Instagram Graph API insights (via social_insights), persists metrics locally in
SQLite + CSV, compares top vs. bottom Reels across hook type, length, caption style, and posting
time, and updates ONLY the delimited "Suggested (needs approval)" section of RULES.md once at
least 10 Reels have 48h+ of post-publish data.
"""
from __future__ import annotations

import csv
import logging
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
    STORAGE_DIR,
)

logger = logging.getLogger("autoshorts.reels_analytics")

ANALYTICS_DB_PATH = STORAGE_DIR / "reels_analytics.db"
ANALYTICS_CSV_PATH = STORAGE_DIR / "reels_analytics.csv"

SUGGESTED_START = "<!-- BEGIN_SUGGESTED_RULES -->"
SUGGESTED_END = "<!-- END_SUGGESTED_RULES -->"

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


def _db_path() -> Path:
    return STORAGE_DIR / "reels_analytics.db"


def _csv_path() -> Path:
    return STORAGE_DIR / "reels_analytics.csv"


def _rules_path() -> Path:
    import os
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
    # Normalize +0000 -> +00:00 for Python <3.11 compatibility & strict ISO parsing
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
    # Weighted blend valuing reach/views, retention (avg watch), and high-intent actions (saves/shares/comments)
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
# Persistence (SQLite + CSV)
# ------------------------------------------------------------------------------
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
        rows = [
            dict(row)
            for row in conn.execute("SELECT * FROM reels_metrics ORDER BY published_at DESC, synced_at DESC").fetchall()
        ]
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
        rows = [
            dict(row)
            for row in conn.execute("SELECT * FROM reels_metrics ORDER BY published_at DESC, synced_at DESC").fetchall()
        ]
    finally:
        conn.close()
    # Recompute age_hours dynamically against current time so a reel crossing 48h becomes eligible on report load
    ref = now or datetime.now(timezone.utc)
    for r in rows:
        hour, weekday, age_h = parse_published_time(r.get("published_at"), now=ref)
        if age_h is not None:
            r["age_hours"] = age_h
            r["eligible_48h"] = 1 if age_h >= IG_MIN_REEL_AGE_HOURS else 0
            r["posting_hour"] = r.get("posting_hour") if r.get("posting_hour") is not None else hour
            r["posting_weekday"] = r.get("posting_weekday") or weekday
    return rows


def export_csv(rows: Sequence[Dict[str, Any]], csv_path: Optional[Path] = None) -> Path:
    dest = Path(csv_path or _csv_path())
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    tmp.replace(dest)
    return dest


# ------------------------------------------------------------------------------
# Report generation (Top vs Bottom + common patterns)
# ------------------------------------------------------------------------------
def _mode(values: Sequence[Any], skip: Sequence[Any] = ("none", "unknown", None, "")) -> Optional[Any]:
    filtered = [v for v in values if v not in skip]
    if not filtered:
        return None
    return Counter(filtered).most_common(1)[0][0]


def _avg(values: Sequence[Optional[float]]) -> Optional[float]:
    nums = [float(v) for v in values if v is not None]
    return round(sum(nums) / len(nums), 2) if nums else None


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
    }


def generate_report(
    rows: Optional[Sequence[Dict[str, Any]]] = None,
    *,
    db_path: Optional[Path] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Builds the Top vs. Bottom Reels report and checks the 10-reel 48h+ learning gate."""
    all_rows = list(rows) if rows is not None else load_saved_reels(db_path=db_path, now=now)
    ranked = sorted(all_rows, key=lambda r: (float(r.get("performance_score") or 0), float(r.get("views") or 0)), reverse=True)
    eligible = [r for r in ranked if r.get("eligible_48h")]

    n = len(ranked)
    k = min(5, max(1, n // 3)) if n >= 2 else n
    top_rows = ranked[:k] if n else []
    bottom_rows = list(reversed(ranked[-k:])) if n >= 2 else []

    # Suggested posting hour comes from top eligible reels first, else top overall reels, else 18:00 default
    source_for_time = (eligible[: max(1, min(5, len(eligible) // 2 or 1))] if eligible else top_rows)
    top_summary = _summarize_group(top_rows)
    bottom_summary = _summarize_group(bottom_rows)
    elig_k = min(5, max(1, len(eligible) // 3)) if len(eligible) >= 2 else len(eligible)
    elig_top_summary = _summarize_group(eligible[:elig_k]) if eligible else _summarize_group([])
    elig_bottom_summary = _summarize_group(list(reversed(eligible[-elig_k:]))) if len(eligible) >= 2 else _summarize_group([])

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
        "suggested_posting_time": suggested_posting_time,
        "csv_path": str(_csv_path()),
        "db_path": str(_db_path()),
    }


# ------------------------------------------------------------------------------
# RULES.md safe update (never overwrites hand-written rules)
# ------------------------------------------------------------------------------
_DEFAULT_RULES_HEADER = """# Reels Editing Rules

## Approved Rules (Hand-Written — Never Auto-Overwritten)
<!-- Add your own editing rules here, or promote approved suggestions from below. -->
<!-- The analytics updater ONLY edits inside BEGIN_SUGGESTED_RULES / END_SUGGESTED_RULES. -->

- Keep the hook clear in the first 1.5 seconds.
"""


def _render_suggested_block(report: Dict[str, Any]) -> str:
    gate = report["rule_gate"]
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
        etop = report["patterns"]["eligible_top"]
        ebot = report["patterns"]["eligible_bottom"]
        lines.append("Move any rule you agree with into **Approved Rules** above to apply it to future edits:")
        lines.append("")
        if etop.get("common_hook_type"):
            bot_h = ebot.get("common_hook_type") or "mixed"
            lines.append(
                f"- **Hook type**: Prioritize `{etop['common_hook_type']}` hooks "
                f"(top 48h+ reels averaged {etop.get('avg_views')} views vs. bottom `{bot_h}` at {ebot.get('avg_views')} views)."
            )
        if etop.get("avg_duration_sec") is not None:
            lines.append(
                f"- **Clip length**: Target `{etop.get('common_length_bucket')}` around **{etop['avg_duration_sec']}s** "
                f"(bottom reels averaged {ebot.get('avg_duration_sec')}s)."
            )
        if etop.get("common_caption_style"):
            tags_txt = (
                f" with ~{round(etop['avg_hashtag_count'])} hashtags"
                if etop.get("avg_hashtag_count") is not None
                else ""
            )
            lines.append(
                f"- **Caption style**: Use `{etop['common_caption_style']}` captions{tags_txt} "
                f"(bottom reels leaned `{ebot.get('common_caption_style') or 'none'}`)."
            )
        if etop.get("common_posting_hours"):
            hrs = ", ".join(f"{int(h):02d}:00" for h in etop["common_posting_hours"])
            days = ", ".join(etop.get("common_posting_weekdays") or [])
            day_note = f" on {days}" if days else ""
            lines.append(f"- **Posting window**: Schedule Reels near **{hrs}** local time{day_note}.")
        if etop.get("avg_watch_sec") is not None or etop.get("avg_saved") is not None:
            lines.append(
                f"- **Retention & saves benchmark**: Aim for >= `{etop.get('avg_watch_sec')}s` avg watch time, "
                f"`{etop.get('avg_shares')}` shares, and `{etop.get('avg_saved')}` saves per Reel."
            )
    lines.append("")
    lines.append(SUGGESTED_END)
    return "\n".join(lines)


def update_rules_md(report: Dict[str, Any], rules_path: Optional[Path] = None) -> Dict[str, Any]:
    """Updates ONLY the Suggested (needs approval) block in RULES.md; hand-written text is preserved untouched."""
    path = Path(rules_path or _rules_path())
    block = _render_suggested_block(report)
    if not path.exists():
        content = _DEFAULT_RULES_HEADER.rstrip() + "\n\n" + block + "\n"
        path.write_text(content, encoding="utf-8")
    else:
        existing = path.read_text(encoding="utf-8")
        if SUGGESTED_START in existing and SUGGESTED_END in existing:
            pre, rest = existing.split(SUGGESTED_START, 1)
            _, post = rest.split(SUGGESTED_END, 1)
            content = pre + block + post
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


def load_approved_rules(rules_path: Optional[Path] = None) -> str:
    """Returns ONLY the user's hand-written / approved rules from RULES.md (never unapproved suggestions)."""
    path = Path(rules_path or _rules_path())
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    if SUGGESTED_START in text and SUGGESTED_END in text:
        pre, rest = text.split(SUGGESTED_START, 1)
        _, post = rest.split(SUGGESTED_END, 1)
        text = pre + "\n" + post
    # Strip HTML comments and blank lines
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return "\n".join(lines)[:2000]


def sync_and_analyze(*, force_refresh: bool = True) -> Dict[str, Any]:
    """Pulls Instagram Graph API insights, persists SQLite+CSV, generates report, and updates RULES.md."""
    from pipeline.social_insights import get_insights
    data = get_insights(force=force_refresh)
    ig = data.get("instagram") or {}
    items = ig.get("items") or []
    rows = save_analytics(items) if items else load_saved_reels()
    report = generate_report(rows)
    rules_info = update_rules_md(report)
    return {
        "instagram_state": ig.get("state"),
        "instagram_message": ig.get("message"),
        "instagram_analytics": ig.get("analytics"),
        "token_health": ig.get("token_health"),
        "synced_count": len(items),
        "report": report,
        "rules": rules_info,
    }
