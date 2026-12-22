"""
Posting finished clips to YouTube Shorts and Instagram Reels.

Accounts live in storage/social_accounts.json (names and ids); every token and client secret lives in .env only.

YouTube: the user makes a Google Cloud OAuth client of type "Desktop app" with the YouTube Data
API v3 enabled, pastes its id + secret, and signs in in their browser. Google allows any
loopback redirect for desktop clients, so the callback is this backend. Upload = resumable upload
of the .mp4; a vertical video under 3 min becomes a Short by itself (#Shorts is added too).
Projects Google has not audited can only upload Private videos (Google locks them).

Instagram: an Instagram Business/Creator account. The user pastes an access token from their
Meta app ("Instagram API with Instagram Login" -> Generate token, or a Facebook Login token with
instagram_content_publish). Upload = resumable upload to rupload.facebook.com, wait for the
container to finish processing, then media_publish.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, urlparse

import httpx

from core.config import (
    ALLOWED_IG_GRAPH_HOSTS,
    IG_GRAPH_VERSION,
    IG_TOKEN_MAX_AGE_DAYS,
    IG_TOKEN_REFRESH_AFTER_DAYS,
    IG_TOKEN_WARN_DAYS,
    PORT,
    STORAGE_DIR,
    get_ig_graph_host,
    get_ig_graph_version,
    redact_secrets,
    update_dotenv_keys,
)

logger = logging.getLogger("autoshorts.social_post")

ACCOUNTS_FILE = STORAGE_DIR / "social_accounts.json"
IG_ENV_META_FILE = STORAGE_DIR / "ig_env_meta.json"
PLATFORMS = ("youtube", "instagram")
GRAPH_VERSION = IG_GRAPH_VERSION  # configurable via IG_GRAPH_VERSION in .env
# readonly = channel/video stats on the Insights page; yt-analytics.readonly = watch time there
YT_SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
             "https://www.googleapis.com/auth/yt-analytics.readonly")
_lock = threading.Lock()
_oauth_states: Dict[str, Any] = {}  # state -> (started, account id to reconnect or None)


def _graph_version() -> str:
    """Returns configured Graph API version, honoring both .env and test overrides."""
    if GRAPH_VERSION != IG_GRAPH_VERSION:
        return GRAPH_VERSION
    return get_ig_graph_version()


class PostError(Exception):
    """A posting failure with a message the user can act on."""


# ------------------------------------------------------------------------------
# Account storage: several YouTube channels and Instagram accounts.
#   {"version": 2, "youtube_client": {client_id, client_secret},
#    "accounts": [{"id", "platform", "name", ...tokens}]}
# The old one-account-per-platform file ({"youtube": {...}, "instagram": {...}}) is read as v2;
# its accounts get the ids "yt_legacy" / "ig_legacy" (post queue results keyed "youtube" /
# "instagram" belong to them).
# ------------------------------------------------------------------------------
LEGACY_IDS = {"youtube": "yt_legacy", "instagram": "ig_legacy"}


def _migrate(data: Dict[str, Any]) -> Dict[str, Any]:
    if data.get("version") == 2:
        data.setdefault("accounts", [])
        data.setdefault("youtube_client", {})
        return data
    out: Dict[str, Any] = {"version": 2, "youtube_client": {}, "accounts": []}
    yt, ig = data.get("youtube") or {}, data.get("instagram") or {}
    if yt.get("client_id"):
        out["youtube_client"] = {"client_id": yt["client_id"], "client_secret": yt.get("client_secret")}
    if yt.get("refresh_token"):
        acc = {k: v for k, v in yt.items() if k not in ("client_id", "client_secret", "channel_title")}
        out["accounts"].append({**acc, "id": LEGACY_IDS["youtube"], "platform": "youtube",
                                "name": yt.get("channel_title") or "YouTube channel"})
    if ig.get("access_token") and ig.get("user_id"):
        out["accounts"].append({**{k: v for k, v in ig.items() if k != "username"}, "id": LEGACY_IDS["instagram"],
                                "platform": "instagram", "name": ig.get("username") or "Instagram"})
    return out


# Secrets of the accounts are kept in .env as ACCT_<ID>_<FIELD> and never written to the accounts file.
SECRET_FIELDS = ("access_token", "refresh_token")
CLIENT_KEYS = {"client_id": "YOUTUBE_CLIENT_ID", "client_secret": "YOUTUBE_CLIENT_SECRET"}


def _secrets_in_env() -> bool:
    """False only for tests with their own storage folder and no .env of their own."""
    return bool(os.getenv("AUTOSHORTS_DOTENV_PATH")) or not os.getenv("BACKEND_BASE_DIR")


def _secret_key(account_id: Any, field: str) -> str:
    return f"ACCT_{re.sub(r'[^A-Za-z0-9]', '_', str(account_id))}_{field}".upper()


def _ensure_dotenv() -> None:
    from core.config import active_dotenv_path
    dp = active_dotenv_path()
    if not dp.exists():
        dp.write_text("# Hookline local secrets (never commit)\n", encoding="utf-8")


def _load() -> Dict[str, Any]:
    try:
        data = _migrate(json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8")))
    except Exception:
        return _migrate({})
    if not _secrets_in_env():
        return data
    inline = any(a.get(f) for a in data["accounts"] for f in SECRET_FIELDS) or bool(data["youtube_client"])
    if inline:  # written by an older version: move the secrets to .env now
        _save(data)
    for field, key in CLIENT_KEYS.items():
        if os.getenv(key):
            data["youtube_client"][field] = os.environ[key]
    for a in data["accounts"]:
        for field in SECRET_FIELDS:
            val = os.getenv(_secret_key(a["id"], field))
            if val:
                a[field] = val
    return data


def _save(data: Dict[str, Any]) -> None:
    data = _migrate(data)
    if _secrets_in_env():
        updates = {key: str(data["youtube_client"].get(field) or "") for field, key in CLIENT_KEYS.items()}
        for a in data["accounts"]:
            updates.update({_secret_key(a["id"], f): str(a[f]) for f in SECRET_FIELDS if a.get(f)})
        # Removed accounts: empty their keys.
        updates.update({k: "" for k, v in os.environ.items() if k.startswith("ACCT_") and v and k not in updates})
        updates = {k: v for k, v in updates.items() if os.getenv(k, "") != v}
        if updates:
            _ensure_dotenv()
            update_dotenv_keys(updates)
        data = {**data, "youtube_client": {},
                "accounts": [{k: v for k, v in a.items() if k not in SECRET_FIELDS} for a in data["accounts"]]}
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ACCOUNTS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(ACCOUNTS_FILE)


def _clear_insights() -> None:
    try:
        from pipeline.social_insights import clear_cache
        clear_cache()
    except Exception:
        pass


def _parse_token_ts(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val) if float(val) > 0 else None
    s = str(val).strip()
    try:
        return float(s) if float(s) > 0 else None
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def token_health(acc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Non-secret token age and 60-day expiry status for UI/API responses."""
    if not acc:
        return None
    host = acc.get("host") or "graph.instagram.com"
    source = acc.get("source") or "storage"
    issued_ts = _parse_token_ts(acc.get("token_at"))
    auto_refreshable = host == "graph.instagram.com"
    if issued_ts is None:
        return {
            "source": source,
            "host": host,
            "issued_at": None,
            "age_days": None,
            "expires_in_days": None,
            "max_age_days": IG_TOKEN_MAX_AGE_DAYS,
            "warn_threshold_days": IG_TOKEN_WARN_DAYS,
            "warning": "Token age unknown (set IG_TOKEN_ISSUED_AT in .env or refresh token to track 60-day expiry).",
            "expired": False,
            "auto_refreshable": auto_refreshable,
        }
    age_days = max(0.0, (time.time() - issued_ts) / 86400.0)
    expires_in = max(0.0, float(IG_TOKEN_MAX_AGE_DAYS) - age_days)
    expired = age_days >= IG_TOKEN_MAX_AGE_DAYS
    warning = None
    if expired:
        warning = "Instagram token has reached the 60-day expiry limit. Generate or paste a new long-lived token in .env."
    elif expires_in <= IG_TOKEN_WARN_DAYS:
        warning = (
            f"Instagram token is {int(age_days)} days old ({int(expires_in)} days left before 60-day expiry). "
            + ("Auto-refresh or click Refresh Token soon." if auto_refreshable else "Generate a fresh token soon.")
        )
    try:
        issued_iso = datetime.fromtimestamp(issued_ts, tz=timezone.utc).isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        issued_iso = None
    return {
        "source": source,
        "host": host,
        "issued_at": issued_iso,
        "age_days": round(age_days, 1),
        "expires_in_days": round(expires_in, 1),
        "max_age_days": IG_TOKEN_MAX_AGE_DAYS,
        "warn_threshold_days": IG_TOKEN_WARN_DAYS,
        "warning": warning,
        "expired": expired,
        "auto_refreshable": auto_refreshable,
    }


