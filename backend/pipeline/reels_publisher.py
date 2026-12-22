"""
Phase 2: Draft-First Instagram Reels Publishing.

Flow:
1. After exporting a reel, generate 3 caption + hashtag options and a suggested posting time
   based on Phase 1 analytics (and approved RULES.md guidelines).
2. Save as a draft ("draft" status) displaying the reel path, caption options, and suggested time,
   and wait for explicit user approval before publishing.
3. On approval, enforce the local daily cap (default 2 posts/day) and query Meta's official
   content_publishing_limit endpoint, publish via official Instagram Graph API (media_type=REELS),
   verify publishing status, and log the full result to SQLite + CSV.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from core.config import STORAGE_DIR, get_ig_daily_cap, redact_secrets

logger = logging.getLogger("autoshorts.reels_publisher")

PUBLISH_LOG_CSV_COLUMNS = [
    "id",
    "draft_id",
    "clip_id",
    "reel_path",
    "account_id",
    "caption_used",
    "suggested_time",
    "container_id",
    "post_id",
    "permalink",
    "publish_status",
    "result_status",
    "error",
    "logged_at",
]


def _db_path() -> Path:
    return STORAGE_DIR / "reels_publish.db"


def _log_csv_path() -> Path:
    return STORAGE_DIR / "reels_publish_log.csv"


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    p = Path(db_path or _db_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reel_drafts (
            id TEXT PRIMARY KEY,
            clip_id TEXT,
            reel_path TEXT NOT NULL,
            title TEXT,
            options_json TEXT NOT NULL,
            selected_option INTEGER DEFAULT 0,
            approved_caption TEXT,
            suggested_time TEXT,
            suggested_hhmm TEXT,
            suggested_reason TEXT,
            approved_time TEXT,
            status TEXT NOT NULL DEFAULT 'draft',
            account_id TEXT,
            container_id TEXT,
            publish_status TEXT,
            post_id TEXT,
            permalink TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            approved_at TEXT,
            published_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS publish_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draft_id TEXT,
            clip_id TEXT,
            reel_path TEXT,
            account_id TEXT,
            caption_used TEXT,
            suggested_time TEXT,
            container_id TEXT,
            post_id TEXT,
            permalink TEXT,
            publish_status TEXT,
            result_status TEXT NOT NULL,
            error TEXT,
            logged_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


# ------------------------------------------------------------------------------
# Caption + Hashtag Options & Suggested Posting Time
# ------------------------------------------------------------------------------
def suggest_posting_time(
    report: Optional[Dict[str, Any]] = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Suggests next local posting slot based on Phase 1 analytics."""
    if report is None:
        from pipeline.reels_analytics import generate_report
        report = generate_report()
    hhmm = str(report.get("suggested_posting_time") or "18:00")
    try:
        hour, minute = map(int, hhmm.split(":"))
    except ValueError:
        hour, minute = 18, 0
        hhmm = "18:00"

    ref = now or datetime.now().astimezone()
    candidate = ref.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= ref + timedelta(minutes=10):
        candidate += timedelta(days=1)

    elig = int(report.get("eligible_48h_reels") or 0)
    total = int(report.get("total_reels") or 0)
    if total > 0:
        reason = f"Best-performing Reels posted around {hhmm} local time ({elig} eligible 48h+ / {total} synced)."
    else:
        reason = f"Default evening peak slot ({hhmm} local time) — sync Instagram analytics to personalize."
    return {
        "suggested_hhmm": hhmm,
        "suggested_time": candidate.isoformat(timespec="minutes"),
        "reason": reason,
    }


