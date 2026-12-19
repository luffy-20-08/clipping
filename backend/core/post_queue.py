"""
Post queue: edited clips wait here and go out to YouTube Shorts / Instagram Reels at the times the
user set (e.g. 12:00, 18:00, 21:00), one clip per time slot, oldest first.

Saved in storage/post_queue.json, so the queue survives restarts. A slot the backend was off for
is still taken if it started at most SLOT_GRACE_MIN ago. Each clip goes to one or more connected
accounts (several YouTube channels / Instagram accounts are allowed). Each account is tracked
separately: if YouTube worked and Instagram failed, a retry posts to Instagram only. Results are
keyed by account id; older results keyed "youtube" / "instagram" belong to the legacy accounts. The file posted is whatever
the clip is at that moment, so a clip edited again after queueing goes out in its newest version.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import STORAGE_DIR, get_ig_daily_cap, get_ig_draft_mode_default

logger = logging.getLogger("autoshorts.post_queue")

QUEUE_FILE = STORAGE_DIR / "post_queue.json"
SLOT_GRACE_MIN = 30
CHECK_EVERY_SEC = 30
DEFAULT_SCHEDULE = {
    "enabled": True,
    "times": ["12:00", "18:00", "21:00"],
    "platforms": ["youtube", "instagram"],
    # None = every connected account of those platforms; a list = only these account ids
    "accounts": None,
    "youtube_privacy": "public",
    "queue_edits_by_default": True,
    "draft_mode": get_ig_draft_mode_default(),
    "daily_ig_cap": get_ig_daily_cap(),
}
_lock = threading.Lock()
_posting = asyncio.Lock()


def _load() -> Dict[str, Any]:
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    data.setdefault("items", [])
    data["schedule"] = {**DEFAULT_SCHEDULE, **(data.get("schedule") or {})}
    return data


def _save(data: Dict[str, Any]) -> None:
    tmp = QUEUE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(QUEUE_FILE)


def _clean_times(times: List[str]) -> List[str]:
    out = set()
    for t in times or []:
        try:
            out.add(datetime.strptime(str(t).strip(), "%H:%M").strftime("%H:%M"))
        except ValueError:
            continue
    return sorted(out)


# ------------------------------------------------------------------------------
# Queue state
# ------------------------------------------------------------------------------
def get_state() -> Dict[str, Any]:
    with _lock:
        data = _load()
    data["next_slot"] = _next_slot(data["schedule"])
    return data


def set_schedule(changes: Dict[str, Any]) -> Dict[str, Any]:
    from pipeline.social_post import PLATFORMS
    with _lock:
        data = _load()
        sch = data["schedule"]
        if "enabled" in changes:
            sch["enabled"] = bool(changes["enabled"])
        if "times" in changes:
            sch["times"] = _clean_times(changes["times"])
        if "platforms" in changes:
            sch["platforms"] = [p for p in changes["platforms"] if p in PLATFORMS]
        if "accounts" in changes:
            sch["accounts"] = None if changes["accounts"] is None else [str(a) for a in changes["accounts"]]
        if changes.get("youtube_privacy") in ("public", "unlisted", "private"):
            sch["youtube_privacy"] = changes["youtube_privacy"]
        if "queue_edits_by_default" in changes:
            sch["queue_edits_by_default"] = bool(changes["queue_edits_by_default"])
        if "draft_mode" in changes:
            sch["draft_mode"] = bool(changes["draft_mode"])
        _save(data)
    return sch


def _text_for(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Title, caption and hashtags from the clip's sidecar (reel post fields first).
    A clip made for a campaign also gets the campaign's required hashtags and @mentions."""
    tags = [t if t.startswith("#") else f"#{t}" for t in (meta.get("hashtags") or []) if t]
    title = meta.get("post_title") or meta.get("title") or "Clip"
    caption = meta.get("post_description") or meta.get("hook_caption") or title
    camp = meta.get("campaign") or {}
    if camp:
        from pipeline.campaigns import post_text_for
        title, caption, tags = post_text_for(camp, str(title), str(caption), tags)
    return {"title": str(title)[:100], "caption": str(caption)[:1800], "hashtags": tags[:15]}