def _load_env_meta() -> Dict[str, Any]:
    """Reads non-secret metadata for the .env Instagram account (never stores tokens)."""
    try:
        data = json.loads(IG_ENV_META_FILE.read_text(encoding="utf-8"))
        data.pop("access_token", None)
        return data
    except Exception:
        return {}


def _save_env_meta(meta: Dict[str, Any]) -> None:
    safe = {k: v for k, v in meta.items() if k not in ("access_token", "client_secret")}
    IG_ENV_META_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = IG_ENV_META_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(safe, indent=2), encoding="utf-8")
    tmp.replace(IG_ENV_META_FILE)


def _env_instagram_account(resolve_if_missing: bool = False) -> Optional[Dict[str, Any]]:
    token = (os.getenv("IG_ACCESS_TOKEN") or "").strip()
    if not token or token in ("your_token_here", "your_access_token_here"):
        return None
    meta = _load_env_meta()
    host = get_ig_graph_host(os.getenv("IG_GRAPH_HOST") or meta.get("host"))
    uid = (os.getenv("IG_USER_ID") or meta.get("user_id") or "").strip()
    name = (meta.get("name") or "").strip() or "Instagram (.env)"
    issued_ts = _parse_token_ts(os.getenv("IG_TOKEN_ISSUED_AT")) or _parse_token_ts(meta.get("token_at"))
    if resolve_if_missing and (not uid or name == "Instagram (.env)"):
        ver = _graph_version()
        base = f"https://{host}/{ver}"
        try:
            if host == "graph.instagram.com":
                r = httpx.get(f"{base}/me",
                              params={"fields": "user_id,username,account_type", "access_token": token}, timeout=15)
                if r.status_code == 200 and r.json().get("user_id"):
                    j = r.json()
                    uid = str(j["user_id"])
                    name = j.get("username") or name
            else:
                if uid:
                    r = httpx.get(f"{base}/{uid}",
                                  params={"fields": "id,username", "access_token": token}, timeout=15)
                    if r.status_code == 200 and r.json().get("id"):
                        name = r.json().get("username") or name
                else:
                    r = httpx.get(f"{base}/me/accounts",
                                  params={"fields": "name,instagram_business_account{id,username}", "access_token": token}, timeout=15)
                    if r.status_code == 200:
                        for page in r.json().get("data") or []:
                            iba = page.get("instagram_business_account")
                            if iba and iba.get("id"):
                                uid = str(iba["id"])
                                name = iba.get("username") or name
                                break
            if uid:
                _save_env_meta({
                    "user_id": uid,
                    "name": name,
                    "host": host,
                    "token_at": issued_ts,
                    "connected_at": meta.get("connected_at") or datetime.now().isoformat(timespec="seconds"),
                })
        except Exception as e:
            logger.debug(f"Could not resolve .env IG metadata: {redact_secrets(str(e))}")
    return {
        "id": "ig_env",
        "platform": "instagram",
        "source": "env",
        "access_token": token,
        "user_id": uid,
        "name": name,
        "host": host,
        "token_at": issued_ts,
        "connected_at": meta.get("connected_at"),
    }


