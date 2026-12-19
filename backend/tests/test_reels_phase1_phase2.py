"""Phase 1 & Phase 2 tests: .env token lifecycle, IG Reels watch-time insights, SQLite/CSV,
10-reel 48h+ RULES.md gate, draft-first 3-option approval flow, and 2 posts/day cap.

Runs against a temporary folder with mocked HTTP; makes no real network calls.
Run: .\\backend\\venv\\Scripts\\python.exe backend\\tests\\test_reels_phase1_phase2.py
"""
import csv
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="reels_p12_"))
dotenv_file = tmp / ".env"
dotenv_file.write_text(
    "IG_GRAPH_VERSION=v28.0\n"
    "IG_GRAPH_HOST=graph.instagram.com\n"
    "IG_USER_ID=999001\n"
    "IG_ACCESS_TOKEN=SECRET_TOKEN_SHOULD_NEVER_LEAK_12345\n"
    f"IG_TOKEN_ISSUED_AT={(datetime.now(timezone.utc) - timedelta(days=50)).isoformat(timespec='seconds')}\n"
    "IG_DAILY_POST_CAP=2\n",
    encoding="utf-8",
)

os.environ["BACKEND_BASE_DIR"] = str(tmp / "backend")
os.environ["CLIPS_DIR"] = str(tmp / "Clips")
os.environ["RULES_MD_PATH"] = str(tmp / "RULES.md")
os.environ["AUTOSHORTS_DOTENV_PATH"] = str(dotenv_file)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.config as cfg  # noqa: E402
cfg.load_dotenv(dotenv_file, override=True)

import core.clip_library as lib  # noqa: E402
import pipeline.reels_analytics as ra  # noqa: E402
import pipeline.reels_publisher as rp  # noqa: E402
import pipeline.social_insights as si  # noqa: E402
import pipeline.social_post as sp  # noqa: E402


