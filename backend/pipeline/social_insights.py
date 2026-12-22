"""
Insights: how posted clips are doing on YouTube Shorts and Instagram Reels.

Reads the connected accounts from social_post (tokens never leave the backend) and matches each
platform video back to our clip through the post queue's per-platform results (post_id or url).

YouTube (Data API v3, about 3 quota units a refresh out of the free 10,000 a day):
  channels.list (totals + uploads playlist) -> playlistItems.list (latest 50) -> videos.list.
  Watch time and average view duration come from the YouTube Analytics API when the sign-in
  allowed yt-analytics.readonly and the API is enabled in the user's Google Cloud project.
Instagram (Graph API): account followers / media count, the latest posts with likes and comments,
  and per-Reel insights (views, reach, shares, saved) when the token has the insights permission
  (instagram_manage_insights for Facebook Login, instagram_business_manage_insights for Instagram Login).

Several accounts per platform: each is read on its own ("accounts" list in the answer), and the
platform's top level adds them up (totals summed, posts merged, each row naming its account).

Missing permissions give a "reconnect" state with a plain message, never an error.
Results are cached for CACHE_SEC; a forced refresh is allowed at most every MIN_REFRESH_SEC.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger("autoshorts.social_insights")

CACHE_SEC = 300
MIN_REFRESH_SEC = 30
MAX_ITEMS = 50
MAX_IG_INSIGHTS = 30  # one Graph call per Reel
YT_READ_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
YT_ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
IG_FB_INSIGHTS_PERM = "instagram_manage_insights"
IG_IG_INSIGHTS_PERM = "instagram_business_manage_insights"
IG_METRICS = ["views", "reach", "shares", "saved"]
IG_WATCH_METRICS = ["ig_reels_avg_watch_time", "ig_reels_video_view_total_time"]

_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_scope_cache: Dict[str, List[str]] = {}
_lock = threading.RLock()


def _http_get(url: str, params: Optional[Dict[str, Any]] = None,
              headers: Optional[Dict[str, str]] = None) -> Tuple[int, Any]:
    """GET returning (status, json or {}). Tests replace this function."""
    r = httpx.get(url, params=params, headers=headers, timeout=25)
    try:
        return r.status_code, r.json()
    except Exception:
        from core.config import redact_secrets
        return r.status_code, {"error": {"message": redact_secrets(r.text[:300])}}


def _err(j: Any) -> Dict[str, Any]:
    from core.config import redact_secrets
    e = (j or {}).get("error") if isinstance(j, dict) else None
    if isinstance(e, dict):
        return {**e, "message": redact_secrets(str(e.get("message") or ""))}
    return {"message": redact_secrets(str(e or j)[:300])}


def _int(v: Any) -> Optional[int]:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _iso_seconds(dur: str) -> Optional[int]:
    """ISO 8601 duration (PT1M5S) -> seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


# ------------------------------------------------------------------------------
# Matching platform posts to our clips
# ------------------------------------------------------------------------------
def _yt_id(url: str) -> Optional[str]:
    m = re.search(r"(?:shorts/|watch\?v=|youtu\.be/)([A-Za-z0-9_-]{6,})", url or "")
    return m.group(1) if m else None


def _ig_code(url: str) -> Optional[str]:
    m = re.search(r"instagram\.com/(?:[^/]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", url or "")
    return m.group(1) if m else None


def _posted_clips() -> Dict[str, Dict[str, str]]:
    """{'youtube': {video_id: clip_id}, 'instagram': {media_id or 'code:'+shortcode: clip_id}}"""
    from core.post_queue import get_state
    out: Dict[str, Dict[str, str]] = {"youtube": {}, "instagram": {}}
    for item in get_state().get("items") or []:
        for key, res in (item.get("results") or {}).items():
            plat = (res or {}).get("platform") or key  # keyed by account id, or by platform (older results)
            if (res or {}).get("status") != "posted" or plat not in out:
                continue
            cid = item["clip_id"]
            if res.get("post_id"):
                out[plat][str(res["post_id"])] = cid
            url = res.get("url") or ""
            if plat == "youtube" and _yt_id(url):
                out[plat][_yt_id(url)] = cid
            if plat == "instagram" and _ig_code(url):
                out[plat]["code:" + _ig_code(url)] = cid
    return out


