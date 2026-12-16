"""Post queue: enqueue, ordering, schedule slots and per-platform retry, with fake uploaders.

Runs against a temporary storage folder; never posts anything for real.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_post_queue.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="postq_"))
os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.clip_library as lib  # noqa: E402
import core.post_queue as pq  # noqa: E402
import pipeline.social_post as sp  # noqa: E402

mp4 = tmp / "clip.mp4"
mp4.write_bytes(b"\x00" * 1000)
CLIPS = {
    "c1": {"id": "c1", "title": "Clip one", "post_title": "Bro got wasted", "hashtags": ["gta6", "#gaming"],
           "hook_caption": "Bro did NOT see that 😭", "file_path": str(mp4)},
    "c2": {"id": "c2", "title": "Clip two", "file_path": str(mp4)},
}
lib.find = lambda cid: CLIPS.get(cid)

calls = []
ig_fail = {"on": True}


def fake_yt(path, title, desc, tags, privacy, account_id=None):
    calls.append(("youtube", title, privacy, account_id))
    return {"url": "https://youtube.com/shorts/x", "post_id": "x", "note": None}


def fake_ig(path, caption, account_id=None):
    calls.append(("instagram", caption, account_id))
    if ig_fail["on"]:
        raise sp.PostError("token expired")
    return {"url": "https://instagram.com/p/y", "post_id": "y", "note": None}


sp.post_youtube, sp.post_instagram = fake_yt, fake_ig
# An old one-account file: read as accounts "yt_legacy" and "ig_legacy".
sp._save({"youtube": {"client_id": "id", "client_secret": "s", "refresh_token": "R", "channel_title": "main"},
          "instagram": {"access_token": "T", "user_id": "U1", "username": "main_ig"}})


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


a = pq.enqueue("c1")
check(a["title"] == "Bro got wasted" and a["hashtags"] == ["#gta6", "#gaming"], "text comes from the clip sidecar")
check(a["platforms"] == ["youtube", "instagram"], "default platforms from the schedule")
again = pq.enqueue("c1", platforms=["youtube"])
check(again["id"] == a["id"] and len(pq.get_state()["items"]) == 1, "re-queueing a waiting clip updates it")
b = pq.enqueue("c2", platforms=["youtube", "instagram"])
pq.move_item(b["id"], -1)
check(pq.get_state()["items"][0]["clip_id"] == "c2", "move earlier reorders the waiting clips")

sch = pq.set_schedule({"times": ["9:5", "bad", "21:00", "21:00"], "youtube_privacy": "unlisted"})
check(sch["times"] == ["09:05", "21:00"], "schedule times are cleaned and sorted")

# Posting the next clip: c2 first; YouTube works, Instagram fails -> partial
res = asyncio.run(pq.post_now())
check(res["clip_id"] == "c2" and res["status"] == "partial", "one platform failing gives a partial post")
check(("youtube", "Clip two", "unlisted", "yt_legacy") in calls, "YouTube got the title, privacy and account")
check("instagram" in (res.get("error") or ""), "the error names the failed platform")
calls.clear()
ig_fail["on"] = False
res = asyncio.run(pq.post_now(res["id"]))
check(res["status"] == "posted" and [c[0] for c in calls] == ["instagram"], "retry posts only to the failed platform")

# Several accounts: a second YouTube channel; old results keyed "youtube" count for the legacy one.
yt2 = sp._upsert_account("youtube", {}, {"refresh_token": "R2", "name": "second", "channel_id": "UC2"})
ig2 = sp._upsert_account("instagram", {"user_id": "U2"}, {"access_token": "T2", "user_id": "U2", "name": "alt_ig"})
check(len(sp.accounts_status()["youtube"]["accounts"]) == 2, "two YouTube channels connected")
check(sp._upsert_account("instagram", {"user_id": "U2"}, {"access_token": "T3"}) == ig2,
      "connecting the same Instagram account again updates it")
c = pq.enqueue("c1")
check(set(c["accounts"]) == {"yt_legacy", yt2, "ig_legacy", ig2}, "default: every connected account")
calls.clear()
res = asyncio.run(pq.post_now(c["id"]))
check(res["status"] == "posted" and sorted(x[-1] for x in calls) == sorted(["yt_legacy", yt2, "ig_legacy", ig2]),
      "one post per account")
d = pq.enqueue("c2", accounts=[yt2])
check(d["accounts"] == [yt2] and d["platforms"] == ["youtube"], "a clip can go to one chosen channel")
pq.set_schedule({"accounts": [ig2]})
e = pq.enqueue("c1")
check(e["accounts"] == [ig2], "the schedule's chosen accounts are the default")
pq.set_schedule({"accounts": None})
sp.remove_account(yt2)
calls.clear()
res = asyncio.run(pq.post_now(d["id"]))
check(res["status"] == "failed" or [x[-1] for x in calls] == ["yt_legacy"], "removed account is not posted to")
legacy = {"id": "old", "clip_id": "c1", "status": "partial", "platforms": ["youtube", "instagram"],
          "results": {"youtube": {"status": "posted"}}}
data = pq._load(); data["items"].append(legacy); pq._save(data)
calls.clear()
res = asyncio.run(pq.post_now("old"))
check([x[0] for x in calls].count("youtube") == 0, "old result keyed 'youtube' still counts as posted")

# Time slots
now = datetime.now()
slot = (now - timedelta(minutes=2)).strftime("%H:%M")
pq.set_schedule({"times": [slot], "enabled": True})
key = pq._due_slot()
check(key is not None, "a slot that started 2 min ago is due")
data = pq._load(); data["last_slot"] = key; pq._save(data)
check(pq._due_slot() is None, "a used slot is not taken twice")
pq.set_schedule({"times": [(now - timedelta(minutes=pq.SLOT_GRACE_MIN + 5)).strftime("%H:%M")]})
check(pq._due_slot() is None or now.hour == 0, "a slot older than the grace time is skipped")
pq.set_schedule({"enabled": False})
check(pq.get_state()["next_slot"] is None, "no next slot when the schedule is off")

check(pq.remove_item(a["id"]), "a waiting clip can be removed")
print("All post queue tests passed")