class FakeResponse:
    def __init__(self, status_code: int, payload: dict, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or json.dumps(payload)

    def json(self):
        return self._payload


class TestReelsPhase1And2(unittest.TestCase):
    def test_01_env_config_token_health_refresh_and_redaction(self):
        self.assertEqual(sp._graph_version(), "v28.0")
        st = sp.accounts_status()
        ig = st["instagram"]
        self.assertTrue(ig["connected"])
        self.assertEqual(ig["graph_version"], "v28.0")
        self.assertNotIn("SECRET_TOKEN_SHOULD_NEVER_LEAK_12345", json.dumps(st))

        th = ig["token_health"]
        self.assertEqual(th["source"], "env")
        self.assertGreaterEqual(th["age_days"], 49.0)
        self.assertLessEqual(th["expires_in_days"], 11.0)
        self.assertFalse(th["expired"])
        self.assertIsNotNone(th["warning"])

        # Secret redaction check
        scrubbed = cfg.redact_secrets(
            "Failed GET https://graph.instagram.com/v28.0/me?access_token=SECRET_TOKEN_SHOULD_NEVER_LEAK_12345"
        )
        self.assertNotIn("SECRET_TOKEN_SHOULD_NEVER_LEAK_12345", scrubbed)
        self.assertIn("[REDACTED]", scrubbed)

        # Manual refresh updates .env and resets age near 0
        orig_get = sp.httpx.get
        try:
            sp.httpx.get = lambda url, params=None, timeout=20: FakeResponse(
                200, {"access_token": "REFRESHED_SECRET_TOKEN_67890"}
            )
            new_health = sp.refresh_instagram_token("ig_env")
        finally:
            sp.httpx.get = orig_get
        self.assertLess(new_health["age_days"], 1.0)
        self.assertIsNone(new_health["warning"])
        self.assertIn("REFRESHED_SECRET_TOKEN_67890", dotenv_file.read_text(encoding="utf-8"))
        self.assertNotIn("REFRESHED_SECRET_TOKEN_67890", json.dumps(new_health))

    def test_02_phase1_analytics_watch_time_csv_sqlite_and_rules_gate(self):
        now = datetime.now(timezone.utc)
        # Seed hand-written RULES.md that must NEVER be overwritten
        rules_path = Path(os.environ["RULES_MD_PATH"])
        hand_written = "# My Custom Rules\n\n- Always cut dead air before the punchline.\n- Keep facecam centered.\n"
        rules_path.write_text(hand_written, encoding="utf-8")

        # 9 reels >= 48h old + 2 reels < 48h old -> should NOT unlock learned rules yet!
        media_items = []
        for idx in range(11):
            age_h = 72 if idx < 9 else 12
            ts = (now - timedelta(hours=age_h)).replace(hour=19 if idx < 5 else 11, minute=0, second=0)
            caption = (
                f"Bro what just happened?! 👀\n#gta6 #gaming #reels" if idx < 5
                else f"Clip {idx} #clip #v1 #v2 #v3 #v4 #v5 #v6"
            )
            media_items.append({
                "id": f"REEL_{idx}",
                "media_product_type": "REELS",
                "permalink": f"https://www.instagram.com/reel/C{idx}/",
                "caption": caption,
                "like_count": 50 - idx * 3,
                "comments_count": 10 if idx < 5 else 1,
                "timestamp": ts.isoformat(timespec="seconds"),
            })

        def fake_get(url, params=None, headers=None):
            if url.endswith("/999001"):
                return 200, {"username": "creator_acct", "followers_count": 1200, "media_count": 20}
            if url.endswith("/999001/media"):
                return 200, {"data": media_items}
            if url.endswith("/insights"):
                mid = url.split("/")[-2]
                idx = int(mid.split("_")[1])
                views = 5000 - idx * 400
                return 200, {"data": [
                    {"name": "views", "values": [{"value": views}]},
                    {"name": "reach", "values": [{"value": int(views * 0.8)}]},
                    {"name": "shares", "total_value": {"value": 30 - idx * 2}},
                    {"name": "saved", "values": [{"value": 45 - idx * 3}]},
                    {"name": "ig_reels_avg_watch_time", "values": [{"value": 14500 if idx < 5 else 4200}]},
                    {"name": "ig_reels_video_view_total_time", "values": [{"value": views * 12000}]},
                ]}
            raise AssertionError(f"Unexpected GET {url}")

        orig_http_get = si._http_get
        orig_find = lib.find
        try:
            si._http_get = fake_get
            lib.find = lambda cid: None
            si.clear_cache()
            res = ra.sync_and_analyze(force_refresh=True)
        finally:
            si._http_get = orig_http_get
            lib.find = orig_find

        self.assertEqual(res["synced_count"], 11)
        self.assertFalse(res["report"]["rule_gate"]["unlocked"])
        self.assertEqual(res["report"]["rule_gate"]["eligible_count"], 9)
        self.assertEqual(res["report"]["rule_gate"]["min_eligible_reels"], 10)

        # Verify SQLite & CSV created with watch time converted ms -> sec
        self.assertTrue(ra._db_path().exists())
        self.assertTrue(ra._csv_path().exists())
        with ra._csv_path().open("r", encoding="utf-8") as f:
            csv_rows = list(csv.DictReader(f))
        self.assertEqual(len(csv_rows), 11)
        r0 = next(r for r in csv_rows if r["post_id"] == "REEL_0")
        self.assertEqual(float(r0["avg_watch_sec"]), 14.5)

        # Hand-written RULES.md preserved, Suggested section shows pending threshold
        rules_text = rules_path.read_text(encoding="utf-8")
        self.assertIn("- Always cut dead air before the punchline.", rules_text)
        self.assertIn("## Suggested (needs approval)", rules_text)
        self.assertIn("9/10", rules_text)
        self.assertNotIn("Prioritize `", rules_text)

        # Now make 10th reel >= 48h old and re-sync -> should unlock learned rules in Suggested section only!
        media_items[9]["timestamp"] = (now - timedelta(hours=72)).replace(hour=19, minute=0, second=0).isoformat(timespec="seconds")
        try:
            si._http_get = fake_get
            lib.find = lambda cid: None
            si.clear_cache()
            res2 = ra.sync_and_analyze(force_refresh=True)
        finally:
            si._http_get = orig_http_get
            lib.find = orig_find

        self.assertTrue(res2["report"]["rule_gate"]["unlocked"])
        self.assertEqual(res2["report"]["rule_gate"]["eligible_count"], 10)
        rules_text2 = rules_path.read_text(encoding="utf-8")
        self.assertTrue(rules_text2.startswith(hand_written))
        self.assertIn("## Suggested (needs approval)", rules_text2)
        self.assertIn("**Hook type**", rules_text2)
        # Approved rules loader must exclude Suggested block
        approved_only = ra.load_approved_rules(rules_path)
        self.assertIn("Always cut dead air before the punchline.", approved_only)
        self.assertNotIn("Suggested (needs approval)", approved_only)

    def test_03_phase2_draft_approval_and_daily_cap(self):
        clip_mp4 = tmp / "Clips" / "demo_reel.mp4"
        clip_mp4.parent.mkdir(parents=True, exist_ok=True)
        clip_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512)

        orig_find = lib.find
        lib.find = lambda cid: {
            "id": cid,
            "title": "Insane clutch in Vice City",
            "hook_caption": "Bro survived on 1 HP 😭",
            "transcript": "No way I just survived that chase in Vice City!",
            "duration": 18.4,
            "file_path": str(clip_mp4),
        }
        try:
            draft = rp.create_draft(clip_id="c_demo")
        finally:
            lib.find = orig_find

        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["reel_path"], str(clip_mp4))
        self.assertEqual(len(draft["options"]), 3)
        self.assertTrue(bool(draft["suggested_hhmm"]))
        self.assertTrue(bool(draft["suggested_time"]))

        # Mock official IG Graph API publish flow + content_publishing_limit
        posted_calls = []

        class FakeClient:
            def __init__(self, *a, **kw):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def post(self, url, **kw):
                posted_calls.append(url)
                if url.endswith("/media"):
                    self.assert_media_reels = kw.get("data", {}).get("media_type")
                    return FakeResponse(200, {"id": "CONT_1", "uri": "https://rupload.facebook.com/ig-api-upload/v28.0/CONT_1"})
                if "rupload.facebook.com" in url:
                    return FakeResponse(200, {"success": True})
                if url.endswith("/media_publish"):
                    return FakeResponse(200, {"id": "MEDIA_1"})
                raise AssertionError(f"Unexpected POST {url}")
            def get(self, url, **kw):
                if "CONT_1" in url:
                    return FakeResponse(200, {"status_code": "FINISHED"})
                if "MEDIA_1" in url:
                    return FakeResponse(200, {"permalink": "https://www.instagram.com/reel/PUBLISHED1/"})
                raise AssertionError(f"Unexpected GET {url}")

        orig_client = sp.httpx.Client
        orig_get = sp.httpx.get
        try:
            sp.httpx.Client = FakeClient
            sp.httpx.get = lambda url, params=None, timeout=20: FakeResponse(
                200, {"data": [{"quota_usage": 0, "config": {"quota_total": 25, "quota_duration": 86400}}]}
            )
            published1 = rp.approve_and_publish_draft(draft["id"], option_index=1, publish_now=True)
            self.assertEqual(published1["status"], "published")
            self.assertEqual(published1["post_id"], "MEDIA_1")
            self.assertEqual(published1["publish_status"], "FINISHED")
            self.assertEqual(published1["permalink"], "https://www.instagram.com/reel/PUBLISHED1/")

            # Second post today succeeds
            draft2 = rp.create_draft(reel_path=str(clip_mp4))
            published2 = rp.approve_and_publish_draft(draft2["id"], option_index=0, publish_now=True)
            self.assertEqual(published2["status"], "published")

            # Third post today MUST be blocked by the 2/day cap!
            draft3 = rp.create_draft(reel_path=str(clip_mp4))
            with self.assertRaises(sp.PostError) as ctx:
                rp.approve_and_publish_draft(draft3["id"], option_index=0, publish_now=True)
            self.assertIn("2/2", str(ctx.exception))
        finally:
            sp.httpx.Client = orig_client
            sp.httpx.get = orig_get

        logs = rp.list_publish_logs()
        self.assertEqual(len(logs), 3)
        self.assertEqual(logs[0]["result_status"], "rate_limited")
        self.assertTrue(rp._log_csv_path().exists())


if __name__ == "__main__":
    unittest.main()