def _attach_clip(row: Dict[str, Any], clip_id: Optional[str]) -> Dict[str, Any]:
    from core.clip_library import find
    row["clip_id"] = clip_id
    row["clip_in_library"] = False
    row["hook"] = None
    if clip_id:
        meta = find(clip_id) or {}
        row["clip_in_library"] = bool(meta)
        row["hook"] = meta.get("hook_caption") or meta.get("post_title") or meta.get("title")
        if row.get("duration_sec") is None and meta.get("duration") is not None:
            try:
                row["duration_sec"] = round(float(meta["duration"]), 1)
            except (TypeError, ValueError):
                pass
    return row


# ------------------------------------------------------------------------------
# YouTube
# ------------------------------------------------------------------------------
def _yt_scopes(token: str) -> List[str]:
    if token not in _scope_cache:
        st, j = _http_get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": token})
        if len(_scope_cache) > 20:
            _scope_cache.clear()
        _scope_cache[token] = str((j or {}).get("scope") or "").split() if st == 200 else []
    return _scope_cache[token]


def _youtube_analytics(token: str, ids: List[str], since: str) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """(state, {video_id: {watch_minutes, avg_view_sec, avg_view_pct}})"""
    if not ids:
        return {"state": "ok", "message": None}, {}
    st, j = _http_get("https://youtubeanalytics.googleapis.com/v2/reports", params={
        "ids": "channel==MINE", "startDate": since, "endDate": datetime.now().strftime("%Y-%m-%d"),
        "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage",
        "dimensions": "video", "filters": "video==" + ",".join(ids[:200]), "sort": "-views",
        "maxResults": 200}, headers={"Authorization": f"Bearer {token}"})
    if st != 200:
        e = _err(j)
        msg = str(e.get("message") or "")
        reason = " ".join(str(x.get("reason") or "") for x in e.get("errors") or [] if isinstance(x, dict))
        if "has not been used" in msg or "disabled" in msg or "accessNotConfigured" in reason:
            link = re.search(r"https://console\.developers\.google\.com/\S+", msg)
            return {"state": "api_disabled", "enable_url": link.group(0).rstrip(".") if link else
                    "https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com",
                    "message": "Turn on the YouTube Analytics API in your Google Cloud project to see watch time, "
                               "then refresh (it can take a few minutes to start working)."}, {}
        if st in (401, 403):
            return {"state": "reconnect", "message": "Reconnect YouTube and allow \"View YouTube Analytics reports\" "
                                                     "to see watch time."}, {}
        return {"state": "error", "message": f"YouTube Analytics did not answer: {msg[:200]}"}, {}
    cols = [c.get("name") for c in j.get("columnHeaders") or []]
    out = {}
    for row in j.get("rows") or []:
        r = dict(zip(cols, row))
        out[str(r.get("video"))] = {"watch_minutes": r.get("estimatedMinutesWatched"),
                                    "avg_view_sec": r.get("averageViewDuration"),
                                    "avg_view_pct": r.get("averageViewPercentage")}
    return {"state": "ok", "message": None}, out


def _not_connected(platform: str) -> Dict[str, Any]:
    label = "YouTube" if platform == "youtube" else "Instagram"
    return {"connected": False, "name": None, "state": "not_connected", "totals": None, "analytics": None,
            "items": [], "accounts": [], "message": f"Connect {label} in Settings to see its numbers."}