def list_accounts(platform: Optional[str] = None) -> List[Dict[str, Any]]:
    """Raw account records (with tokens: backend use only)."""
    accs = [a for a in _load()["accounts"] if platform is None or a.get("platform") == platform]
    if platform in (None, "instagram"):
        env_ig = _env_instagram_account(resolve_if_missing=False)
        if env_ig:
            accs = [env_ig] + [a for a in accs if str(a.get("user_id")) != str(env_ig.get("user_id"))]
    return accs


def get_account(platform: str, account_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The given account, or the platform's first one when no id is given."""
    accs = list_accounts(platform)
    if account_id:
        return next((a for a in accs if a["id"] == account_id), None)
    return accs[0] if accs else None


def _update_account(account_id: str, fields: Dict[str, Any]) -> None:
    with _lock:
        data = _load()
        for a in data["accounts"]:
            if a["id"] == account_id:
                a.update(fields)
        _save(data)


def _upsert_account(platform: str, match: Dict[str, Any], fields: Dict[str, Any]) -> str:
    """Updates the account of this platform whose fields equal `match` (a reconnect), else adds one."""
    with _lock:
        data = _load()
        acc = next((a for a in data["accounts"] if a.get("platform") == platform and match
                    and all(a.get(k) == v for k, v in match.items())), None)
        if acc is None:
            acc = {"id": f"{platform[:2]}_{secrets.token_hex(4)}", "platform": platform}
            data["accounts"].append(acc)
        acc.update(fields)
        _save(data)
        aid = acc["id"]
    _clear_insights()
    return aid


def _clear_env_ig() -> bool:
    had = bool((os.getenv("IG_ACCESS_TOKEN") or "").strip())
    update_dotenv_keys({"IG_ACCESS_TOKEN": "", "IG_USER_ID": "", "IG_TOKEN_ISSUED_AT": ""})
    for k in ("IG_ACCESS_TOKEN", "IG_USER_ID", "IG_TOKEN_ISSUED_AT"):
        os.environ.pop(k, None)
    IG_ENV_META_FILE.unlink(missing_ok=True)
    return had


def remove_account(account_id: str) -> bool:
    if account_id == "ig_env":
        removed = _clear_env_ig()
        _clear_insights()
        return removed
    with _lock:
        data = _load()
        before = len(data["accounts"])
        data["accounts"] = [a for a in data["accounts"] if a["id"] != account_id]
        _save(data)
    _clear_insights()
    return len(data["accounts"]) < before


def account_label(account_id: str) -> str:
    a = next((x for x in list_accounts() if x["id"] == account_id), None)
    if not a:
        return account_id
    return f"@{a.get('name')}" if a.get("platform") == "instagram" else str(a.get("name") or account_id)


def _public(a: Dict[str, Any]) -> Dict[str, Any]:
    out = {"id": a["id"], "platform": a.get("platform"), "name": a.get("name"), "connected_at": a.get("connected_at")}
    if a.get("platform") == "instagram":
        out["source"] = a.get("source") or "storage"
        out["token_health"] = token_health(a)
    return out


def accounts_status() -> Dict[str, Any]:
    """What the frontend may see: connected accounts per platform, channel / username. No secrets."""
    data = _load()
    client = data.get("youtube_client") or {}
    yts = [a for a in data["accounts"] if a.get("platform") == "youtube" and a.get("refresh_token")]
    env_ig = _env_instagram_account(resolve_if_missing=False)
    stored_igs = [a for a in data["accounts"] if a.get("platform") == "instagram" and a.get("access_token") and a.get("user_id")]
    igs: List[Dict[str, Any]] = []
    if env_ig:
        igs.append(env_ig)
        igs.extend(a for a in stored_igs if str(a.get("user_id")) != str(env_ig.get("user_id")))
    else:
        igs = stored_igs
    primary_ig = igs[0] if igs else None
    return {
        "youtube": {"connected": bool(yts), "has_client": bool(client.get("client_id") and client.get("client_secret")),
                    "name": yts[0].get("name") if yts else None, "connected_at": yts[0].get("connected_at") if yts else None,
                    "redirect_uri": youtube_redirect_uri(), "accounts": [_public(a) for a in yts]},
        "instagram": {"connected": bool(igs), "name": primary_ig.get("name") if primary_ig else None,
                      "connected_at": primary_ig.get("connected_at") if primary_ig else None,
                      "graph_version": _graph_version(),
                      "token_health": token_health(primary_ig),
                      "accounts": [_public(a) for a in igs]},
    }


def disconnect(platform: str) -> None:
    """Removes every account of this platform (the YouTube OAuth client stays, so reconnecting is one click)."""
    if platform == "instagram":
        _clear_env_ig()
    with _lock:
        data = _load()
        data["accounts"] = [a for a in data["accounts"] if a.get("platform") != platform]
        _save(data)
    _clear_insights()


def _chunks(path: Path, size: int = 1 << 20):
    """The file in 1 MB pieces, so a big clip is never read into memory at once."""
    with path.open("rb") as f:
        while True:
            b = f.read(size)
            if not b:
                return
            yield b


def _err_text(r: httpx.Response) -> str:
    try:
        j = r.json()
        e = j.get("error")
        if isinstance(e, dict):
            msg = str(e.get("message") or e.get("error_user_msg") or e)[:300]
            return redact_secrets(msg)
        return redact_secrets(str(j.get("error_description") or e or j)[:300])
    except Exception:
        return redact_secrets(r.text[:300])


# ------------------------------------------------------------------------------
# YouTube
# ------------------------------------------------------------------------------
def youtube_redirect_uri() -> str:
    return f"http://127.0.0.1:{PORT}/api/social/youtube/callback"


def _youtube_client() -> Dict[str, Any]:
    return _load().get("youtube_client") or {}


def youtube_auth_url(client_id: str = "", client_secret: str = "", account_id: Optional[str] = None) -> str:
    """Google sign-in link. With account_id it reconnects that channel; without, it adds a channel
    (Google shows its account / channel picker, so another channel can be chosen)."""
    if client_id.strip() or client_secret.strip():
        if not (client_id.strip() and client_secret.strip()):
            raise PostError("Paste both the client ID and the client secret (the secret starts with GOCSPX-).")
        with _lock:
            data = _load()
            data["youtube_client"] = {"client_id": client_id.strip(), "client_secret": client_secret.strip()}
            _save(data)
    yt = _youtube_client()
    if not yt.get("client_id") or not yt.get("client_secret"):
        raise PostError("Paste your Google OAuth client ID and secret first (Google Cloud Console -> "
                        "APIs & Services -> Credentials -> Create OAuth client -> Desktop app).")
    state = secrets.token_urlsafe(24)
    now = time.time()
    for s, v in list(_oauth_states.items()):
        if now - v[0] > 900:
            _oauth_states.pop(s, None)
    _oauth_states[state] = (now, account_id or None)
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": yt["client_id"], "redirect_uri": youtube_redirect_uri(), "response_type": "code",
        "scope": YT_SCOPES, "access_type": "offline", "prompt": "select_account consent", "state": state,
    })


