"""Post queue: enqueue, ordering, schedule slots, draft-first IG guardrails and per-platform retry, with fake uploaders.

Runs against a temporary storage folder; never posts anything for real.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_post_queue.py
"""
import asyncio
import atexit
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="postq_"))
atexit.register(lambda: shutil.rmtree(tmp, ignore_errors=True))
os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
os.environ["SAMPLES_DIR"] = str(tmp / "samples")
os.environ["RULES_MD_PATH"] = str(tmp / "RULES.md")
os.environ["AUTOSHORTS_DOTENV_PATH"] = str(tmp / ".env")
for _k in ("IG_ACCESS_TOKEN", "IG_USER_ID", "META_APP_SECRET", "GEMINI_API_KEY", "IG_DRAFT_MODE_DEFAULT"):
    os.environ.pop(_k, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.clip_library as lib  # noqa: E402
import core.post_queue as pq  # noqa: E402
import pipeline.reels_publisher as rp  # noqa: E402
import pipeline.social_post as sp  # noqa: E402

mp4 = tmp / "clip.mp4"
mp4.write_bytes(b"\x00" * 1000)
CLIPS = {
    "c1": {"id": "c1", "title": "Clip one", "post_title": "Bro got wasted", "hashtags": ["gta6", "#gaming"],
           "hook_caption": "Bro did NOT see that 😭", "file_path": str(mp4)},
    "c2": {"id": "c2", "title": "Clip two", "file_path": str(mp4)},
    "c_draft_test": {"id": "c_draft_test", "title": "Draft test clip", "post_title": "Draft guardrail test",
                     "transcript": "Testing draft first workflow", "file_path": str(mp4)},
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
sp.get_content_publishing_limit = lambda account_id=None: {"quota_usage": 0, "quota_total": 50, "quota_remaining": 50}
# An old one-account file: read as accounts "yt_legacy" and "ig_legacy".
sp._save({"youtube": {"client_id": "id", "client_secret": "s", "refresh_token": "R", "channel_title": "main"},
          "instagram": {"access_token": "T", "user_id": "U1", "username": "main_ig"}})


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


# --- 1. Default draft_mode=True guardrails ---
check(pq.is_draft_mode_enabled(), "draft_mode is enabled by default")
ig_fail["on"] = False
calls.clear()
draft_item = pq.enqueue("c_draft_test", platforms=["instagram"])
check(draft_item["status"] == "draft", "a new post starts as a draft by default")
check(asyncio.run(pq.post_now(draft_item["id"])) is None and not calls, "post_now ignores an unapproved draft")
# Even an item that reached the waiting line without approval (older data) is not posted
pq._set_item(draft_item["id"], status="queued")
draft_res = asyncio.run(pq.post_now(draft_item["id"]))
check(len(calls) == 0, "default draft_mode=True blocks post_instagram without approved draft")
check(draft_res["status"] == "draft", "IG-only post under draft_mode=True becomes draft")
ig_res_entry = draft_res["results"].get("ig_legacy") or {}
check(ig_res_entry.get("status") == "draft" and bool(ig_res_entry.get("draft_id")),
      "draft_id created and recorded on IG account result")
draft_rec = rp.get_draft(ig_res_entry["draft_id"])
check(draft_rec is not None and draft_rec["status"] == "draft", "draft persisted in reels_publish.db")

# Approving draft allows posting when approved_draft_id is supplied
approved = rp.approve_and_publish_draft(draft_rec["id"], publish_now=False)
check(approved["status"] == "approved", "draft approved without immediate publish")
calls.clear()
approved_q = pq.enqueue("c_draft_test", platforms=["instagram"], approved_draft_id=approved["id"])
approved_res = asyncio.run(pq.post_now(approved_q["id"]))
check([c[0] for c in calls] == ["instagram"] and approved_res["status"] == "posted",
      "valid approved_draft_id allows post_instagram")

check(calls[0][1] == approved["approved_caption"], "the queue posts exactly the caption that was approved")
check(rp.get_draft(approved["id"])["status"] == "published", "a queued post marks its Reel draft as published")
check(rp.list_publish_logs()[0]["draft_id"] == approved["id"], "a queued post is written to the publish log")

# The 2-a-day cap also holds for queued posts
over = rp.approve_and_publish_draft(rp.create_draft(clip_id="c2")["id"], publish_now=False)
over_q = pq.enqueue("c2", platforms=["instagram"], approved_draft_id=over["id"])
cap_before = rp.get_ig_daily_cap
rp.get_ig_daily_cap = lambda: 1
calls.clear()
over_res = asyncio.run(pq.post_now(over_q["id"]))
rp.get_ig_daily_cap = cap_before
check(not calls and over_res["status"] == "failed" and "cap reached" in (over_res["error"] or ""),
      "queued posts stop at the daily cap")
pq.remove_item(over_q["id"])

# Scheduling a clip's Reel draft leaves its waiting YouTube post alone
yt_wait = pq.enqueue("c2", platforms=["youtube"])
ig_wait = pq.enqueue("c2", platforms=["instagram"], approved_draft_id=over["id"])
check(yt_wait["id"] != ig_wait["id"] and ig_wait["status"] == "queued", "Reel and YouTube posts of one clip are separate")
check(next(i for i in pq.get_state()["items"] if i["id"] == yt_wait["id"])["status"] == "draft",
      "the YouTube post still waits for its own approval")
pq.remove_item(yt_wait["id"]); pq.remove_item(ig_wait["id"])

# Rejected draft cannot be approved/published
rej_draft = rp.create_draft(clip_id="c_draft_test")
rp.reject_draft(rej_draft["id"])
rej_blocked = False
try:
    rp.approve_and_publish_draft(rej_draft["id"], publish_now=True)
except sp.PostError:
    rej_blocked = True
check(rej_blocked, "approve_and_publish_draft rejects status=='rejected' with PostError")

# enqueue(..., draft=True) is never picked up by post_now()
explicit_draft = pq.enqueue("c1", platforms=["youtube"], draft=True)
check(explicit_draft["status"] == "draft", "enqueue(draft=True) stores status='draft'")
check(asyncio.run(pq.post_now(explicit_draft["id"])) is None, "post_now ignores status='draft' items")
pq.remove_item(explicit_draft["id"])

# YT + IG under draft_mode=True: nothing is posted anywhere without approval
calls.clear()
mixed_q = pq.enqueue("c1", platforms=["youtube", "instagram"])
pq._set_item(mixed_q["id"], status="queued")
mixed_res = asyncio.run(pq.post_now(mixed_q["id"]))
check(not calls and mixed_res["status"] == "draft"
      and {r["status"] for r in mixed_res["results"].values()} == {"draft"},
      "YT+IG under draft_mode=True posts nothing without approval")
blocked = False
try:
    pq.approve_item(mixed_q["id"])
except ValueError:
    blocked = True
check(blocked, "an Instagram post cannot skip its Reel draft")
pq.remove_item(mixed_q["id"])

# YouTube: draft -> approve -> posts; queueing the clip again needs a new approval
yt_q = pq.enqueue("c1", platforms=["youtube"])
check(yt_q["status"] == "draft", "a YouTube post starts as a draft")
check(pq.approve_item(yt_q["id"])["status"] == "queued", "approving moves it to the waiting line")
yt_again = pq.enqueue("c1", platforms=["youtube"])
check(yt_again["id"] == yt_q["id"] and yt_again["status"] == "draft", "a changed post needs a new approval")
pq.approve_item(yt_q["id"])
calls.clear()
yt_res = asyncio.run(pq.post_now(yt_q["id"]))
check([c[0] for c in calls] == ["youtube"] and yt_res["status"] == "posted", "an approved YouTube post goes out")
check(pq.approve_item(yt_q["id"]) is None, "a posted clip cannot be approved again")

# --- 2. Explicit draft_mode=False multi-account queue & retry suite ---
pq._save({"items": [], "schedule": pq.get_state()["schedule"]})
ig_fail["on"] = True
pq.set_schedule({"draft_mode": False})
check(not pq.is_draft_mode_enabled(), "set_schedule({'draft_mode': False}) disables draft mode")
calls.clear()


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