def youtube_insights(acc: Dict[str, Any]) -> Dict[str, Any]:
    from pipeline import social_post as sp
    base: Dict[str, Any] = {"connected": True, "account_id": acc["id"], "name": acc.get("name"), "state": "ok",
                            "message": None, "totals": None, "analytics": None, "items": []}
    try:
        token = sp._youtube_token(acc["id"])
    except sp.PostError as e:
        return {**base, "state": "reconnect", "message": str(e)}
    scopes = _yt_scopes(token)
    if scopes and YT_READ_SCOPE not in scopes:
        return {**base, "state": "reconnect",
                "message": "This YouTube sign-in only allows uploads. Reconnect YouTube and allow it to view your "
                           "channel to see views and likes."}
    auth = {"Authorization": f"Bearer {token}"}
    yt = "https://www.googleapis.com/youtube/v3"
    st, j = _http_get(f"{yt}/channels", params={"part": "snippet,statistics,contentDetails", "mine": "true"}, headers=auth)
    if st in (401, 403):
        msg = str(_err(j).get("message") or "")
        if "quota" in msg.lower():
            return {**base, "state": "error", "message": "YouTube's daily quota is used up. Numbers come back after "
                                                         "midnight Pacific time."}
        return {**base, "state": "reconnect", "message": "YouTube refused to show channel stats. Reconnect YouTube "
                                                         "and allow it to view your channel."}
    if st != 200 or not (j.get("items") or []):
        return {**base, "state": "error", "message": f"YouTube did not return the channel: {_err(j).get('message')}"}
    ch = j["items"][0]
    s = ch.get("statistics") or {}
    base["name"] = (ch.get("snippet") or {}).get("title") or base["name"]
    base["totals"] = {"subscribers": None if s.get("hiddenSubscriberCount") else _int(s.get("subscriberCount")),
                      "views": _int(s.get("viewCount")), "videos": _int(s.get("videoCount"))}
    uploads = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    posted = _posted_clips()["youtube"]
    ids: List[str] = []
    if uploads:
        st, pl = _http_get(f"{yt}/playlistItems", params={"part": "contentDetails", "playlistId": uploads,
                                                          "maxResults": MAX_ITEMS}, headers=auth)
        if st == 200:
            ids = [i["contentDetails"]["videoId"] for i in pl.get("items") or [] if i.get("contentDetails")]
    ids += [v for v in posted if v not in ids]
    ids = ids[:MAX_ITEMS]
    if ids:
        st, vj = _http_get(f"{yt}/videos", params={"part": "snippet,statistics,contentDetails,status",
                                                   "id": ",".join(ids), "maxResults": MAX_ITEMS}, headers=auth)
        for v in (vj.get("items") or []) if st == 200 else []:
            sn, stt = v.get("snippet") or {}, v.get("statistics") or {}
            thumbs = sn.get("thumbnails") or {}
            row = {"platform": "youtube", "account_id": acc["id"], "account": base["name"], "post_id": v["id"], "url": f"https://youtube.com/shorts/{v['id']}",
                   "title": sn.get("title"), "published_at": sn.get("publishedAt"),
                   "thumbnail": (thumbs.get("medium") or thumbs.get("default") or {}).get("url"),
                   "duration_sec": _iso_seconds((v.get("contentDetails") or {}).get("duration")),
                   "privacy": (v.get("status") or {}).get("privacyStatus"),
                   "views": _int(stt.get("viewCount")), "likes": _int(stt.get("likeCount")),
                   "comments": _int(stt.get("commentCount")), "shares": None, "saved": None, "reach": None,
                   "watch_minutes": None, "avg_view_sec": None, "avg_view_pct": None}
            base["items"].append(_attach_clip(row, posted.get(v["id"])))
    # Watch time (YouTube Analytics API)
    if scopes and YT_ANALYTICS_SCOPE not in scopes:
        base["analytics"] = {"state": "reconnect", "message": "Reconnect YouTube and allow \"View YouTube Analytics "
                                                             "reports\" to see watch time and average view length."}
    else:
        dates = [r["published_at"][:10] for r in base["items"] if r.get("published_at")]
        state, by_id = _youtube_analytics(token, [r["post_id"] for r in base["items"]], min(dates) if dates else "2020-01-01")
        base["analytics"] = state
        for r in base["items"]:
            r.update(by_id.get(r["post_id"]) or {})
    base["items"].sort(key=lambda r: r.get("published_at") or "", reverse=True)
    return base


# ------------------------------------------------------------------------------
# Instagram
# ------------------------------------------------------------------------------
def _ig_metric_values(j: Dict[str, Any]) -> Dict[str, Optional[int]]:
    out = {}
    for m in j.get("data") or []:
        val = (m.get("total_value") or {}).get("value")
        if val is None and m.get("values"):
            val = (m["values"][0] or {}).get("value")
        out[m.get("name")] = _int(val)
    return out


def _ig_insight(base: str, token: str, media_id: str, metrics: List[str]) -> Tuple[int, Any]:
    return _http_get(f"{base}/{media_id}/insights", params={"metric": ",".join(metrics), "access_token": token})


def _is_permission_error(st: int, j: Any) -> bool:
    e = _err(j)
    return st in (400, 403) and (_int(e.get("code")) in (10, 200, 190) or "permission" in str(e.get("message")).lower())


