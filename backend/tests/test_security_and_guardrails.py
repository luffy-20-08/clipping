"""Offline & mocked security, official-API, draft-first, and route-preservation tests for R1 & R4:
- Secret leak scan across git-tracked files, API responses, and Python log output
- Draft-first publish enforcement across config, post_queue, /api/post-queue, /api/library/{id}/edit, and reels_publisher
- Official Graph API host allowlist (graph.instagram.com / graph.facebook.com / rupload.facebook.com) & zero scraping
- Existing & new backend route registration & basic response verification

Run: .\\backend\\venv\\Scripts\\python.exe -m unittest backend.tests.test_security_and_guardrails -v
"""
from __future__ import annotations

import ast
import asyncio
import atexit
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TMP_ROOT = Path(tempfile.mkdtemp(prefix="sec_guard_test_"))
atexit.register(lambda: shutil.rmtree(TMP_ROOT, ignore_errors=True))

# Build fake secrets dynamically so this test file itself never embeds literal secret patterns
FAKE_IGAA = "IGAA" + "FakeSecretTokenValue1234567890"
FAKE_EAA = "EAA" + "FakeGraphTokenValue1234567890"
FAKE_AIZA = "AIza" + "FakeGeminiKeyValue123456789012345"
FAKE_SK = "sk-" + "FakeOpenAIKeyValue1234567890"
FAKE_GSK = "gsk_" + "FakeGroqKeyValue1234567890"
FAKE_YA29 = "ya29." + "FakeGoogleOAuthAccessToken12345"
FAKE_GOCSPX = "GOCSPX-" + "FakeGoogleClientSecret12345"
FAKE_META_SECRET = "meta_app_secret_" + "xyz987654321"

DOTENV_PATH = TMP_ROOT / ".env"
DOTENV_PATH.write_text(
    "IG_GRAPH_VERSION=v27.0\n"
    "IG_GRAPH_HOST=graph.instagram.com\n"
    "IG_USER_ID=555666777\n"
    f"IG_ACCESS_TOKEN={FAKE_IGAA}\n"
    f"META_APP_SECRET={FAKE_META_SECRET}\n"
    f"GEMINI_API_KEY={FAKE_AIZA}\n"
    f"OPENAI_API_KEY={FAKE_SK}\n"
    f"GROQ_API_KEY={FAKE_GSK}\n"
    "IG_DRAFT_MODE_DEFAULT=1\n",
    encoding="utf-8",
)

os.environ["BACKEND_BASE_DIR"] = str(TMP_ROOT / "backend")
os.environ["CLIPS_DIR"] = str(TMP_ROOT / "Clips")
os.environ["SAMPLES_DIR"] = str(TMP_ROOT / "samples")
os.environ["RULES_MD_PATH"] = str(TMP_ROOT / "RULES.md")
os.environ["AUTOSHORTS_DOTENV_PATH"] = str(DOTENV_PATH)

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import core.config as cfg  # noqa: E402
cfg.load_dotenv(DOTENV_PATH, override=True)

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import api.routes as api_routes  # noqa: E402
import main as app_main  # noqa: E402
import core.clip_library as clip_lib  # noqa: E402
import core.post_queue as pq  # noqa: E402
import pipeline.reels_analytics as ra  # noqa: E402
import pipeline.reels_content_analyzer as rca  # noqa: E402
import pipeline.reels_publisher as rp  # noqa: E402
import pipeline.social_insights as si  # noqa: E402
import pipeline.social_post as sp  # noqa: E402