def youtube_finish_auth(code: str, state: str) -> str:
    entry = _oauth_states.pop(state, None) if state else None
    if entry is None:
        raise PostError("This sign-in link expired or was not started here. Press Connect YouTube again.")
    reconnect_id = entry[1]
    yt = _youtube_client()
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "code": code, "client_id": yt.get("client_id"), "client_secret": yt.get("client_secret"),
        "redirect_uri": youtube_redirect_uri(), "grant_type": "authorization_code"}, timeout=30)
    if r.status_code != 200:
        raise PostError(f"Google refused the sign-in: {_err_text(r)}")
    tok = r.json()
    if not tok.get("refresh_token"):
        raise PostError("Google sent no refresh token. Remove the app's access at "
                        "myaccount.google.com/permissions and connect again.")
    title, channel_id = None, None
    try:
        c = httpx.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                      headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=20)
        items = c.json().get("items") or []
        if items:
            title, channel_id = items[0]["snippet"]["title"], items[0].get("id")
    except Exception as e:
        logger.warning(f"YouTube channel lookup failed: {e}")
    fields = {"refresh_token": tok["refresh_token"], "access_token": tok.get("access_token"),
              "expires_at": time.time() + float(tok.get("expires_in") or 3600) - 60,
              "connected_at": datetime.now().isoformat(timespec="seconds"), "name": title or "YouTube channel"}
    if channel_id:
        fields["channel_id"] = channel_id
    # The same channel signed in again updates its account; an old account saved without a
    # channel id matches by name.
    match: Dict[str, Any] = {"id": reconnect_id} if reconnect_id else {}
    if not match and channel_id:
        known = list_accounts("youtube")
        if any(a.get("channel_id") == channel_id for a in known):
            match = {"channel_id": channel_id}
        elif title and any(not a.get("channel_id") and a.get("name") == title for a in known):
            match = {"name": title}
    _upsert_account("youtube", match, fields)
    return title or "YouTube channel"