def instagram_insights(acc: Dict[str, Any]) -> Dict[str, Any]:
    from core.config import get_ig_graph_host
    from pipeline import social_post as sp
    base: Dict[str, Any] = {"connected": True, "account_id": acc["id"], "name": acc.get("name"), "state": "ok",
                            "message": None, "totals": None, "analytics": None, "items": [],
                            "token_health": sp.token_health(acc)}
    try:
        ig = sp._instagram_account(acc["id"])
    except sp.PostError as e:
        return {**base, "state": "reconnect", "message": str(e)}
    base["token_health"] = sp.token_health(ig)
    host, token, uid = get_ig_graph_host(ig.get("host")), ig["access_token"], ig["user_id"]
    ver = sp._graph_version()
    gbase = f"https://{host}/{ver}"
    st, j = _http_get(f"{gbase}/{uid}", params={"fields": "username,followers_count,media_count", "access_token": token})
    if st != 200:
        if _is_permission_error(st, j):
            return {**base, "state": "reconnect", "message": "Instagram refused this token (it may have expired). "
                                                             "Update IG_ACCESS_TOKEN in .env or paste a new one in Settings."}
        return {**base, "state": "error", "message": f"Instagram did not answer: {_err(j).get('message')}"}
    base["name"] = j.get("username") or base["name"]
    base["totals"] = {"followers": _int(j.get("followers_count")), "posts": _int(j.get("media_count"))}
    st, mj = _http_get(f"{gbase}/{uid}/media", params={
        "fields": "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count,thumbnail_url",
        "limit": MAX_ITEMS, "access_token": token})
    posted = _posted_clips()["instagram"]
    for m in (mj.get("data") or []) if st == 200 else []:
        if m.get("media_product_type") != "REELS" and m.get("media_type") != "VIDEO":
            continue
        code = _ig_code(m.get("permalink") or "")
        cid = posted.get(str(m["id"])) or (posted.get("code:" + code) if code else None)
        caption = (m.get("caption") or "").strip()
        row = {"platform": "instagram", "account_id": acc["id"], "account": base["name"], "post_id": str(m["id"]), "url": m.get("permalink"),
               "title": caption.splitlines()[0][:120] if caption else None, "caption": caption,
               "published_at": m.get("timestamp"),
               "thumbnail": m.get("thumbnail_url"), "duration_sec": None, "privacy": None,
               "views": None, "likes": _int(m.get("like_count")), "comments": _int(m.get("comments_count")),
               "shares": None, "saved": None, "reach": None,
               "watch_minutes": None, "watch_time_sec": None, "avg_view_sec": None, "avg_view_pct": None}
        base["items"].append(_attach_clip(row, cid))

    # Per-Reel insights need the insights permission.
    perm = IG_FB_INSIGHTS_PERM if host == "graph.facebook.com" else IG_IG_INSIGHTS_PERM
    reconnect = {"state": "reconnect", "permission": perm,
                 "message": f"Views, reach, watch time, shares and saves need the {perm} permission. Generate a new Instagram "
                            f"token with {perm} ticked and update .env (or paste it in Settings)."}
    if host == "graph.facebook.com":
        granted = sp._granted_permissions(token)
        if granted and perm not in granted:
            base["analytics"] = reconnect
            return base
    todo = base["items"][:MAX_IG_INSIGHTS]
    if not todo:
        base["analytics"] = {"state": "ok", "message": None}
        return base
    metrics = list(IG_METRICS) + list(IG_WATCH_METRICS)
    st, first = _ig_insight(gbase, token, todo[0]["post_id"], metrics)
    if st != 200 and _int(_err(first).get("code")) == 100:
        # Graph API insights are all-or-nothing: drop watch metrics first if unsupported, then views.
        metrics = list(IG_METRICS)
        st, first = _ig_insight(gbase, token, todo[0]["post_id"], metrics)
        if st != 200 and _int(_err(first).get("code")) == 100:
            metrics = [m for m in metrics if m != "views"]
            st, first = _ig_insight(gbase, token, todo[0]["post_id"], metrics)
    if st != 200:
        base["analytics"] = reconnect if _is_permission_error(st, first) else \
            {"state": "error", "message": f"Instagram insights did not answer: {_err(first).get('message')}"}
        return base
    results = {todo[0]["post_id"]: first}

    def _fetch_one(r: Dict[str, Any]) -> Tuple[int, Any]:
        s2, j2 = _ig_insight(gbase, token, r["post_id"], metrics)
        if s2 != 200 and _int(_err(j2).get("code")) == 100 and any(m in metrics for m in IG_WATCH_METRICS):
            s2, j2 = _ig_insight(gbase, token, r["post_id"], list(IG_METRICS))
        return s2, j2

    with ThreadPoolExecutor(max_workers=6) as ex:
        for row, (s2, j2) in zip(todo[1:], ex.map(_fetch_one, todo[1:])):
            if s2 == 200:
                results[row["post_id"]] = j2
    for row in todo:
        if row["post_id"] in results:
            vals = _ig_metric_values(results[row["post_id"]])
            row.update({k: v for k, v in vals.items() if k in IG_METRICS})
            avg_ms = vals.get("ig_reels_avg_watch_time")
            tot_ms = vals.get("ig_reels_video_view_total_time")
            if avg_ms is not None:
                row["avg_view_sec"] = round(avg_ms / 1000.0, 2)
            if tot_ms is not None:
                row["watch_time_sec"] = round(tot_ms / 1000.0, 2)
                row["watch_minutes"] = round(tot_ms / 60000.0, 2)
    base["analytics"] = {"state": "ok", "message": None}
    return base