SECRET_PATTERNS = [
    re.compile(r"\bIGAA[A-Za-z0-9._-]{12,}"),
    re.compile(r"\bEAA[A-Za-z0-9._-]{12,}"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9\-_]{16,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{16,}"),
    re.compile(r"\bya29\.[A-Za-z0-9._-]{12,}"),
    re.compile(r"\bGOCSPX-[A-Za-z0-9._-]{12,}"),
]

BASELINE_COMMIT = "4a04d43"

FORBIDDEN_SCRAPING_LIBS = {
    "selenium",
    "instagrapi",
    "playwright",
    "puppeteer",
    "pyppeteer",
    "mechanize",
    "undetected_chromedriver",
    "instagram_private_api",
    "instaloader",
}


class FakeHttpResponse:
    def __init__(self, status_code: int, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload


class TestSecurityAndGuardrails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app_main.app)

    def setUp(self):
        for path in (ra._db_path(), ra._csv_path(), rp._db_path(), rp._log_csv_path(), pq.QUEUE_FILE, sp.ACCOUNTS_FILE):
            path.unlink(missing_ok=True)
        for d in (cfg.CLIPS_DIR, cfg.SAMPLES_DIR, cfg.STORAGE_DIR / "edit_sources", cfg.OUTPUT_DIR):
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
        cfg.ensure_samples_dirs()
        os.environ["IG_DRAFT_MODE_DEFAULT"] = "1"
        os.environ["IG_GRAPH_HOST"] = "graph.instagram.com"
        pq._save({"items": [], "schedule": dict(pq.DEFAULT_SCHEDULE)})

    def _assert_no_secrets(self, text: str, context: str) -> None:
        for pat in SECRET_PATTERNS:
            m = pat.search(text)
            self.assertIsNone(m, f"Secret pattern {pat.pattern} leaked in {context}: {m.group(0) if m else ''}")
        for secret in (FAKE_IGAA, FAKE_EAA, FAKE_AIZA, FAKE_SK, FAKE_GSK, FAKE_YA29, FAKE_GOCSPX, FAKE_META_SECRET):
            self.assertNotIn(secret, text, f"Env secret leaked in {context}")

    def test_01_git_tracked_files_have_zero_committed_secrets(self):
        res = subprocess.run(
            ["git", "ls-files"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        tracked = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        self.assertGreater(len(tracked), 10)
        for rel in tracked:
            if rel.startswith(".env") and rel != ".env.example":
                self.fail(f"Real .env file should never be tracked in git: {rel}")
            fpath = REPO_ROOT / rel
            if not fpath.is_file():
                continue
            raw = fpath.read_bytes()
            if b"\x00" in raw[:4096]:
                continue
            text = raw.decode("utf-8", errors="ignore")
            for pat in SECRET_PATTERNS:
                m = pat.search(text)
                self.assertIsNone(m, f"Committed token pattern found in git-tracked file {rel}: {m.group(0) if m else ''}")

    def test_02_api_responses_and_error_logs_never_leak_secrets(self):
        clip_mp4 = TMP_ROOT / "clip_sec.mp4"
        clip_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512)
        sp._save({
            "version": 2,
            "youtube_client": {"client_id": "cid", "client_secret": FAKE_GOCSPX},
            "accounts": [
                {"id": "yt_1", "platform": "youtube", "name": "YT Main", "refresh_token": "rt_1", "access_token": FAKE_YA29},
                {"id": "ig_1", "platform": "instagram", "name": "IG Main", "user_id": "555666777", "access_token": FAKE_EAA, "host": "graph.facebook.com"},
            ],
        })
        with (
            patch.object(clip_lib, "find", return_value={"id": "c_sec", "title": "Secret Test", "file_path": str(clip_mp4)}),
            patch("pipeline.reels_agent._resolve_provider", return_value=("offline", "")),
        ):
            rp.create_draft(clip_id="c_sec")

        with patch("httpx.get", return_value=FakeHttpResponse(500, {"error": {"message": f"bad token {FAKE_IGAA}"}}, text=f"access_token={FAKE_IGAA}")):
            for endpoint in ("/api/social/accounts", "/api/reels/analysis", "/api/reels/training-readiness", "/api/reels/drafts"):
                resp = self.client.get(endpoint)
                self.assertEqual(resp.status_code, 200)
                self._assert_no_secrets(resp.text, f"GET {endpoint}")

            err_resp = self.client.post("/api/social/instagram/refresh", json={})
            self.assertEqual(err_resp.status_code, 400)
            self._assert_no_secrets(err_resp.text, "POST /api/social/instagram/refresh error")

        # Capture Python logs through SecretRedactingFilter
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        handler.addFilter(app_main.SecretRedactingFilter())
        test_logger = logging.getLogger("autoshorts.test_redact")
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)
        try:
            test_logger.info(
                "GET https://graph.instagram.com/v27.0/me?access_token=%s&key=%s&client_secret=%s",
                FAKE_IGAA,
                FAKE_AIZA,
                FAKE_META_SECRET,
            )
            test_logger.warning(
                "Headers Authorization: Bearer %s | OAuth %s | keys %s %s %s %s %s",
                FAKE_YA29,
                FAKE_EAA,
                FAKE_SK,
                FAKE_GSK,
                FAKE_GOCSPX,
                FAKE_IGAA,
                FAKE_AIZA,
            )
        finally:
            test_logger.removeHandler(handler)

        log_output = buf.getvalue()
        self._assert_no_secrets(log_output, "Python log output")
        self.assertIn("[REDACTED]", log_output)

    def test_03_draft_first_publish_enforcement_across_all_paths(self):
        # 1. Defaults
        self.assertTrue(cfg.get_ig_draft_mode_default())
        self.assertTrue(pq.DEFAULT_SCHEDULE["draft_mode"])
        self.assertTrue(pq.is_draft_mode_enabled())

        clip_mp4 = TMP_ROOT / "clip_draft.mp4"
        clip_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512)
        src_mp4 = TMP_ROOT / "src_draft.mp4"
        src_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 512)

        sp._save({
            "youtube": {"client_id": "id", "client_secret": "s", "refresh_token": "R", "channel_title": "yt_main"},
            "instagram": {"access_token": FAKE_IGAA, "user_id": "555666777", "username": "ig_main", "host": "graph.instagram.com"},
        })

        fake_meta = {"id": "c_draft", "title": "Draft Clip", "file_path": str(clip_mp4), "duration": 10.0}
        fake_edit = {"source": str(src_mp4), "pad_before": 0.0, "clip_dur": 10.0, "source_dur": 10.0, "words": [], "settings": {}}

        ig_calls = []

        def forbid_ig(*a, **kw):
            ig_calls.append((a, kw))
            raise AssertionError("post_instagram MUST NOT be called without an approved draft in draft_mode!")

        with (
            patch.object(clip_lib, "find", return_value=fake_meta),
            patch.object(sp, "post_instagram", side_effect=forbid_ig),
            patch.object(sp, "post_youtube", return_value={"url": "https://youtube.com/shorts/yt1", "post_id": "yt1", "note": None}),
            patch("pipeline.reels_agent._resolve_provider", return_value=("offline", "")),
        ):
            # 2. POST /api/post-queue creates an IG draft instead of auto-posting
            r_add = self.client.post("/api/post-queue", json={"clip_id": "c_draft", "platforms": ["instagram"]})
            self.assertEqual(r_add.status_code, 200)
            body_add = r_add.json()
            self.assertTrue(body_add["draft_mode"])
            self.assertEqual(body_add["draft"]["status"], "draft")
            self.assertIsNone(body_add["queue_item"])

            # 3. POST /api/post-queue/{id}/post-now rejects unapproved IG queue items with HTTP 409
            q_unapproved = pq.enqueue("c_draft", platforms=["instagram"])
            r_now = self.client.post(f"/api/post-queue/{q_unapproved['id']}/post-now")
            self.assertEqual(r_now.status_code, 409)

            q_explicit_draft = pq.enqueue("c_draft", platforms=["instagram"], draft=True)
            r_now_draft = self.client.post(f"/api/post-queue/{q_explicit_draft['id']}/post-now")
            self.assertEqual(r_now_draft.status_code, 409)

            # 4. _post_item_sync() never calls post_instagram without an approved draft
            sync_res = pq._post_item_sync(q_unapproved, "public")
            self.assertEqual(len(ig_calls), 0)
            self.assertTrue(any(v.get("status") == "draft" for v in sync_res.values()))

            # 4b. YouTube needs approval too: draft -> 409 -> approve -> may post
            r_yt = self.client.post("/api/post-queue", json={"clip_id": "c_draft", "platforms": ["youtube"]})
            yt_id = r_yt.json()["id"]
            self.assertEqual(r_yt.json()["status"], "draft")
            self.assertEqual(self.client.post(f"/api/post-queue/{yt_id}/post-now").status_code, 409)
            self.assertEqual(self.client.post(f"/api/post-queue/{yt_id}/approve").json()["status"], "queued")
            self.assertEqual(self.client.post("/api/post-queue/nope/approve").status_code, 404)

            # 5. Rejected draft cannot be approved/published
            rej = rp.create_draft(clip_id="c_draft")
            rp.reject_draft(rej["id"])
            with self.assertRaises(sp.PostError):
                rp.approve_and_publish_draft(rej["id"], publish_now=True)
            r_app_rej = self.client.post(f"/api/reels/drafts/{rej['id']}/approve", json={"publish_now": True})
            self.assertEqual(r_app_rej.status_code, 400)

        # 6. POST /api/library/{clip_id}/edit respects draft mode when queue_post=True
        async def fake_render(*args, **kwargs):
            return None

        async def _run_edit_and_poll() -> dict:
            transport = httpx.ASGITransport(app=app_main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
                r_edit = await ac.post(
                    "/api/library/c_draft/edit",
                    json={"queue_post": True, "queue_platforms": ["instagram"]},
                )
                self.assertEqual(r_edit.status_code, 200)
                body = {}
                for _ in range(40):
                    await asyncio.sleep(0.05)
                    body = (await ac.get("/api/library/c_draft/edit/status")).json()
                    if body.get("status") in ("done", "failed"):
                        return body
                return body

        with (
            patch.object(clip_lib, "edit_info", return_value={"meta": fake_meta, "edit": fake_edit}),
            patch.object(clip_lib, "find", return_value=fake_meta),
            patch.object(clip_lib, "update_edit"),
            patch.object(app_main, "render_highlight_clip", side_effect=fake_render),
            patch("pipeline.reels_agent._resolve_provider", return_value=("offline", "")),
        ):
            api_routes._edit_jobs.pop("c_draft", None)
            status_body = asyncio.run(_run_edit_and_poll())
            self.assertEqual(status_body.get("status"), "done")
            self.assertTrue(status_body.get("drafted"))
            self.assertFalse(status_body.get("queued"))

    def test_06_tracebacks_are_redacted(self):
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        handler.addFilter(app_main.SecretRedactingFilter())
        lg = logging.getLogger("autoshorts.test_traceback")
        lg.addHandler(handler)
        try:
            raise RuntimeError(f"GET https://graph.instagram.com/me?access_token={FAKE_IGAA} failed")
        except RuntimeError:
            lg.exception("Posting crashed")
        finally:
            lg.removeHandler(handler)
        self.assertIn("Traceback", buf.getvalue())
        self._assert_no_secrets(buf.getvalue(), "traceback output")

    def test_07_every_baseline_route_still_exists(self):
        """Compares against the routes in the pre-redesign commit, so none can be dropped unnoticed."""
        pat = re.compile(r'^@(?:router|app)\.(get|post|put|patch|delete|head)\("([^"]+)"', re.M)
        for rel in ("backend/api/routes.py", "backend/main.py"):
            old = subprocess.run(["git", "show", f"{BASELINE_COMMIT}:{rel}"], cwd=str(REPO_ROOT), capture_output=True)
            if old.returncode != 0:
                self.skipTest("baseline commit is not in this checkout")
            before = set(pat.findall(old.stdout.decode("utf-8")))
            now = set(pat.findall((REPO_ROOT / rel).read_text(encoding="utf-8")))
            self.assertGreater(len(before), 0)
            self.assertEqual(before - now, set(), f"routes removed from {rel}")

    def test_08_account_tokens_live_in_dotenv_only(self):
        """YouTube and extra Instagram tokens go to .env, not to the accounts file, and move there from old files."""
        import tempfile
        from core.config import redact_secrets
        with tempfile.TemporaryDirectory() as d:
            env = Path(d) / ".env"
            accounts = Path(d) / "social_accounts.json"
            old = {"version": 2, "youtube_client": {"client_id": "cid-1", "client_secret": "client-secret-1"},
                   "accounts": [{"id": "yt_a", "platform": "youtube", "name": "Chan", "refresh_token": "refresh-secret-1"}]}
            accounts.write_text(json.dumps(old), encoding="utf-8")
            keys = ("IG_ACCESS_TOKEN", "IG_USER_ID", "IG_GRAPH_HOST", "IG_TOKEN_ISSUED_AT", "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET")
            with patch.dict(os.environ, {"AUTOSHORTS_DOTENV_PATH": str(env)}), patch.object(sp, "ACCOUNTS_FILE", accounts), \
                    patch.object(sp, "IG_ENV_META_FILE", Path(d) / "meta.json"):
                for k in [k for k in os.environ if k.startswith("ACCT_")] + list(keys):
                    os.environ.pop(k, None)
                self.assertEqual(sp.list_accounts("youtube")[0]["refresh_token"], "refresh-secret-1")
                self.assertEqual(sp._load()["youtube_client"]["client_secret"], "client-secret-1")
                sp._save_ig_credentials("first-ig-token", "11", "one", "graph.instagram.com")
                sp._save_ig_credentials("second-ig-token", "22", "two", "graph.instagram.com")
                self.assertEqual({a["name"]: a["access_token"] for a in sp.list_accounts("instagram")},
                                 {"one": "first-ig-token", "two": "second-ig-token"})
                on_disk = accounts.read_text(encoding="utf-8") + (Path(d) / "meta.json").read_text(encoding="utf-8")
                in_env = env.read_text(encoding="utf-8")
                for secret in ("client-secret-1", "refresh-secret-1", "first-ig-token", "second-ig-token"):
                    self.assertNotIn(secret, on_disk)
                    self.assertIn(secret, in_env)
                    self.assertNotIn(secret, json.dumps(sp.accounts_status()))
                    self.assertNotIn(secret, redact_secrets(f"failed with {secret}"))
                sp.remove_account("yt_a")
                self.assertNotIn("refresh-secret-1", env.read_text(encoding="utf-8"))

    def test_04_official_endpoints_only_and_zero_scraping(self):
        # Runtime host allowlist checks
        self.assertEqual(cfg.get_ig_graph_host("graph.instagram.com"), "graph.instagram.com")
        self.assertEqual(cfg.get_ig_graph_host("graph.facebook.com"), "graph.facebook.com")
        for bad_host in ("instagram.com", "www.instagram.com", "i.instagram.com", "evil.attacker.com"):
            with self.assertRaises(ValueError):
                cfg.get_ig_graph_host(bad_host)

        with patch.dict(os.environ, {"IG_GRAPH_HOST": "i.instagram.com"}):
            with self.assertRaises(ValueError):
                rca.download_own_reel_media("17900001")

        # Static AST + URL scan across backend product code (excluding backend/tests)
        ig_url_re = re.compile(r"https?://([A-Za-z0-9.-]*instagram\.com|[A-Za-z0-9.-]*facebook\.com)/?", re.I)
        allowed_ig_hosts = {"graph.instagram.com", "graph.facebook.com", "rupload.facebook.com", "www.instagram.com"}

        for py_file in sorted(BACKEND_DIR.rglob("*.py")):
            rel = py_file.relative_to(BACKEND_DIR)
            if rel.parts[0] in ("tests", "venv", ".venv", "__pycache__"):
                continue
            src = py_file.read_text(encoding="utf-8-sig")
            tree = ast.parse(src, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root_pkg = alias.name.split(".")[0].lower()
                        self.assertNotIn(root_pkg, FORBIDDEN_SCRAPING_LIBS, f"Forbidden scraping lib {root_pkg} imported in {rel}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root_pkg = node.module.split(".")[0].lower()
                    self.assertNotIn(root_pkg, FORBIDDEN_SCRAPING_LIBS, f"Forbidden scraping lib {root_pkg} imported in {rel}")

            for m in ig_url_re.finditer(src):
                host = m.group(1).lower()
                # www.instagram.com is only allowed for public permalink construction / regex matching, never API login/scraping
                self.assertIn(host, allowed_ig_hosts, f"Disallowed Instagram/Facebook host {host!r} in {rel}")
                self.assertNotIn("i.instagram.com", src.lower(), f"Private IG API host i.instagram.com found in {rel}")

    def test_05_existing_and_new_routes_registered_and_responding(self):
        openapi_paths = app_main.app.openapi().get("paths") or {}
        registered = {
            (method.upper(), path)
            for path, methods_map in openapi_paths.items()
            for method in methods_map.keys()
            if method.lower() in {"get", "post", "put", "patch", "delete", "options", "head"}
        }
        required_routes = [
            ("GET", "/"),
            ("GET", "/api/health"),
            ("GET", "/api/system/status"),
            ("GET", "/api/tokens"),
            ("POST", "/api/tokens/refill"),
            ("POST", "/api/upload"),
            ("POST", "/api/upload-chat"),
            ("POST", "/api/upload-screenshot"),
            ("POST", "/api/upload-logo"),
            ("POST", "/api/register-path"),
            ("POST", "/api/download-url"),
            ("POST", "/api/process"),
            ("GET", "/api/jobs/{job_id}"),
            ("POST", "/api/jobs/{job_id}/cancel"),
            ("POST", "/api/jobs/{job_id}/stop"),
            ("GET", "/api/jobs/{job_id}/events"),
            ("POST", "/api/cookies/test"),
            ("GET", "/api/live"),
            ("GET", "/api/videos"),
            ("GET", "/api/clips/{clip_id}/poster"),
            ("GET", "/api/clips/{clip_id}/stream"),
            ("GET", "/api/clips/{clip_id}/download"),
            ("GET", "/api/library"),
            ("GET", "/api/library/export.csv"),
            ("POST", "/api/library/delete-all"),
            ("DELETE", "/api/library/{clip_id}"),
            ("POST", "/api/library/{clip_id}/edit"),
            ("GET", "/api/library/{clip_id}/studio"),
            ("POST", "/api/library/{clip_id}/agent"),
            ("POST", "/api/thumbnails"),
            ("GET", "/api/social/accounts"),
            ("GET", "/api/social/insights"),
            ("GET", "/api/post-queue"),
            ("POST", "/api/post-queue"),
            ("PUT", "/api/post-queue/schedule"),
            ("POST", "/api/post-queue/{item_id}/post-now"),
            ("POST", "/api/reels/analytics/sync"),
            ("GET", "/api/reels/analytics/report"),
            ("GET", "/api/reels/analytics/export.csv"),
            ("POST", "/api/reels/analysis/run"),
            ("GET", "/api/reels/analysis"),
            ("GET", "/api/reels/training-readiness"),
            ("GET", "/api/reels/rules"),
            ("POST", "/api/reels/rules/approve"),
            ("POST", "/api/reels/rules/reject"),
            ("GET", "/api/reels/drafts"),
            ("POST", "/api/reels/drafts"),
            ("POST", "/api/reels/drafts/{draft_id}/approve"),
            ("POST", "/api/reels/drafts/{draft_id}/reject"),
            ("GET", "/api/reels/publish-log"),
            ("GET", "/api/campaigns"),
            ("GET", "/api/campaigns/saved"),
            ("GET", "/api/sessions"),
        ]
        for method, path in required_routes:
            self.assertIn((method, path), registered, f"Missing backend route: {method} {path}")

        for get_path in (
            "/",
            "/api/health",
            "/api/system/status",
            "/api/tokens",
            "/api/library",
            "/api/social/accounts",
            "/api/post-queue",
            "/api/reels/analytics/report",
            "/api/reels/analysis",
            "/api/reels/training-readiness",
            "/api/reels/rules",
            "/api/reels/drafts",
            "/api/reels/publish-log",
            "/api/campaigns/saved",
            "/api/sessions",
        ):
            r = self.client.get(get_path)
            self.assertEqual(r.status_code, 200, f"GET {get_path} returned {r.status_code}: {r.text}")


if __name__ == "__main__":
    unittest.main()