def _youtube_token(account_id: Optional[str] = None) -> str:
    yt = get_account("youtube", account_id) or {}
    if not yt.get("refresh_token"):
        raise PostError("This YouTube channel is not connected any more. Open Settings and connect it again."
                        if account_id else "YouTube is not connected. Open Settings and press Connect YouTube.")
    if yt.get("access_token") and float(yt.get("expires_at") or 0) > time.time():
        return yt["access_token"]
    client = _youtube_client()
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": client.get("client_id"), "client_secret": client.get("client_secret"),
        "refresh_token": yt["refresh_token"], "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        raise PostError(f"YouTube sign-in for {yt.get('name') or 'this channel'} expired ({_err_text(r)}). "
                        "Open Settings and press Sign in again next to it.")
    tok = r.json()
    _update_account(yt["id"], {"access_token": tok["access_token"],
                               "expires_at": time.time() + float(tok.get("expires_in") or 3600) - 60})
    return tok["access_token"]


def post_youtube(mp4: Path, title: str, description: str, tags: List[str], privacy: str = "public",
                 account_id: Optional[str] = None) -> Dict[str, Any]:
    token = _youtube_token(account_id)
    if "#shorts" not in (title + description).lower():
        description = (description + "\n\n#Shorts").strip()
    body = {
        "snippet": {"title": (title or mp4.stem)[:100], "description": description[:4900],
                    "tags": [t.lstrip("#") for t in tags][:15], "categoryId": "20"},  # 20 = Gaming
        "status": {"privacyStatus": privacy if privacy in ("public", "unlisted", "private") else "public",
                   "selfDeclaredMadeForKids": False},
    }
    size = mp4.stat().st_size
    with httpx.Client(timeout=httpx.Timeout(60, read=600, write=600)) as cl:
        r = cl.post("https://www.googleapis.com/upload/youtube/v3/videos",
                    params={"uploadType": "resumable", "part": "snippet,status"},
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                             "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                    content=json.dumps(body))
        if r.status_code != 200 or not r.headers.get("location"):
            msg = _err_text(r)
            if "quota" in msg.lower():
                msg += " (YouTube allows about 6 uploads a day on a new project; the rest wait for tomorrow.)"
            raise PostError(f"YouTube would not start the upload: {msg}")
        up = cl.put(r.headers["location"], content=_chunks(mp4),
                    headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    if up.status_code not in (200, 201):
        raise PostError(f"YouTube upload failed: {_err_text(up)}")
    vid = up.json()
    got_privacy = (vid.get("status") or {}).get("privacyStatus")
    note = None
    if privacy == "public" and got_privacy and got_privacy != "public":
        note = (f"YouTube made it {got_privacy}: Google locks uploads from unaudited API projects to private. "
                "Switch it to public in YouTube Studio, or apply for the API audit.")
    return {"url": f"https://youtube.com/shorts/{vid['id']}", "post_id": vid["id"], "note": note}


# ------------------------------------------------------------------------------
# Instagram
# ------------------------------------------------------------------------------
def _save_ig_credentials(token: str, user_id: str, username: str, host: str, issued_ts: Optional[float] = None) -> str:
    """Saves Instagram credentials to .env (never prints or logs token; non-secret meta cached separately)."""
    host = get_ig_graph_host(host)
    ts = issued_ts or time.time()
    issued_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")
    main_acc = _env_instagram_account()
    # The first account uses the IG_* keys; further accounts are added next to it, not over it.
    if _secrets_in_env() and (not main_acc or str(main_acc.get("user_id") or user_id) == str(user_id)):
        _ensure_dotenv()
        update_dotenv_keys({
            "IG_GRAPH_HOST": host,
            "IG_USER_ID": str(user_id),
            "IG_ACCESS_TOKEN": token,
            "IG_TOKEN_ISSUED_AT": issued_iso,
        })
        _save_env_meta({
            "user_id": str(user_id),
            "name": username or "Instagram",
            "host": host,
            "token_at": ts,
            "connected_at": datetime.now().isoformat(timespec="seconds"),
        })
        _clear_insights()
        return username or "Instagram"
    _upsert_account("instagram", {"user_id": str(user_id)},
                    {"access_token": token, "user_id": str(user_id), "name": username or "Instagram",
                     "host": host, "token_at": ts,
                     "connected_at": datetime.now().isoformat(timespec="seconds")})
    _clear_insights()
    return username or "Instagram"


def _save_fb_instagram(token: str, iba: Dict[str, Any]) -> str:
    return _save_ig_credentials(token, str(iba["id"]), iba.get("username") or "Instagram", "graph.facebook.com")


def _granted_permissions(token: str) -> List[str]:
    try:
        fb_host = get_ig_graph_host("graph.facebook.com")
        r = httpx.get(f"https://{fb_host}/{_graph_version()}/me/permissions",
                      params={"access_token": token}, timeout=20)
        return [p["permission"] for p in r.json().get("data") or [] if p.get("status") == "granted"]
    except Exception:
        return []


def _missing_note(token: str) -> str:
    granted = _granted_permissions(token)
    if not granted:
        return ""
    need = ["instagram_basic", "instagram_content_publish", "business_management", "instagram_manage_insights"]
    missing = [p for p in need if p not in granted]
    return (f" The token has: {', '.join(granted)}."
            + (f" Missing: {', '.join(missing)} - generate a new token with these ticked." if missing else ""))


def _portfolio_instagram(token: str, business_id: str = "") -> Optional[Dict[str, Any]]:
    """Instagram account added to a business portfolio without a Facebook Page (system-user tokens).
    Business -> instagram_business_accounts gives IG User ids that can publish. The ID the user
    pastes may also be the Instagram account's own ID (Business settings -> Instagram accounts)."""
    fb = f"https://{get_ig_graph_host('graph.facebook.com')}/{_graph_version()}"
    if business_id:
        r = httpx.get(f"{fb}/{business_id}", params={"fields": "id,username", "access_token": token}, timeout=20)
        logger.info(f"Instagram connect: {business_id} as Instagram account -> HTTP {r.status_code}")
        if r.status_code == 200 and r.json().get("username"):
            return r.json()
    ids = [business_id] if business_id else []
    if not ids:
        r = httpx.get(f"{fb}/me/businesses", params={"fields": "id,name", "access_token": token}, timeout=20)
        logger.info(f"Instagram connect: /me/businesses -> HTTP {r.status_code}")
        if r.status_code == 200:
            ids = [b["id"] for b in r.json().get("data") or [] if b.get("id")]
    for bid in ids:
        r = httpx.get(f"{fb}/{bid}/instagram_business_accounts",
                      params={"fields": "id,username", "access_token": token}, timeout=20)
        logger.info(f"Instagram connect: portfolio {bid} instagram_business_accounts -> HTTP {r.status_code}")
        if r.status_code == 200:
            for acc in r.json().get("data") or []:
                if acc.get("id"):
                    return acc
        elif business_id:
            raise PostError(f"Meta would not show ID {bid} to this token, as a portfolio or as an Instagram "
                            "account. Try the Instagram account's ID instead (Business settings -> Accounts -> "
                            "Instagram accounts -> your account; the number under its name)."
                            + _missing_note(token))
    return None


def instagram_connect(access_token: str, business_id: str = "") -> str:
    """Checks a pasted token and finds the Instagram account it can publish to."""
    business_id = "".join(ch for ch in (business_id or "") if ch.isdigit())
    token = access_token.strip()
    if not token:
        raise PostError("Paste an Instagram access token first.")
    ver = _graph_version()
    ig_host = get_ig_graph_host("graph.instagram.com")
    fb_host = get_ig_graph_host("graph.facebook.com")
    # Instagram Login token (graph.instagram.com)
    r = httpx.get(f"https://{ig_host}/{ver}/me",
                  params={"fields": "user_id,username,account_type", "access_token": token}, timeout=20)
    if r.status_code == 200 and r.json().get("user_id"):
        j = r.json()
        if j.get("account_type") == "PERSONAL":
            raise PostError("This is a personal Instagram account. Switch it to Creator or Business in the "
                            "Instagram app (Settings -> Account type) so it can publish Reels.")
        return _save_ig_credentials(token, str(j["user_id"]), j.get("username") or "Instagram", ig_host)
    # Facebook Login token -> Page -> linked Instagram business account
    r2 = httpx.get(f"https://{fb_host}/{ver}/me/accounts",
                   params={"fields": "name,instagram_business_account{id,username}", "access_token": token}, timeout=20)
    if r2.status_code == 200:
        for page in r2.json().get("data") or []:
            iba = page.get("instagram_business_account")
            if iba and iba.get("id"):
                return _save_fb_instagram(token, iba)
        # No Page link: an Instagram account added straight to the business portfolio.
        iba = _portfolio_instagram(token, business_id)
        if iba:
            return _save_fb_instagram(token, iba)
        if business_id:
            raise PostError(f"Portfolio {business_id} has no Instagram account this token can use. In Business "
                            "settings -> System users -> Assign assets, give the system user full control of the "
                            "Instagram account, then generate a new token." + _missing_note(token))
        raise PostError("This token works, but no Instagram account was found: none of its Facebook Pages has one "
                        "linked, and the business portfolio could not be read. Paste your Instagram account's ID "
                        "(Business settings -> Accounts -> Instagram accounts) in the box under the token and "
                        "press Connect again." + _missing_note(token))
    raise PostError(f"Instagram did not accept this token: {_err_text(r if r.status_code != 200 else r2)}")


def _persist_refreshed_token(ig: Dict[str, Any], new_token: str, new_ts: float) -> None:
    issued_iso = datetime.fromtimestamp(new_ts, tz=timezone.utc).isoformat(timespec="seconds")
    if ig.get("source") == "env" or ig.get("id") == "ig_env":
        update_dotenv_keys({"IG_ACCESS_TOKEN": new_token, "IG_TOKEN_ISSUED_AT": issued_iso})
        meta = _load_env_meta()
        meta.update({"token_at": new_ts, "user_id": ig.get("user_id") or meta.get("user_id"), "name": ig.get("name") or meta.get("name")})
        _save_env_meta(meta)
    else:
        _update_account(ig["id"], {"access_token": new_token, "token_at": new_ts})


def refresh_instagram_token(account_id: Optional[str] = None, min_age_days: float = 1.0) -> Dict[str, Any]:
    """Refreshes a long-lived Instagram Login token (valid after 24h and before 60d). Never returns the token."""
    ig = get_account("instagram", account_id) or {}
    if not ig.get("access_token"):
        raise PostError("Instagram is not connected.")
    host = get_ig_graph_host(ig.get("host"))
    if host != "graph.instagram.com":
        raise PostError("Auto-refresh is only supported for graph.instagram.com tokens; regenerate a Facebook Login token in Meta App Dashboard.")
    issued_ts = _parse_token_ts(ig.get("token_at"))
    if issued_ts is not None and (time.time() - issued_ts) < min_age_days * 86400:
        raise PostError("Instagram tokens must be at least 24 hours old before they can be refreshed.")
    r = httpx.get(
        f"https://{host}/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": ig["access_token"]},
        timeout=20,
    )
    if r.status_code != 200 or not r.json().get("access_token"):
        raise PostError(f"Could not refresh Instagram token: {_err_text(r)}")
    new_tok = r.json()["access_token"]
    now_ts = time.time()
    _persist_refreshed_token(ig, new_tok, now_ts)
    ig["access_token"] = new_tok
    ig["token_at"] = now_ts
    return token_health(ig) or {}


def exchange_instagram_short_lived_token(short_token: str, app_secret: Optional[str] = None) -> Dict[str, Any]:
    """Exchanges a 1-hour Instagram Login token for a 60-day long-lived token and stores it in .env."""
    tok = (short_token or "").strip()
    secret = (app_secret or os.getenv("META_APP_SECRET") or "").strip()
    if not tok:
        raise PostError("Provide a short-lived Instagram token.")
    if not secret:
        raise PostError("Set META_APP_SECRET in .env before exchanging a short-lived token.")
    ig_host = get_ig_graph_host("graph.instagram.com")
    r = httpx.get(
        f"https://{ig_host}/access_token",
        params={"grant_type": "ig_exchange_token", "client_secret": secret, "access_token": tok},
        timeout=20,
    )
    if r.status_code != 200 or not r.json().get("access_token"):
        raise PostError(f"Short-to-long token exchange failed: {_err_text(r)}")
    long_tok = r.json()["access_token"]
    ver = _graph_version()
    me = httpx.get(f"https://{ig_host}/{ver}/me",
                   params={"fields": "user_id,username,account_type", "access_token": long_tok}, timeout=20)
    if me.status_code != 200 or not me.json().get("user_id"):
        raise PostError(f"Token exchanged, but failed to read Instagram profile: {_err_text(me)}")
    j = me.json()
    now_ts = time.time()
    name = _save_ig_credentials(long_tok, str(j["user_id"]), j.get("username") or "Instagram", ig_host, now_ts)
    return {"connected": True, "name": name, "token_health": token_health(get_account("instagram"))}


def _instagram_account(account_id: Optional[str] = None) -> Dict[str, Any]:
    if account_id in (None, "ig_env"):
        env_ig = _env_instagram_account(resolve_if_missing=True)
        if env_ig:
            ig = env_ig
        else:
            ig = get_account("instagram", account_id) or {}
    else:
        ig = get_account("instagram", account_id) or {}
    if not ig.get("access_token") or not ig.get("user_id"):
        raise PostError("This Instagram account is not connected any more. Set IG_ACCESS_TOKEN in .env or connect it in Settings."
                        if account_id else "Instagram is not connected. Set IG_ACCESS_TOKEN in .env or connect it in Settings.")
    # Instagram Login tokens last 60 days; auto-refresh after IG_TOKEN_REFRESH_AFTER_DAYS (20d) before expiry.
    host = get_ig_graph_host(ig.get("host"))
    issued_ts = _parse_token_ts(ig.get("token_at"))
    if host == "graph.instagram.com" and issued_ts is not None:
        age = time.time() - issued_ts
        if IG_TOKEN_REFRESH_AFTER_DAYS * 86400 < age < IG_TOKEN_MAX_AGE_DAYS * 86400:
            try:
                r = httpx.get(f"https://{host}/refresh_access_token",
                              params={"grant_type": "ig_refresh_token", "access_token": ig["access_token"]}, timeout=20)
                if r.status_code == 200 and r.json().get("access_token"):
                    ig["access_token"] = r.json()["access_token"]
                    now_ts = time.time()
                    ig["token_at"] = now_ts
                    _persist_refreshed_token(ig, ig["access_token"], now_ts)
            except Exception as e:
                logger.warning(f"Instagram token refresh failed: {redact_secrets(str(e))}")
    return ig


def get_content_publishing_limit(account_id: Optional[str] = None) -> Dict[str, Any]:
    """Queries official /{ig-user-id}/content_publishing_limit endpoint for API quota usage."""
    ig = _instagram_account(account_id)
    host, token, uid = get_ig_graph_host(ig.get("host")), ig["access_token"], ig["user_id"]
    base = f"https://{host}/{_graph_version()}"
    r = httpx.get(
        f"{base}/{uid}/content_publishing_limit",
        params={"fields": "quota_usage,config", "access_token": token},
        timeout=20,
    )
    if r.status_code != 200:
        raise PostError(f"Could not read content_publishing_limit: {_err_text(r)}")
    items = r.json().get("data") or []
    first = items[0] if items else {}
    cfg = first.get("config") or {}
    used = int(first.get("quota_usage") or 0)
    total = int(cfg.get("quota_total") or 25)
    return {
        "quota_usage": used,
        "quota_total": total,
        "quota_remaining": max(0, total - used),
        "quota_duration": int(cfg.get("quota_duration") or 86400),
    }


def check_media_container_status(container_id: str, account_id: Optional[str] = None) -> Dict[str, Any]:
    """Queries /{container_id}?fields=status_code,status on the Instagram Graph API."""
    ig = _instagram_account(account_id)
    host, token = get_ig_graph_host(ig.get("host")), ig["access_token"]
    base = f"https://{host}/{_graph_version()}"
    r = httpx.get(f"{base}/{container_id}", params={"fields": "status_code,status", "access_token": token}, timeout=20)
    if r.status_code != 200:
        raise PostError(f"Could not check container status: {_err_text(r)}")
    j = r.json() or {}
    return {"container_id": container_id, "status_code": j.get("status_code"), "status": j.get("status")}


def post_instagram(mp4: Path, caption: str, wait_sec: int = 600, account_id: Optional[str] = None) -> Dict[str, Any]:
    ig = _instagram_account(account_id)
    host, token, uid = get_ig_graph_host(ig.get("host")), ig["access_token"], ig["user_id"]
    ver = _graph_version()
    base = f"https://{host}/{ver}"
    with httpx.Client(timeout=httpx.Timeout(60, read=600, write=600)) as cl:
        r = cl.post(f"{base}/{uid}/media", data={"media_type": "REELS", "upload_type": "resumable",
                                                 "caption": caption[:2200], "share_to_feed": "true",
                                                 "access_token": token})
        if r.status_code != 200 or not r.json().get("id"):
            raise PostError(f"Instagram would not start the Reel: {_err_text(r)}")
        container = r.json()["id"]
        upload_uri = r.json().get("uri") or f"https://rupload.facebook.com/ig-api-upload/{ver}/{container}"
        parsed_up = urlparse(upload_uri)
        if parsed_up.scheme != "https" or (parsed_up.hostname or "").lower() not in (ALLOWED_IG_GRAPH_HOSTS | {"rupload.facebook.com"}):
            raise PostError("Instagram returned an unexpected upload URL host.")
        size = mp4.stat().st_size
        up = cl.post(upload_uri, content=_chunks(mp4),
                     headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
                              "Content-Length": str(size), "Content-Type": "application/octet-stream"})
        if up.status_code != 200:
            raise PostError(f"Instagram upload failed: {_err_text(up)}")
        # Instagram processes the video before it can be published.
        deadline = time.time() + wait_sec
        final_status = "IN_PROGRESS"
        while True:
            s = cl.get(f"{base}/{container}", params={"fields": "status_code,status", "access_token": token})
            sj = s.json() if s.status_code == 200 else {}
            code = sj.get("status_code")
            if code in ("FINISHED", "PUBLISHED"):
                final_status = code
                break
            if code in ("ERROR", "EXPIRED"):
                raise PostError(f"Instagram could not process the video: {redact_secrets(str(sj.get('status') or code))}")
            if time.time() > deadline:
                raise PostError("Instagram was still processing the video after 10 minutes. It will be retried.")
            time.sleep(8)
        p = cl.post(f"{base}/{uid}/media_publish", data={"creation_id": container, "access_token": token})
        if p.status_code != 200 or not p.json().get("id"):
            err = p.json().get("error") if isinstance(p.json(), dict) else {}
            if isinstance(err, dict) and (err.get("code") == 9 or err.get("error_subcode") == 2207042):
                raise PostError("Instagram Content Publishing API daily limit reached (code 9 / 2207042). Try again later.")
            raise PostError(f"Instagram would not publish the Reel: {_err_text(p)}")
        media_id = p.json()["id"]
        # Check container/media publishing status after media_publish
        try:
            cs = cl.get(f"{base}/{container}", params={"fields": "status_code,status", "access_token": token})
            if cs.status_code == 200 and cs.json().get("status_code"):
                final_status = cs.json()["status_code"]
        except Exception:
            pass
        link = None
        try:
            q = cl.get(f"{base}/{media_id}", params={"fields": "permalink,timestamp", "access_token": token})
            link = q.json().get("permalink")
        except Exception:
            pass
    return {
        "url": link or f"https://www.instagram.com/{ig.get('name') or ''}",
        "post_id": media_id,
        "container_id": container,
        "publish_status": final_status,
        "note": None,
    }