def _resolve_targets(platforms: Optional[List[str]], accounts: Optional[List[str]],
                     schedule: Dict[str, Any]) -> List[str]:
    """Account ids to post to: the given ones, else the schedule's choice, else every connected
    account of the platforms."""
    from pipeline.social_post import list_accounts
    known = {a["id"]: a.get("platform") for a in list_accounts()}
    if accounts:
        return [a for a in accounts if a in known]
    plats = [p for p in (platforms or schedule.get("platforms") or []) if p in ("youtube", "instagram")]
    chosen = schedule.get("accounts")
    if chosen is not None:
        return [a for a in chosen if a in known and known[a] in plats]
    return [a for a, p in known.items() if p in plats]


def _platforms_of(account_ids: List[str]) -> List[str]:
    from pipeline.social_post import list_accounts
    plat = {a["id"]: a.get("platform") for a in list_accounts()}
    out: List[str] = []
    for a in account_ids:
        if plat.get(a) and plat[a] not in out:
            out.append(plat[a])
    return out


def enqueue(clip_id: str, platforms: Optional[List[str]] = None, title: Optional[str] = None,
            caption: Optional[str] = None, hashtags: Optional[List[str]] = None,
            accounts: Optional[List[str]] = None, draft: bool = False) -> Dict[str, Any]:
    """Adds a clip (or updates it, if it is already waiting). Text defaults come from the clip."""
    from core.clip_library import find
    meta = find(clip_id)
    if not meta:
        raise KeyError(clip_id)
    text = _text_for(meta)
    with _lock:
        data = _load()
        sch = data["schedule"]
        plats = [p for p in (platforms or sch["platforms"]) if p in ("youtube", "instagram")]
        # A campaign clip only goes where the campaign pays (when it names YouTube / Instagram).
        camp_plats = [p for p in ((meta.get("campaign") or {}).get("platforms") or []) if p in ("youtube", "instagram")]
        if camp_plats and not accounts:
            plats = [p for p in plats if p in camp_plats] or camp_plats
        targets = _resolve_targets(plats, accounts, {} if platforms else sch)
        if not targets and not accounts and not platforms:
            targets = _resolve_targets(plats, None, {})
        if targets:
            plats = _platforms_of(targets)
        item = next((i for i in data["items"] if i["clip_id"] == clip_id and i["status"] in ("queued", "failed")), None)
        if item is None:
            item = {"id": uuid.uuid4().hex[:10], "clip_id": clip_id, "added_at": datetime.now().isoformat(timespec="seconds"),
                    "results": {}}
            data["items"].append(item)
        item.update({
            "clip_title": meta.get("post_title") or meta.get("title") or clip_id,
            "platforms": plats or ["youtube"],
            "accounts": targets,
            "campaign": {k: (meta.get("campaign") or {}).get(k) for k in ("id", "title", "source_name", "url")}
            if (meta.get("campaign") or {}).get("id") else None,
            "title": title if title is not None else item.get("title") or text["title"],
            "caption": caption if caption is not None else item.get("caption") or text["caption"],
            "hashtags": hashtags if hashtags is not None else item.get("hashtags") or text["hashtags"],
            "status": "draft" if draft else "queued", "error": None,
        })
        _save(data)
        return dict(item)