# ------------------------------------------------------------------------------
# Both, cached
# ------------------------------------------------------------------------------
def _safe(fn, platform: str, acc: Dict[str, Any]) -> Dict[str, Any]:
    from core.config import redact_secrets
    base = {"connected": True, "account_id": acc["id"], "name": acc.get("name"), "state": "error",
            "totals": None, "analytics": None, "items": []}
    try:
        return fn(acc)
    except httpx.HTTPError as e:
        return {**base, "message": f"Could not reach {platform}: {redact_secrets(str(e))}. Check the internet connection and press Refresh."}
    except Exception as e:
        logger.exception(f"{platform} insights failed")
        return {**base, "message": f"Unexpected error reading {platform} stats: {redact_secrets(str(e))[:200]}"}


def _combine(platform: str, per: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One platform block: a single account as it is; several added up, each kept under "accounts"."""
    if not per:
        return _not_connected(platform)
    if len(per) == 1:
        return {**per[0], "accounts": per}
    ok = [p for p in per if p.get("state") == "ok"]
    totals: Optional[Dict[str, Any]] = None
    for p in per:
        for k, v in (p.get("totals") or {}).items():
            totals = totals or {}
            totals[k] = (totals.get(k) or 0) + v if isinstance(v, int) else totals.get(k)
    bad = [p for p in per if p.get("state") != "ok"]
    analytics = next((p["analytics"] for p in ok if (p.get("analytics") or {}).get("state") != "ok"), None) \
        or (ok[0].get("analytics") if ok else None)
    items = [r for p in per for r in p.get("items") or []]
    items.sort(key=lambda r: r.get("published_at") or "", reverse=True)
    return {"connected": True, "name": ", ".join(str(p.get("name") or "?") for p in per),
            "state": "ok" if ok else bad[0]["state"],
            "message": "; ".join(f"{p.get('name')}: {p.get('message')}" for p in bad if p.get("message")) or None,
            "totals": totals, "analytics": analytics, "token_health": per[0].get("token_health"),
            "items": items, "accounts": per}


def get_insights(force: bool = False) -> Dict[str, Any]:
    with _lock:
        now = time.time()
        cached = _cache.get("all")
        age = now - cached[0] if cached else None
        if cached and (age < CACHE_SEC and not force or age < MIN_REFRESH_SEC):
            return {**cached[1], "cached": True}
        from pipeline import social_post as sp
        st = sp.accounts_status()
        yts = [a for a in sp.list_accounts("youtube") if any(x["id"] == a["id"] for x in st["youtube"]["accounts"])]
        igs = [a for a in sp.list_accounts("instagram") if any(x["id"] == a["id"] for x in st["instagram"]["accounts"])]
        data = {"youtube": _combine("youtube", [_safe(youtube_insights, "YouTube", a) for a in yts]),
                "instagram": _combine("instagram", [_safe(instagram_insights, "Instagram", a) for a in igs]),
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "cache_sec": CACHE_SEC}
        _cache["all"] = (now, data)
        return {**data, "cached": False}


def clear_cache() -> None:
    with _lock:
        _cache.clear()
        _scope_cache.clear()
