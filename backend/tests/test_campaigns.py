"""Campaigns: reading Content Rewards / Vyro pages, rules from text, saving, editing rules, and
applying a campaign to clips and to the post queue.

Runs against a temporary storage folder with fake pages; makes no network calls.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_campaigns.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="campaigns_"))
os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.clip_library as lib  # noqa: E402
import core.post_queue as pq  # noqa: E402
import pipeline.campaigns as cp  # noqa: E402
import pipeline.social_post as sp  # noqa: E402

CR_ID = "051002dd-5c46-43d0-a446-43f2957ba3a9"


def flight_page(payload: str) -> str:
    """A Next.js page whose flight data holds `payload` (split over two pushes, as real pages do)."""
    half = len(payload) // 2
    parts = [payload[:half], payload[half:]]
    return "<html><body>" + "".join(
        f'<script>self.__next_f.push([1,{json.dumps(p)}])</script>' for p in parts) + "</body></html>"


CR_CARD = {"availableBudgetRaw": 181.16, "brand": "Ruckus", "budgetSpentRaw": 818.84, "budgetTotalRaw": 1000,
           "category": "Gaming", "creatorCountRaw": 5745,
           "description": "Clip Dom's GTA 6 moments. Clips must be 15-60 seconds. Use #GTA6 and tag @ruckus. "
                          "No watermarks. Joining the RUCKUS Discord is required to get paid.",
           "id": CR_ID, "isVerified": False, "launchedAtMs": 1794946153000, "platforms": ["tiktok", "youtube"],
           "progressPercentage": 81.88, "requiresApplication": False, "title": "Dasgasd3m x RUCKUS | GTA 6",
           "maxPayoutCents": 15000, "ratePer1kLabel": "$$2", "type": "cpm"}
CR_PAGE = flight_page('5:["$","div",null,{"campaigns":[' + json.dumps(CR_CARD) + ',' + json.dumps(CR_CARD) + ']}]')
CR_DETAIL = flight_page('7:{"queries":[{"state":{"data":' + json.dumps({
    "id": CR_ID, "description": CR_CARD["description"], "payoutType": "cpm", "status": "active",
    "payouts": [{"platform": "youtube", "rateCents": 200, "minPayoutCents": 2000, "maxPayoutCents": 15000}],
    "referenceMaterials": []}) + '}}]}')
VYRO = {"id": "6b0b", "slug": "behemoth-3PW", "type": "clipping", "workspace": {"name": "Behemoth!"},
        "name": "Behemoth! Movie", "targeting": {"languages": ["en"], "platforms": ["tiktok", "instagram"]},
        "payoutModel": {"model": "CPM", "payRate": 2}, "budget": {"value": 11250, "spent": 527.57, "remaining": 10722.43},
        "requirements": {"text": {"hashtags": ["#Behemoth"], "ftcDisclosureHashtags": ["#paidpartner"]},
                         "subtitles": {"required": True}, "minViewsPerClip": 5000},
        "media": {"links": [{"url": "https://f.io/Bm3"}]}, "headlineRate": 2}
VY_PAGE = flight_page('42:["$","$L4b",null,' + json.dumps(
    {"initialPage": {"data": [VYRO], "meta": {"page": {"next": None}}}}) + ']')
OTHER_PAGE = ("<html><head><title>Big Creator clipping</title></head><body><p>Earn $3 per 1000 views.</p>"
              "<p>Post on YouTube Shorts and Instagram Reels.</p><p>Videos must be at least 20 seconds.</p>"
              "<script>var x = '#notatag'</script></body></html>")
CK = {"id": "cm_e9c5", "slug": "gta-6-launch-mizo-plays", "title": "GTA 6 Launch x Mizo Plays", "creator_name": "Mizo",
      "creator_url": "https://www.youtube.com/@MizoPlays", "tagline": "Clip GTA 6 launch streams.", "brief": "15 to 45 seconds.",
      "rules": ["Burned-in captions, readable on a phone", "No in-game radio or copyrighted music"],
      "platforms": ["youtube", "instagram", "x"], "required_tag": "@mizoplays", "category": "Gaming", "rate_per_1k": 30.0,
      "min_views": 1000, "max_per_clip": 2000.0, "budget": 110000.0, "remaining": 109940.0, "committed": 60.0,
      "used_pct": 0.1, "clippers": 1228, "state": "open", "premium": False, "cover": "/earn/cover/cm_e9c5.jpg",
      "starts_at": 1794942000.0, "ends_at": 1796149800.0}
CK_ENDED = {**CK, "id": "cm_old", "state": "ended"}
CK_FULL = {**CK, "streams": [{"name": "YT Stream 2", "url": "https://www.youtube.com/watch?v=LjN",
                              "moments": [{"t": 9630, "end": None, "label": "Nine1Nine"}, {"t": 9432, "end": 9500, "label": ""}]}]}
PAGES = {
    "https://clipkontrast.com/api/earn/public/overview": json.dumps({"overview": {}, "campaigns": [CK, CK_ENDED]}),
    "https://clipkontrast.com/api/earn/public/campaigns/cm_e9c5": json.dumps(CK_FULL),"https://contentrewards.com/discover": CR_PAGE, f"https://contentrewards.com/c/campaigns/{CR_ID}": CR_DETAIL,
         "https://vyro.com/campaigns": VY_PAGE, "https://example.com/campaign/1": OTHER_PAGE}
calls = []


def fake_get(url):
    calls.append(url)
    if url in PAGES:
        return 200, PAGES[url]
    return 403, "Forbidden"


cp._http_get_text = fake_get


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


# --- Browsing ---
b = cp.browse()
ids = [c["id"] for c in b["campaigns"]]
check(sorted(ids) == sorted([f"contentrewards:{CR_ID}", "vyro:6b0b", "clipkontrast:cm_e9c5"]),
      "one campaign per source, duplicates merged, ended ones left out")
cr = next(c for c in b["campaigns"] if c["source"] == "contentrewards")
check(cr["rate_per_1k"] == 2.0 and cr["budget_left"] == 181.16 and cr["max_payout"] == 150.0, "Content Rewards rate, budget, cap")
check(cr["rules"]["min_sec"] == 15 and cr["rules"]["max_sec"] == 60, "length rule read from the description")
check(cr["rules"]["hashtags"] == ["#GTA6"] and cr["rules"]["mentions"] == ["@ruckus"], "hashtag and @mention rules")
check(cr["rules"]["no_watermark"] and cr["rules"]["discord_required"], "no-watermark and Discord rules")
vy = next(c for c in b["campaigns"] if c["source"] == "vyro")
check(vy["rules"]["hashtags"] == ["#Behemoth"] and vy["rules"]["disclosure_tags"] == ["#paidpartner"]
      and vy["rules"]["subtitles_required"] and vy["rules"]["min_views"] == 5000, "Vyro structured requirements")
check(vy["rules"]["source_links"] == ["https://f.io/Bm3"], "Vyro source media link")
src = {s["id"]: s for s in b["sources"]}
ck = next(c for c in b["campaigns"] if c["source"] == "clipkontrast")
check(ck["currency"] == "INR" and ck["rate_per_1k"] == 30 and ck["budget_left"] == 109940
      and ck["url"] == "https://clipkontrast.com/earn#c=gta-6-launch-mizo-plays", "ClipKontrast rate in rupees, budget, link")
check(ck["rules"]["mentions"] == ["@mizoplays"] and ck["rules"]["subtitles_required"] and ck["rules"]["min_sec"] == 15
      and ck["rules"]["max_sec"] == 45 and ck["rules"]["min_views"] == 1000, "ClipKontrast rules: tag, captions, length")
ckd = cp.details("clipkontrast:cm_e9c5")
check([m["t"] for m in ckd["streams"][0]["moments"]] == [9432, 9630] and ckd["rules"]["source_links"] == [
    "https://www.youtube.com/watch?v=LjN"], "ClipKontrast streams and moments, in time order")
check(src["contentrewards"]["count"] == 1 and src["vyro"]["count"] == 1 and src["clipkontrast"]["count"] == 1
      and src["clipaffiliates"]["count"] is None and src["clippingnet"]["count"] is None,
      "source counts; link-only sites are not fetched")
n = len(calls)
check(cp.browse()["cached"] and len(calls) == n, "second browse is cached")

# --- Vyro paging: page 2 comes from the JSON list, and repeated campaigns are dropped ---
VY_API = "https://vyro.com/api/campaigns?sort=newest&page="
VYRO2 = {**VYRO, "id": "6b0c", "slug": "second"}
PAGES["https://vyro.com/campaigns"] = flight_page('42:["$","$L4b",null,' + json.dumps(
    {"initialPage": {"data": [VYRO], "meta": {"page": {"next": 2}}}}) + ']')
PAGES[VY_API + "2"] = json.dumps({"data": [VYRO, VYRO2], "meta": {"page": {"next": 3}}})
PAGES[VY_API + "3"] = json.dumps({"data": [VYRO, VYRO2], "meta": {"page": {"next": 4}}})
calls.clear()
check([c["id"] for c in cp._fetch_vyro()] == ["vyro:6b0b", "vyro:6b0c"], "Vyro pages joined, each campaign once")
check(calls[-1] == VY_API + "3", "paging stops when a page brings nothing new")
PAGES[VY_API + "2"] = "{broken"
check([c["id"] for c in cp._fetch_vyro()] == ["vyro:6b0b"], "a failed later page keeps the first one")
PAGES["https://vyro.com/campaigns"] = VY_PAGE

# --- Details, saving, editing rules ---
d = cp.details(f"contentrewards:{CR_ID}")
check(d["payouts"][0]["min_payout"] == 20.0 and d["rules"]["min_payout"] == 20.0, "campaign page adds payouts")
s = cp.save_campaign(f"contentrewards:{CR_ID}")
check(s["saved"] and len(cp.list_saved()) == 1, "campaign saved to My campaigns")
u = cp.update_campaign(s["id"], {"rules": {"max_sec": 45, "hashtags": "gta6 #dom", "no_watermark": None},
                                 "rules_text": "Always add captions."})
check(u["rules"]["max_sec"] == 45 and u["rules"]["hashtags"] == ["#gta6", "#dom"], "user edits win over read rules")
check("no_watermark" not in u["rules"], "a rule can be dropped")
check(u["rules"].get("subtitles_required") is True, "pasted rules text is read too")
check(cp.update_campaign(s["id"], {"reset_rules": True})["rules"]["max_sec"] == 60, "reset brings back the read rules")

# --- Any other site ---
o = cp.import_link("https://example.com/campaign/1", "Tag @bigcreator. Keep it under 50 seconds.")
check(o["source"] == "custom" and o["title"] == "Big Creator clipping" and o["rate_per_1k"] == 3.0, "link from another site")
check(o["rules"]["min_sec"] == 20 and o["rules"]["mentions"] == ["@bigcreator"], "rules from the page and the pasted text")
check(set(o["platforms"]) == {"youtube", "instagram"} and "#notatag" not in json.dumps(o["rules"]), "platforms; scripts ignored")
blocked = cp.import_link("https://www.clipaffiliates.com/c/xyz", "Must be 10-30 seconds.")
check(blocked["source"] == "clipaffiliates" and blocked["import_note"] and blocked["rules"]["max_sec"] == 30,
      "a site that refuses reading still works from the pasted rules")
cn = cp.import_link("https://clipping.net/campaigns/abc", "Clips 20-40 seconds, tag @brand.")
check(cn["source"] == "clippingnet" and cn["source_name"] == "Clipping.net" and cn["rules"]["max_sec"] == 40,
      "Clipping.net (bot check) campaign from the pasted rules")
cid = cp.import_link("https://clipkontrast.com/earn#c=gta-6-launch-mizo-plays")["id"]
check(cid == "clipkontrast:cm_e9c5", "a ClipKontrast link is matched to its listed campaign")
try:
    cp.import_link("", "")
    check(False, "empty import is refused")
except ValueError:
    check(True, "empty import is refused")

# --- Applying to a job ---
camp = cp.bind_job("job1", f"contentrewards:{CR_ID}")
check(camp is not None and cp.for_job("job1")["id"] == camp["id"], "job bound to the campaign")
lo, hi, note = cp.fit_length(camp["rules"], None, None, 90)
check((lo, hi) == (15, 60) and "15-60" in note, "a length outside the range is moved into it")
lo, hi, note = cp.fit_length(camp["rules"], 20, 40, 30)
check((lo, hi, note) == (20, 40, None), "a range already inside is kept")
lo, hi, _ = cp.fit_length(camp["rules"], 7, 30, 30)
check((lo, hi) == (15, 30), "a range partly outside is clamped")
meta = cp.stamp_clip("job1", {"id": "c1", "duration": 32.0, "hashtags": ["gaming"], "has_watermark": False})
check(meta["campaign"]["id"] == camp["id"] and meta["hashtags"][:2] == ["#GTA6", "#gaming"], "clip stamped, hashtags merged")
checks = {c["rule"]: c for c in meta["campaign"]["checks"]}
check(checks["Length 15-60 s"]["ok"] and checks["No watermark"]["ok"], "clip checklist")
check(cp.stamp_clip("other", {"id": "x"}) == {"id": "x"}, "clips of other jobs are untouched")

# --- Post queue: required tags, @mentions, only the campaign's platforms ---
mp4 = tmp / "clip.mp4"
mp4.write_bytes(b"\x00" * 100)
CLIPS = {"c1": {**meta, "title": "Bro", "post_title": "Bro got wasted", "file_path": str(mp4)}}
lib.find = lambda cid: CLIPS.get(cid)
sp._save({"version": 2, "youtube_client": {}, "accounts": [
    {"id": "yt1", "platform": "youtube", "name": "main", "refresh_token": "R"},
    {"id": "ig1", "platform": "instagram", "name": "ig", "access_token": "T", "user_id": "U"}]})
item = pq.enqueue("c1")
check(item["accounts"] == ["yt1"] and item["platforms"] == ["youtube"], "campaign pays on TikTok/YouTube -> YouTube only")
check(item["hashtags"][0] == "#GTA6" and "@ruckus" in item["caption"], "post text has the required tag and @mention")
check(item["campaign"]["id"] == camp["id"], "queue item names its campaign")

check(cp.remove_campaign(o["id"]) and not cp.get(o["id"]), "campaign removed from My campaigns")
print("All campaign tests passed")