def update_item(item_id: str, changes: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _lock:
        data = _load()
        item = next((i for i in data["items"] if i["id"] == item_id), None)
        if not item:
            return None
        for k in ("title", "caption"):
            if k in changes:
                item[k] = str(changes[k] or "")[:2000]
        if "hashtags" in changes:
            item["hashtags"] = [str(t).strip() for t in changes["hashtags"] if str(t).strip()][:15]
        if "platforms" in changes:
            item["platforms"] = [p for p in changes["platforms"] if p in ("youtube", "instagram")] or item["platforms"]
            item["accounts"] = _resolve_targets(item["platforms"], None, {})
        if "accounts" in changes:
            targets = _resolve_targets(None, [str(a) for a in changes["accounts"] or []], {})
            if targets:
                item["accounts"], item["platforms"] = targets, _platforms_of(targets)
        _save(data)
        return dict(item)


def remove_item(item_id: str) -> bool:
    with _lock:
        data = _load()
        before = len(data["items"])
        data["items"] = [i for i in data["items"] if i["id"] != item_id or i["status"] == "posting"]
        _save(data)
        return len(data["items"]) < before


def move_item(item_id: str, direction: int) -> bool:
    """Moves a waiting clip earlier (-1) or later (+1) among the waiting clips."""
    with _lock:
        data = _load()
        items = data["items"]
        idx = next((n for n, i in enumerate(items) if i["id"] == item_id), None)
        if idx is None:
            return False
        waiting = [n for n, i in enumerate(items) if i["status"] == "queued"]
        if idx not in waiting:
            return False
        pos = waiting.index(idx) + direction
        if 0 <= pos < len(waiting):
            j = waiting[pos]
            items[idx], items[j] = items[j], items[idx]
            _save(data)
        return True


def drop_clips(clip_ids: set) -> int:
    """Takes deleted clips off the queue (waiting or failed ones; posted history stays)."""
    with _lock:
        data = _load()
        before = len(data["items"])
        data["items"] = [i for i in data["items"]
                         if not (i["clip_id"] in clip_ids and i["status"] in ("queued", "failed", "partial"))]
        _save(data)
        return before - len(data["items"])


def queued_clip_ids() -> List[str]:
    with _lock:
        return [i["clip_id"] for i in _load()["items"] if i["status"] in ("queued", "posting")]


# ------------------------------------------------------------------------------
# Posting
# ------------------------------------------------------------------------------
def _set_item(item_id: str, **fields) -> None:
    with _lock:
        data = _load()
        for i in data["items"]:
            if i["id"] == item_id:
                for k, v in fields.items():
                    if k == "results":
                        i.setdefault("results", {}).update(v)
                    else:
                        i[k] = v
        _save(data)


def _post_item_sync(item: Dict[str, Any], privacy: str) -> Dict[str, Any]:
    from core.clip_library import find
    from pipeline.social_post import PostError, post_instagram, post_youtube
    meta = find(item["clip_id"])
    if not meta or not Path(meta["file_path"]).exists():
        _set_item(item["id"], status="failed", error="The clip was deleted from My Clips.")
        return {}
    mp4 = Path(meta["file_path"])
    tags = item.get("hashtags") or []
    tag_line = " ".join(tags)
    from pipeline.social_post import LEGACY_IDS, account_label, list_accounts
    known = {a["id"]: a.get("platform") for a in list_accounts()}
    targets = [a for a in item.get("accounts") or [] if a in known]
    if not targets:  # queued before an account was connected, or the chosen one was removed
        targets = _resolve_targets(item.get("platforms"), None, {})
    if not targets:
        _set_item(item["id"], status="failed",
                  error="No connected account for " + " / ".join(item.get("platforms") or ["this post"])
                        + ". Connect one on the Posting page and press Retry.")
        return {}
    prior = item.get("results") or {}

    def result_of(aid: str, res_map: Dict[str, Any]) -> Dict[str, Any]:
        plat = known[aid]
        return res_map.get(aid) or (res_map.get(plat) if aid == LEGACY_IDS.get(plat) else None) or {}

    results: Dict[str, Any] = {}
    for aid in targets:
        plat = known[aid]
        if result_of(aid, prior).get("status") == "posted":
            continue  # already out there (retry of a partly failed post)
        label = account_label(aid)
        try:
            if plat == "youtube":
                desc = f"{item.get('caption') or ''}\n\n{tag_line}".strip()
                res = post_youtube(mp4, item.get("title") or meta.get("title") or mp4.stem, desc, tags, privacy,
                                   account_id=aid)
            else:
                res = post_instagram(mp4, f"{item.get('caption') or item.get('title') or ''}\n\n{tag_line}".strip(),
                                     account_id=aid)
            results[aid] = {"status": "posted", "platform": plat, "account": label, "url": res.get("url"),
                            "post_id": res.get("post_id"), "note": res.get("note"),
                            "at": datetime.now().isoformat(timespec="seconds")}
            logger.info(f"Posted clip {item['clip_id']} to {plat} {label}: {res.get('url')}")
        except PostError as e:
            results[aid] = {"status": "failed", "platform": plat, "account": label, "error": str(e),
                            "at": datetime.now().isoformat(timespec="seconds")}
            logger.warning(f"Posting clip {item['clip_id']} to {plat} {label} failed: {e}")
        except Exception as e:
            logger.exception(f"Posting clip {item['clip_id']} to {plat} {label} crashed")
            results[aid] = {"status": "failed", "platform": plat, "account": label,
                            "error": f"Unexpected error: {str(e)[:200]}",
                            "at": datetime.now().isoformat(timespec="seconds")}
        _set_item(item["id"], results={aid: results[aid]})
    merged = {**prior, **results}
    ok = [a for a in targets if result_of(a, merged).get("status") == "posted"]
    failed = [a for a in targets if a not in ok]
    status = "posted" if not failed else ("partial" if ok else "failed")
    err = "; ".join(f"{known[a]} {account_label(a)}: {merged[a].get('error')}" for a in failed if merged.get(a)) or None
    _set_item(item["id"], status=status, error=err, accounts=targets, platforms=_platforms_of(targets),
              posted_at=datetime.now().isoformat(timespec="seconds"))
    return merged


async def post_now(item_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Posts one clip: the given one, or the next waiting one. One post at a time."""
    async with _posting:
        with _lock:
            data = _load()
            waiting = [i for i in data["items"] if i["status"] in ("queued", "failed", "partial")]
            item = next((i for i in waiting if i["id"] == item_id), None) if item_id else \
                next((i for i in data["items"] if i["status"] == "queued"), None)
            privacy = data["schedule"].get("youtube_privacy") or "public"
        if not item:
            return None
        _set_item(item["id"], status="posting", error=None)
        await asyncio.get_running_loop().run_in_executor(None, lambda: _post_item_sync(item, privacy))
        with _lock:
            return next((i for i in _load()["items"] if i["id"] == item["id"]), None)


def _slots_today(sch: Dict[str, Any], now: datetime) -> List[datetime]:
    out = []
    for t in sch.get("times") or []:
        h, m = map(int, t.split(":"))
        out.append(now.replace(hour=h, minute=m, second=0, microsecond=0))
    return sorted(out)


def _next_slot(sch: Dict[str, Any]) -> Optional[str]:
    if not sch.get("enabled") or not sch.get("times"):
        return None
    now = datetime.now()
    for day in (0, 1):
        for s in _slots_today(sch, now + timedelta(days=day)):
            if s > now:
                return s.isoformat(timespec="minutes")
    return None


def _due_slot() -> Optional[str]:
    """The current slot's key if it started within the grace time and has not been used."""
    with _lock:
        data = _load()
    sch = data["schedule"]
    if not sch.get("enabled"):
        return None
    now = datetime.now()
    due = [s for s in _slots_today(sch, now) if s <= now < s + timedelta(minutes=SLOT_GRACE_MIN)]
    if not due:
        return None
    key = due[-1].strftime("%Y-%m-%d %H:%M")
    return None if data.get("last_slot") == key else key


async def scheduler_loop() -> None:
    """Started at backend startup: posts the next waiting clip at each scheduled time."""
    # A clip marked "posting" when the backend stopped never finished: let it go out again.
    with _lock:
        data = _load()
        for i in data["items"]:
            if i["status"] == "posting":
                i["status"] = "queued"
        _save(data)
    while True:
        try:
            key = _due_slot()
            if key:
                with _lock:
                    data = _load()
                    has_waiting = any(i["status"] == "queued" for i in data["items"])
                    data["last_slot"] = key
                    _save(data)
                if has_waiting:
                    logger.info(f"Post queue: time slot {key}, posting the next clip")
                    await post_now()
        except Exception:
            logger.exception("Post queue scheduler error")
        await asyncio.sleep(CHECK_EVERY_SEC)
