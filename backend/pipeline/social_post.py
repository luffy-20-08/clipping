"""
Posting finished clips to YouTube Shorts and Instagram Reels.

Accounts live in storage/social_accounts.json (local only; never sent to the frontend).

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
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from core.config import PORT, STORAGE_DIR

logger = logging.getLogger("autoshorts.social_post")

ACCOUNTS_FILE = STORAGE_DIR / "social_accounts.json"
PLATFORMS = ("youtube", "instagram")
GRAPH_VERSION = "v27.0"  # current in the user's Meta app dashboard (Nov 2026)
# readonly = channel/video stats on the Insights page; yt-analytics.readonly = watch time there
YT_SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
             "https://www.googleapis.com/auth/yt-analytics.readonly")
_lock = threading.Lock()
_oauth_states: Dict[str, Any] = {}  # state -> (started, account id to reconnect or None)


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


def _load() -> Dict[str, Any]:
    try:
        return _migrate(json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8")))
    except Exception:
        return _migrate({})


def _save(data: Dict[str, Any]) -> None:
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ACCOUNTS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_migrate(data), indent=2), encoding="utf-8")
    tmp.replace(ACCOUNTS_FILE)


def _clear_insights() -> None:
    try:
        from pipeline.social_insights import clear_cache
        clear_cache()
    except Exception:
        pass


def list_accounts(platform: Optional[str] = None) -> List[Dict[str, Any]]:
    """Raw account records (with tokens: backend use only)."""
    return [a for a in _load()["accounts"] if platform is None or a.get("platform") == platform]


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


def remove_account(account_id: str) -> bool:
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
    return {"id": a["id"], "platform": a.get("platform"), "name": a.get("name"), "connected_at": a.get("connected_at")}


def accounts_status() -> Dict[str, Any]:
    """What the frontend may see: connected accounts per platform, channel / username. No secrets."""
    data = _load()
    client = data.get("youtube_client") or {}
    yts = [a for a in data["accounts"] if a.get("platform") == "youtube" and a.get("refresh_token")]
    igs = [a for a in data["accounts"] if a.get("platform") == "instagram" and a.get("access_token") and a.get("user_id")]
    return {
        "youtube": {"connected": bool(yts), "has_client": bool(client.get("client_id") and client.get("client_secret")),
                    "name": yts[0].get("name") if yts else None, "connected_at": yts[0].get("connected_at") if yts else None,
                    "redirect_uri": youtube_redirect_uri(), "accounts": [_public(a) for a in yts]},
        "instagram": {"connected": bool(igs), "name": igs[0].get("name") if igs else None,
                      "connected_at": igs[0].get("connected_at") if igs else None,
                      "accounts": [_public(a) for a in igs]},
    }


def disconnect(platform: str) -> None:
    """Removes every account of this platform (the YouTube OAuth client stays, so reconnecting is one click)."""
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
            return str(e.get("message") or e.get("error_user_msg") or e)[:300]
        return str(j.get("error_description") or e or j)[:300]
    except Exception:
        return r.text[:300]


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
        raise PostError("This YouTube channel is not connected any more. Open Posting and connect it again."
                        if account_id else "YouTube is not connected. Open Posting and press Connect YouTube.")
    if yt.get("access_token") and float(yt.get("expires_at") or 0) > time.time():
        return yt["access_token"]
    client = _youtube_client()
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": client.get("client_id"), "client_secret": client.get("client_secret"),
        "refresh_token": yt["refresh_token"], "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        raise PostError(f"YouTube sign-in for {yt.get('name') or 'this channel'} expired ({_err_text(r)}). "
                        "Open Posting and press Reconnect next to it.")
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
def _save_fb_instagram(token: str, iba: Dict[str, Any]) -> str:
    _upsert_account("instagram", {"user_id": str(iba["id"])},
                    {"access_token": token, "user_id": str(iba["id"]), "name": iba.get("username") or "Instagram",
                     "host": "graph.facebook.com", "token_at": time.time(),
                     "connected_at": datetime.now().isoformat(timespec="seconds")})
    return iba.get("username") or "Instagram"


def _granted_permissions(token: str) -> List[str]:
    try:
        r = httpx.get(f"https://graph.facebook.com/{GRAPH_VERSION}/me/permissions",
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
    fb = f"https://graph.facebook.com/{GRAPH_VERSION}"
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
    # Instagram Login token (graph.instagram.com)
    r = httpx.get(f"https://graph.instagram.com/{GRAPH_VERSION}/me",
                  params={"fields": "user_id,username,account_type", "access_token": token}, timeout=20)
    if r.status_code == 200 and r.json().get("user_id"):
        j = r.json()
        if j.get("account_type") == "PERSONAL":
            raise PostError("This is a personal Instagram account. Switch it to Creator or Business in the "
                            "Instagram app (Settings -> Account type) so it can publish Reels.")
        _upsert_account("instagram", {"user_id": str(j["user_id"])},
                        {"access_token": token, "user_id": str(j["user_id"]), "name": j.get("username") or "Instagram",
                         "host": "graph.instagram.com", "token_at": time.time(),
                         "connected_at": datetime.now().isoformat(timespec="seconds")})
        return j.get("username") or "Instagram"
    # Facebook Login token -> Page -> linked Instagram business account
    r2 = httpx.get(f"https://graph.facebook.com/{GRAPH_VERSION}/me/accounts",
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


def _instagram_account(account_id: Optional[str] = None) -> Dict[str, Any]:
    ig = get_account("instagram", account_id) or {}
    if not ig.get("access_token") or not ig.get("user_id"):
        raise PostError("This Instagram account is not connected any more. Open Posting and paste its token again."
                        if account_id else "Instagram is not connected. Open Posting and paste your Instagram token.")
    # Instagram Login tokens last 60 days; refresh after 20 so they never run out while posting.
    if ig.get("host") == "graph.instagram.com" and time.time() - float(ig.get("token_at") or 0) > 20 * 86400:
        try:
            r = httpx.get("https://graph.instagram.com/refresh_access_token",
                          params={"grant_type": "ig_refresh_token", "access_token": ig["access_token"]}, timeout=20)
            if r.status_code == 200 and r.json().get("access_token"):
                ig["access_token"] = r.json()["access_token"]
                _update_account(ig["id"], {"access_token": ig["access_token"], "token_at": time.time()})
        except Exception as e:
            logger.warning(f"Instagram token refresh failed: {e}")
    return ig


def post_instagram(mp4: Path, caption: str, wait_sec: int = 600, account_id: Optional[str] = None) -> Dict[str, Any]:
    ig = _instagram_account(account_id)
    host, token, uid = ig.get("host") or "graph.instagram.com", ig["access_token"], ig["user_id"]
    base = f"https://{host}/{GRAPH_VERSION}"
    with httpx.Client(timeout=httpx.Timeout(60, read=600, write=600)) as cl:
        r = cl.post(f"{base}/{uid}/media", data={"media_type": "REELS", "upload_type": "resumable",
                                                 "caption": caption[:2200], "share_to_feed": "true",
                                                 "access_token": token})
        if r.status_code != 200 or not r.json().get("id"):
            raise PostError(f"Instagram would not start the Reel: {_err_text(r)}")
        container = r.json()["id"]
        upload_uri = r.json().get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container}"
        size = mp4.stat().st_size
        up = cl.post(upload_uri, content=_chunks(mp4),
                     headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
                              "Content-Length": str(size), "Content-Type": "application/octet-stream"})
        if up.status_code != 200:
            raise PostError(f"Instagram upload failed: {_err_text(up)}")
        # Instagram processes the video before it can be published.
        deadline = time.time() + wait_sec
        while True:
            s = cl.get(f"{base}/{container}", params={"fields": "status_code,status", "access_token": token})
            code = (s.json() or {}).get("status_code") if s.status_code == 200 else None
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise PostError(f"Instagram could not process the video: {(s.json() or {}).get('status') or code}")
            if time.time() > deadline:
                raise PostError("Instagram was still processing the video after 10 minutes. It will be retried.")
            time.sleep(8)
        p = cl.post(f"{base}/{uid}/media_publish", data={"creation_id": container, "access_token": token})
        if p.status_code != 200 or not p.json().get("id"):
            raise PostError(f"Instagram would not publish the Reel: {_err_text(p)}")
        media_id = p.json()["id"]
        link = None
        try:
            q = cl.get(f"{base}/{media_id}", params={"fields": "permalink", "access_token": token})
            link = q.json().get("permalink")
        except Exception:
            pass
    return {"url": link or f"https://www.instagram.com/{ig.get('name') or ''}", "post_id": media_id, "note": None}