def _hashtags_for_clip(clip_meta: Dict[str, Any], target_count: int = 5) -> List[str]:
    from pipeline.post_writer import _detect_game, _keywords

    raw = [t if str(t).startswith("#") else f"#{t}" for t in (clip_meta.get("hashtags") or []) if str(t).strip()]
    transcript = str(clip_meta.get("transcript") or "")
    title = str(clip_meta.get("post_title") or clip_meta.get("title") or "")
    game = _detect_game(title, str(clip_meta.get("job_label") or ""), transcript)
    extras = ["reels", "reelsinstagram", "viral", "fyp"]
    if game:
        extras.insert(0, re.sub(r"[^a-z0-9]", "", game.lower()))
        extras.insert(1, "gaming")
    for kw in _keywords(f"{title} {transcript}", 4):
        extras.append(kw)
    for ex in extras:
        tag = f"#{ex.lstrip('#')}"
        if tag.lower() not in {t.lower() for t in raw}:
            raw.append(tag)
    count = max(3, min(10, target_count))
    return raw[:count]


def _local_caption_options(
    clip_meta: Dict[str, Any],
    report: Dict[str, Any],
) -> List[Dict[str, Any]]:
    hook = str(clip_meta.get("hook_caption") or clip_meta.get("post_title") or clip_meta.get("title") or "").strip()
    transcript = str(clip_meta.get("transcript") or "").strip()
    snippet = " ".join(transcript.split()[:16]).strip()
    if snippet and len(transcript.split()) > 16:
        snippet += "..."

    top_pat = (report.get("patterns") or {}).get("top") or {}
    raw_avg_tags = top_pat.get("avg_hashtag_count")
    tag_count = int(round(raw_avg_tags)) if raw_avg_tags is not None else 5
    tags_main = _hashtags_for_clip(clip_meta, max(4, min(8, tag_count)))
    tags_light = tags_main[:4]
    tags_tag_str = " ".join(tags_main)
    tags_light_str = " ".join(tags_light)

    base_hook = hook or (f'"{snippet}"' if snippet else "Wait for what happens at the end")
    opt1_cap = f"{base_hook} 😭" if not any(ord(c) > 127 for c in base_hook[-2:]) else base_hook
    opt2_cap = (
        f"Would you have seen this coming? 👀\n"
        f"{base_hook}\n"
        "Drop your reaction below 👇"
    )
    opt3_cap = (
        f"{base_hook}\n\n"
        + (f'Moment: "{snippet}"\n' if snippet else "")
        + "Save this for later & follow for daily clips."
    )

    return [
        {
            "index": 0,
            "label": "Punchy Hook",
            "style": "short_punchy",
            "caption": opt1_cap,
            "hashtags": tags_light,
            "full_caption": f"{opt1_cap}\n\n{tags_light_str}".strip(),
        },
        {
            "index": 1,
            "label": "Question + CTA",
            "style": "cta_question",
            "caption": opt2_cap,
            "hashtags": tags_main,
            "full_caption": f"{opt2_cap}\n\n{tags_tag_str}".strip(),
        },
        {
            "index": 2,
            "label": "Story + Save Prompt",
            "style": "story_multiline",
            "caption": opt3_cap,
            "hashtags": tags_main,
            "full_caption": f"{opt3_cap}\n\n{tags_tag_str}".strip(),
        },
    ]


