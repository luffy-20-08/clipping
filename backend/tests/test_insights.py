"""Insights: YouTube + Instagram stats, matching posts to our clips, missing-permission states, cache.

Runs against a temporary storage folder with fake API answers; makes no network calls.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_insights.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="insights_"))
os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.clip_library as lib  # noqa: E402
import core.post_queue as pq  # noqa: E402
import pipeline.social_insights as si  # noqa: E402
import pipeline.social_post as sp  # noqa: E402

sp.ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
pq.QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
CLIPS = {
    "c1": {"id": "c1", "title": "Clip one", "hook_caption": "Bro did NOT see that 😭"},
    "c2": {"id": "c2", "title": "Clip two", "post_title": "Kai cant drive"},
}
lib.find = lambda cid: CLIPS.get(cid)

# Two clips posted through the queue: c1 to YouTube (old result: url only) and Instagram (with post_id),
# c2 to Instagram with only a permalink.
pq._save({"items": [
    {"id": "q1", "clip_id": "c1", "status": "posted", "results": {
        "youtube": {"status": "posted", "url": "https://youtube.com/shorts/VID111"},
        "instagram": {"status": "posted", "url": "https://www.instagram.com/reel/AAA/", "post_id": "M1"}}},
    {"id": "q2", "clip_id": "c2", "status": "posted", "results": {
        "instagram": {"status": "posted", "url": "https://www.instagram.com/reel/BBB/"}}},
    {"id": "q3", "clip_id": "c2", "status": "failed", "results": {
        "youtube": {"status": "failed", "error": "quota"}}},
]})

STATE = {"yt_scope": f"{si.YT_READ_SCOPE} https://www.googleapis.com/auth/youtube.upload",
         "ig_perms": ["instagram_basic", "instagram_content_publish"], "analytics": "ok", "calls": []}


def fake_get(url, params=None, headers=None):
    STATE["calls"].append(url)
    if "tokeninfo" in url:
        return 200, {"scope": STATE["yt_scope"]}
    if url.endswith("/channels"):
        return 200, {"items": [{"snippet": {"title": "mystrico"},
                                "statistics": {"subscriberCount": "15", "viewCount": "8615", "videoCount": "2"},
                                "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
    if url.endswith("/playlistItems"):
        return 200, {"items": [{"contentDetails": {"videoId": "VID222"}}, {"contentDetails": {"videoId": "VID111"}}]}
    if url.endswith("/videos"):
        assert set(params["id"].split(",")) == {"VID111", "VID222"}
        return 200, {"items": [
            {"id": "VID111", "snippet": {"title": "Bro", "publishedAt": "2026-11-20T10:00:00Z"},
             "statistics": {"viewCount": "900", "likeCount": "10", "commentCount": "2"},
             "contentDetails": {"duration": "PT28S"}, "status": {"privacyStatus": "public"}},
            {"id": "VID222", "snippet": {"title": "Other", "publishedAt": "2026-11-25T10:00:00Z"},
             "statistics": {"viewCount": "50"}, "contentDetails": {"duration": "PT1M5S"}}]}
    if "youtubeanalytics" in url:
        if STATE["analytics"] == "disabled":
            return 403, {"error": {"code": 403, "message": "YouTube Analytics API has not been used in project 1 before "
                                   "or it is disabled. Enable it by visiting https://console.developers.google.com/apis/"
                                   "api/youtubeanalytics.googleapis.com/overview?project=1 then retry."}}
        return 200, {"columnHeaders": [{"name": n} for n in ("video", "views", "estimatedMinutesWatched",
                                                             "averageViewDuration", "averageViewPercentage")],
                     "rows": [["VID111", 900, 300, 20, 71.4]]}
    if url.endswith("/me/permissions"):
        return 200, {"data": [{"permission": p, "status": "granted"} for p in STATE["ig_perms"]]}
    if url.endswith("/IGU"):
        return 200, {"username": "ro_0ks9", "followers_count": 5, "media_count": 3}
    if url.endswith("/IGU/media"):
        return 200, {"data": [
            {"id": "M1", "media_product_type": "REELS", "permalink": "https://www.instagram.com/reel/AAA/",
             "caption": "Bro did NOT see that\n#gta6", "like_count": 4, "comments_count": 1, "timestamp": "2026-11-20T01:00:06+0000"},
            {"id": "M2", "media_product_type": "REELS", "permalink": "https://www.instagram.com/reel/BBB/",
             "like_count": 13, "comments_count": 0, "timestamp": "2026-11-19T01:00:06+0000"},
            {"id": "M3", "media_product_type": "FEED", "media_type": "IMAGE", "permalink": "https://www.instagram.com/p/CCC/"}]}
    if url.endswith("/insights"):
        mid = url.split("/")[-2]
        return 200, {"data": [{"name": "views", "values": [{"value": 1000 if mid == "M1" else 70}]},
                              {"name": "reach", "values": [{"value": 800}]},
                              {"name": "shares", "total_value": {"value": 3}},
                              {"name": "saved", "values": [{"value": 1}]}]}
    raise AssertionError(f"unexpected call {url}")


si._http_get = fake_get
sp._granted_permissions = lambda token: fake_get("https://graph.facebook.com/v27.0/me/permissions")[1] and \
    list(STATE["ig_perms"])
sp._save({"youtube": {"client_id": "id", "client_secret": "s", "refresh_token": "R", "access_token": "YTTOKEN",
                      "expires_at": 9e12, "channel_title": "mystrico"},
          "instagram": {"access_token": "IGTOKEN", "user_id": "IGU", "username": "ro_0ks9",
                        "host": "graph.facebook.com", "token_at": 9e12}})


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def by_id(rows):
    return {r["post_id"]: r for r in rows}


# --- Scopes missing: stats still show, extras say reconnect ---
d = si.get_insights()
yt, ig = d["youtube"], d["instagram"]
check(yt["state"] == "ok" and yt["totals"] == {"subscribers": 15, "views": 8615, "videos": 2}, "YouTube channel totals")
rows = by_id(yt["items"])
check(rows["VID111"]["views"] == 900 and rows["VID111"]["likes"] == 10 and rows["VID111"]["duration_sec"] == 28,
      "YouTube per-video views, likes and length")
check(rows["VID111"]["clip_id"] == "c1" and rows["VID111"]["hook"] == "Bro did NOT see that 😭",
      "YouTube video matched to our clip from the posted url")
check(rows["VID222"]["clip_id"] is None, "videos not posted by us have no clip")
check(yt["items"][0]["post_id"] == "VID222", "newest first")
check(yt["analytics"]["state"] == "reconnect", "no analytics scope -> reconnect for watch time")
check(not any("youtubeanalytics" in c for c in STATE["calls"]), "analytics is not called without its scope")
check(ig["state"] == "ok" and ig["totals"] == {"followers": 5, "posts": 3}, "Instagram followers and post count")
irows = by_id(ig["items"])
check(set(irows) == {"M1", "M2"}, "only Reels are listed")
check(irows["M1"]["clip_id"] == "c1" and irows["M2"]["clip_id"] == "c2", "Reels matched by post_id and by permalink")
check(irows["M1"]["likes"] == 4 and irows["M1"]["views"] is None, "likes show without the insights permission")
check(ig["analytics"]["state"] == "reconnect" and ig["analytics"]["permission"] == "instagram_manage_insights",
      "missing insights permission -> reconnect naming the permission")
check(not any(c.endswith("/insights") for c in STATE["calls"]), "insights are not called without the permission")
check("YTTOKEN" not in json.dumps(d) and "IGTOKEN" not in json.dumps(d),
      "no tokens in the answer")

# --- Cache ---
n = len(STATE["calls"])
check(si.get_insights()["cached"] and len(STATE["calls"]) == n, "second call within the cache time is cached")
check(si.get_insights(force=True)["cached"], "refresh right away is held back to protect the quota")
si._cache["all"] = (si._cache["all"][0] - si.MIN_REFRESH_SEC - 1, si._cache["all"][1])
check(not si.get_insights(force=True)["cached"], "refresh after the minimum gap fetches again")

# --- Scopes granted ---
STATE["yt_scope"] += f" {si.YT_ANALYTICS_SCOPE}"
STATE["ig_perms"].append("instagram_manage_insights")
si.clear_cache()
d = si.get_insights()
r = by_id(d["youtube"]["items"])["VID111"]
check(d["youtube"]["analytics"]["state"] == "ok" and r["watch_minutes"] == 300 and r["avg_view_sec"] == 20,
      "YouTube watch time and average view length")
m1 = by_id(d["instagram"]["items"])["M1"]
check(d["instagram"]["analytics"]["state"] == "ok" and m1["views"] == 1000 and m1["reach"] == 800
      and m1["shares"] == 3 and m1["saved"] == 1, "Instagram views, reach, shares, saves (values and total_value)")

# --- Analytics API turned off in Google Cloud ---
STATE["analytics"] = "disabled"
si.clear_cache()
a = si.get_insights()["youtube"]["analytics"]
check(a["state"] == "api_disabled" and "youtubeanalytics" in a["enable_url"], "disabled API -> link to turn it on")

# --- Upload-only sign-in and not connected ---
STATE["yt_scope"] = "https://www.googleapis.com/auth/youtube.upload"
si.clear_cache()
y = si.get_insights()["youtube"]
check(y["state"] == "reconnect" and y["items"] == [], "upload-only YouTube sign-in -> reconnect")
sp._save({})
si.clear_cache()
d = si.get_insights()
check(d["youtube"]["state"] == "not_connected" and d["instagram"]["state"] == "not_connected", "nothing connected")

# --- Two YouTube channels: added up, each kept on its own ---
STATE["yt_scope"] = f"{si.YT_READ_SCOPE} {si.YT_ANALYTICS_SCOPE}"
STATE["analytics"] = "ok"
sp._save({"version": 2, "youtube_client": {"client_id": "id", "client_secret": "s"}, "accounts": [
    {"id": "yt_legacy", "platform": "youtube", "name": "mystrico", "refresh_token": "R", "access_token": "A1",
     "expires_at": 9e12},
    {"id": "yt_2", "platform": "youtube", "name": "second", "refresh_token": "R2", "access_token": "A2",
     "expires_at": 9e12}]})
si.clear_cache()
y = si.get_insights()["youtube"]
check(len(y["accounts"]) == 2 and y["totals"]["subscribers"] == 30, "two channels: totals added up")
check({r["account_id"] for r in y["items"]} == {"yt_legacy", "yt_2"}, "each video row names its channel")
print("All insights tests passed")