def _llm_caption_options(
    clip_meta: Dict[str, Any],
    report: Dict[str, Any],
    approved_rules: str,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Optional[List[Dict[str, Any]]]:
    from pipeline.reels_agent import _call_llm_json, _resolve_provider

    provider, cred = _resolve_provider(ai_provider, api_key)
    if provider == "offline":
        return None
    top_pat = (report.get("patterns") or {}).get("top") or {}
    sys_p = (
        "You write Instagram Reels captions and hashtags. Return ONLY JSON:\n"
        '{"options": [{"label": str, "style": str, "caption": str, "hashtags": ["#tag1", ...]}]}\n'
        "Provide exactly 3 distinct options:\n"
        "1) short_punchy (1-line hook)\n"
        "2) cta_question (curiosity question + comment/share CTA)\n"
        "3) story_multiline (brief setup + save/follow CTA)\n"
        "Keep captions authentic to the transcript, <= 2200 chars, with 4-8 relevant hashtags."
    )
    if approved_rules:
        sys_p += f"\n\nFollow these approved RULES.md rules:\n{approved_rules}"
    user_p = json.dumps({
        "title": clip_meta.get("post_title") or clip_meta.get("title"),
        "hook": clip_meta.get("hook_caption"),
        "transcript": str(clip_meta.get("transcript") or "")[:1200],
        "duration_sec": clip_meta.get("duration"),
        "winning_caption_style": top_pat.get("common_caption_style"),
        "winning_hook_type": top_pat.get("common_hook_type"),
    })
    res = _call_llm_json(provider, cred, sys_p, user_p, timeout=20.0)
    raw_opts = (res or {}).get("options") if isinstance(res, dict) else None
    if not isinstance(raw_opts, list) or len(raw_opts) < 3:
        return None
    cleaned: List[Dict[str, Any]] = []
    for i, opt in enumerate(raw_opts[:3]):
        if not isinstance(opt, dict) or not str(opt.get("caption") or "").strip():
            return None
        cap = str(opt["caption"]).strip()[:1800]
        tags = [t if str(t).startswith("#") else f"#{t}" for t in (opt.get("hashtags") or []) if str(t).strip()][:10]
        if not tags:
            tags = _hashtags_for_clip(clip_meta, 5)
        full = f"{cap}\n\n{' '.join(tags)}".strip()[:2200]
        cleaned.append({
            "index": i,
            "label": str(opt.get("label") or f"Option {i + 1}")[:40],
            "style": str(opt.get("style") or "custom")[:40],
            "caption": cap,
            "hashtags": tags,
            "full_caption": full,
        })
    return cleaned


def generate_caption_options(
    clip_meta: Dict[str, Any],
    *,
    report: Optional[Dict[str, Any]] = None,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    from pipeline.reels_analytics import generate_report, load_approved_rules

    rep = report or generate_report()
    rules = load_approved_rules()
    llm_opts = _llm_caption_options(clip_meta, rep, rules, ai_provider=ai_provider, api_key=api_key)
    return llm_opts or _local_caption_options(clip_meta, rep)


# ------------------------------------------------------------------------------
# Draft Persistence & Approval Flow
# ------------------------------------------------------------------------------
def _row_to_draft(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["options"] = json.loads(d.pop("options_json") or "[]")
    except Exception:
        d["options"] = []
    return d


def create_draft(
    *,
    clip_id: Optional[str] = None,
    reel_path: Optional[str] = None,
    account_id: Optional[str] = None,
    ai_provider: Optional[str] = None,
    api_key: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Creates (or refreshes) a pending approval draft for an exported Reel."""
    from core.clip_library import find
    from pipeline.reels_analytics import generate_report

    meta: Dict[str, Any] = {}
    if clip_id:
        meta = find(clip_id) or {}
        if not reel_path and meta.get("file_path"):
            reel_path = str(meta["file_path"])
    if not reel_path:
        raise ValueError("Missing reel_path or clip_id with valid file_path.")
    path_obj = Path(reel_path)
    if not path_obj.exists():
        raise FileNotFoundError(f"Reel file not found: {reel_path}")

    report = generate_report()
    options = generate_caption_options(meta or {"title": path_obj.stem}, report=report, ai_provider=ai_provider, api_key=api_key)
    timing = suggest_posting_time(report)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    conn = _connect(db_path)
    try:
        existing = None
        if clip_id:
            existing = conn.execute(
                "SELECT * FROM reel_drafts WHERE clip_id = ? AND status = 'draft' ORDER BY created_at DESC LIMIT 1",
                (clip_id,),
            ).fetchone()
        draft_id = existing["id"] if existing else f"draft_{uuid.uuid4().hex[:10]}"
        title = str(meta.get("post_title") or meta.get("title") or path_obj.stem)[:120]
        if existing:
            conn.execute(
                """
                UPDATE reel_drafts
                SET reel_path = ?, title = ?, options_json = ?, suggested_time = ?,
                    suggested_hhmm = ?, suggested_reason = ?, account_id = COALESCE(?, account_id)
                WHERE id = ?
                """,
                (
                    str(path_obj),
                    title,
                    json.dumps(options, ensure_ascii=False),
                    timing["suggested_time"],
                    timing["suggested_hhmm"],
                    timing["reason"],
                    account_id,
                    draft_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO reel_drafts (
                    id, clip_id, reel_path, title, options_json, selected_option,
                    approved_caption, suggested_time, suggested_hhmm, suggested_reason,
                    approved_time, status, account_id, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, NULL, ?, ?, ?, NULL, 'draft', ?, ?)
                """,
                (
                    draft_id,
                    clip_id,
                    str(path_obj),
                    title,
                    json.dumps(options, ensure_ascii=False),
                    timing["suggested_time"],
                    timing["suggested_hhmm"],
                    timing["reason"],
                    account_id,
                    now_iso,
                ),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM reel_drafts WHERE id = ?", (draft_id,)).fetchone()
        return _row_to_draft(row)
    finally:
        conn.close()


def list_drafts(status: Optional[str] = None, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    conn = _connect(db_path)
    try:
        if status:
            rows = conn.execute(
                "SELECT * FROM reel_drafts WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM reel_drafts ORDER BY created_at DESC").fetchall()
        return [_row_to_draft(r) for r in rows]
    finally:
        conn.close()


def get_draft(draft_id: str, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM reel_drafts WHERE id = ?", (draft_id,)).fetchone()
        return _row_to_draft(row) if row else None
    finally:
        conn.close()


def reject_draft(draft_id: str, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    conn = _connect(db_path)
    try:
        cur = conn.execute("UPDATE reel_drafts SET status = 'rejected' WHERE id = ? AND status IN ('draft', 'approved', 'failed')", (draft_id,))
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM reel_drafts WHERE id = ?", (draft_id,)).fetchone()
        return _row_to_draft(row) if row else None
    finally:
        conn.close()


# ------------------------------------------------------------------------------
# Quota / Daily 2-Post Cap & Publish Logging
# ------------------------------------------------------------------------------
def posts_published_today(db_path: Optional[Path] = None, today_local: Optional[str] = None) -> int:
    today_prefix = today_local or datetime.now().strftime("%Y-%m-%d")
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT logged_at FROM publish_log WHERE result_status = 'published'"
        ).fetchall()
    finally:
        conn.close()
    count = 0
    for r in rows:
        raw = str(r["logged_at"] or "")
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            local_day = (dt.astimezone() if dt.tzinfo else dt).strftime("%Y-%m-%d")
        except ValueError:
            local_day = raw[:10]
        if local_day == today_prefix:
            count += 1
    return count


def get_quota_status(account_id: Optional[str] = None, db_path: Optional[Path] = None) -> Dict[str, Any]:
    from pipeline import social_post as sp

    cap = get_ig_daily_cap()
    used_today = posts_published_today(db_path=db_path)
    api_limit: Optional[Dict[str, Any]] = None
    api_error: Optional[str] = None
    try:
        api_limit = sp.get_content_publishing_limit(account_id)
    except Exception as e:
        api_error = redact_secrets(str(e))
    return {
        "daily_cap": cap,
        "posts_today": used_today,
        "remaining_today": max(0, cap - used_today),
        "api_limit": api_limit,
        "api_limit_error": api_error,
    }


def _export_publish_log_csv(conn: sqlite3.Connection, csv_path: Optional[Path] = None) -> None:
    dest = Path(csv_path or _log_csv_path())
    dest.parent.mkdir(parents=True, exist_ok=True)
    rows = [dict(r) for r in conn.execute("SELECT * FROM publish_log ORDER BY id DESC").fetchall()]
    tmp = dest.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PUBLISH_LOG_CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    tmp.replace(dest)


def list_publish_logs(limit: int = 50, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT * FROM publish_log ORDER BY id DESC LIMIT ?", (max(1, limit),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _record_publish_log(
    conn: sqlite3.Connection,
    *,
    draft_id: Optional[str],
    clip_id: Optional[str],
    reel_path: str,
    account_id: Optional[str],
    caption_used: str,
    suggested_time: Optional[str],
    container_id: Optional[str],
    post_id: Optional[str],
    permalink: Optional[str],
    publish_status: Optional[str],
    result_status: str,
    error: Optional[str],
    csv_path: Optional[Path] = None,
) -> None:
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO publish_log (
            draft_id, clip_id, reel_path, account_id, caption_used, suggested_time,
            container_id, post_id, permalink, publish_status, result_status, error, logged_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            draft_id,
            clip_id,
            reel_path,
            account_id,
            caption_used[:2200],
            suggested_time,
            container_id,
            post_id,
            permalink,
            publish_status,
            result_status,
            redact_secrets(error or "") or None,
            now_iso,
        ),
    )
    conn.commit()
    _export_publish_log_csv(conn, csv_path=csv_path)


def approve_and_publish_draft(
    draft_id: str,
    *,
    option_index: Optional[int] = None,
    custom_caption: Optional[str] = None,
    approved_time: Optional[str] = None,
    publish_now: bool = True,
    account_id: Optional[str] = None,
    db_path: Optional[Path] = None,
    csv_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Approves a draft (never runs without explicit user action) and optionally publishes it
    immediately via official Instagram Graph API (media_type=REELS), enforcing the 2/day cap
    and Meta content_publishing_limit.
    """
    from pipeline import social_post as sp

    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM reel_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not row:
            raise KeyError(draft_id)
        draft = _row_to_draft(row)
        if draft["status"] == "published":
            return draft
        if draft["status"] == "rejected":
            raise sp.PostError("This draft was rejected and cannot be published.")
        if draft["status"] == "publishing":
            raise sp.PostError("This Reel is already being published.")

        options = draft.get("options") or []
        idx = int(option_index if option_index is not None else draft.get("selected_option") or 0)
        if options and not (0 <= idx < len(options)):
            idx = 0

        if custom_caption is not None and str(custom_caption).strip():
            caption = str(custom_caption).strip()[:2200]
        elif options:
            caption = str(options[idx].get("full_caption") or options[idx].get("caption") or "").strip()[:2200]
        else:
            caption = str(draft.get("title") or "").strip()[:2200]

        chosen_time = approved_time or draft.get("approved_time") or draft.get("suggested_time")
        chosen_acc = account_id or draft.get("account_id")
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

        conn.execute(
            """
            UPDATE reel_drafts
            SET selected_option = ?, approved_caption = ?, approved_time = ?,
                account_id = COALESCE(?, account_id),
                status = 'approved', approved_at = ?, error = NULL
            WHERE id = ?
            """,
            (idx, caption, chosen_time, chosen_acc, now_iso, draft_id),
        )
        conn.commit()

        if not publish_now:
            return _row_to_draft(conn.execute("SELECT * FROM reel_drafts WHERE id = ?", (draft_id,)).fetchone())

        mp4 = Path(draft["reel_path"])
        if not mp4.exists():
            err_msg = f"Reel file no longer exists on disk: {mp4}"
            conn.execute("UPDATE reel_drafts SET status = 'failed', error = ? WHERE id = ?", (err_msg, draft_id))
            _record_publish_log(
                conn,
                draft_id=draft_id,
                clip_id=draft.get("clip_id"),
                reel_path=str(mp4),
                account_id=chosen_acc,
                caption_used=caption,
                suggested_time=chosen_time,
                container_id=None,
                post_id=None,
                permalink=None,
                publish_status="ERROR",
                result_status="failed",
                error=err_msg,
                csv_path=csv_path,
            )
            raise sp.PostError(err_msg)

        # 1) Local daily cap check (default 2 posts per day)
        cap = get_ig_daily_cap()
        used_today = posts_published_today(db_path=db_path)
        if used_today >= cap:
            err_msg = f"Daily publishing cap reached ({used_today}/{cap} Reels published today). Wait until tomorrow."
            conn.execute("UPDATE reel_drafts SET status = 'approved', error = ? WHERE id = ?", (err_msg, draft_id))
            _record_publish_log(
                conn,
                draft_id=draft_id,
                clip_id=draft.get("clip_id"),
                reel_path=str(mp4),
                account_id=chosen_acc,
                caption_used=caption,
                suggested_time=chosen_time,
                container_id=None,
                post_id=None,
                permalink=None,
                publish_status="RATE_LIMITED",
                result_status="rate_limited",
                error=err_msg,
                csv_path=csv_path,
            )
            raise sp.PostError(err_msg)

        # 2) Official Instagram Content Publishing API rate limit check
        try:
            limit_info = sp.get_content_publishing_limit(chosen_acc)
            if int(limit_info.get("quota_remaining") or 0) <= 0:
                err_msg = (
                    f"Instagram API 24h publishing quota reached "
                    f"({limit_info.get('quota_usage')}/{limit_info.get('quota_total')})."
                )
                conn.execute("UPDATE reel_drafts SET status = 'approved', error = ? WHERE id = ?", (err_msg, draft_id))
                _record_publish_log(
                    conn,
                    draft_id=draft_id,
                    clip_id=draft.get("clip_id"),
                    reel_path=str(mp4),
                    account_id=chosen_acc,
                    caption_used=caption,
                    suggested_time=chosen_time,
                    container_id=None,
                    post_id=None,
                    permalink=None,
                    publish_status="RATE_LIMITED",
                    result_status="rate_limited",
                    error=err_msg,
                    csv_path=csv_path,
                )
                raise sp.PostError(err_msg)
        except sp.PostError as pe:
            if "quota reached" in str(pe).lower():
                raise
            logger.debug(f"content_publishing_limit pre-check skipped: {pe}")

        conn.execute("UPDATE reel_drafts SET status = 'publishing', error = NULL WHERE id = ?", (draft_id,))
        conn.commit()

        try:
            res = sp.post_instagram(mp4, caption, account_id=chosen_acc)
        except Exception as e:
            err_msg = redact_secrets(str(e))
            conn.execute("UPDATE reel_drafts SET status = 'failed', error = ? WHERE id = ?", (err_msg, draft_id))
            _record_publish_log(
                conn,
                draft_id=draft_id,
                clip_id=draft.get("clip_id"),
                reel_path=str(mp4),
                account_id=chosen_acc,
                caption_used=caption,
                suggested_time=chosen_time,
                container_id=None,
                post_id=None,
                permalink=None,
                publish_status="ERROR",
                result_status="failed",
                error=err_msg,
                csv_path=csv_path,
            )
            raise

        pub_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.execute(
            """
            UPDATE reel_drafts
            SET status = 'published', container_id = ?, publish_status = ?,
                post_id = ?, permalink = ?, published_at = ?, error = NULL
            WHERE id = ?
            """,
            (
                res.get("container_id"),
                res.get("publish_status") or "PUBLISHED",
                res.get("post_id"),
                res.get("url"),
                pub_iso,
                draft_id,
            ),
        )
        _record_publish_log(
            conn,
            draft_id=draft_id,
            clip_id=draft.get("clip_id"),
            reel_path=str(mp4),
            account_id=chosen_acc,
            caption_used=caption,
            suggested_time=chosen_time,
            container_id=res.get("container_id"),
            post_id=res.get("post_id"),
            permalink=res.get("url"),
            publish_status=res.get("publish_status") or "PUBLISHED",
            result_status="published",
            error=None,
            csv_path=csv_path,
        )
        logger.info(f"Published Reel draft {draft_id} -> post_id={res.get('post_id')} status={res.get('publish_status')}")
        return _row_to_draft(conn.execute("SELECT * FROM reel_drafts WHERE id = ?", (draft_id,)).fetchone())
    finally:
        conn.close()
