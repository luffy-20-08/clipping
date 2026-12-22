"""
Clipping campaigns: brands pay clippers per 1,000 views for posting short clips of their content.

Live campaign lists come from the public pages of two marketplaces (no login, no API key):
  - Content Rewards (Whop's clipping marketplace): https://contentrewards.com/discover. The page is
    a Next.js app; its campaigns are in the server-rendered flight data (self.__next_f), as objects
    with ratePer1kLabel / availableBudgetRaw / platforms / description. A campaign page
    (/c/campaigns/<id>) adds per-platform payouts (min / max payout per clip).
  - Vyro: https://vyro.com/campaigns. The flight data holds {"initialPage": {"data": [...]}} with
    structured requirements: hashtags, FTC disclosure hashtags, subtitles required, min views per
    clip, platforms, languages and source media links. The page ignores ?page=N (always the first
    12), so later pages come from the JSON its own "load more" uses: /api/campaigns?sort=newest&page=N.
  - ClipKontrast (Indian GTA / gaming creators, pays in rupees over UPI): a public JSON API.
    /api/earn/public/overview lists the campaigns with a rules list, required tag, rate, budget and
    status (open / soon / ended); /api/earn/public/campaigns/<id> adds the full brief and the
    creator's streams with timestamped moments to clip (`streams`), which the dashboard can put in
    the Clip-worthy moments box.
Other sites (Clipping.net sits behind Vercel's bot checkpoint and ClipAffiliates refuses scripts;
Elev8or, Discord campaigns...) work by pasting a campaign link and/or its rules text ("Add from link").

Rules: every campaign gets a `rules` dict built from its structured fields plus what parse_rules
reads from its description and any rules text the user pasted. The user can change every rule on
the Campaigns page (`user_rules` wins). When a job is started with campaign_id, the rules are
applied: the clip length range is kept inside the campaign's, a watermark is left off when the
campaign forbids one, each clip's sidecar gets a `campaign` block with a checklist, and the post
queue adds the required hashtags / @mentions and only posts to the platforms the campaign pays on.

Saved campaigns live in storage/campaigns.json. Fetched lists are cached for CACHE_SEC.
"""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx

from core.config import STORAGE_DIR

logger = logging.getLogger("hookline.campaigns")

CAMPAIGNS_FILE = STORAGE_DIR / "campaigns.json"
CACHE_SEC = 600
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")

SOURCES: List[Dict[str, Any]] = [
    {"id": "contentrewards", "name": "Content Rewards", "by": "Whop", "url": "https://contentrewards.com/discover",
     "live": True, "about": "The biggest clipping marketplace. Join a campaign there, post, then submit your post link."},
    {"id": "vyro", "name": "Vyro", "url": "https://vyro.com/campaigns", "live": True,
     "about": "Clipping campaigns with exact hashtag and disclosure rules. Weekly payouts."},
    {"id": "clipkontrast", "name": "ClipKontrast", "url": "https://clipkontrast.com/earn", "live": True,
     "about": "GTA 6 and gaming creators from India. Pays in rupees over UPI; lists stream moments to clip."},
    {"id": "clippingnet", "name": "Clipping.net", "url": "https://clipping.net", "live": False,
     "about": "Blocks automated reading (Vercel bot check). Open a campaign there and paste its link and rules here."},
    {"id": "clipaffiliates", "name": "ClipAffiliates", "url": "https://www.clipaffiliates.com", "live": False,
     "about": "Blocks automated reading. Open a campaign there and paste its link and rules here."},
    {"id": "elev8or", "name": "Elev8or", "url": "https://www.elev8or.io", "live": False,
     "about": "Pay-per-view campaigns. Paste a campaign link and its rules here."},
]
SOURCE_NAMES = {s["id"]: s["name"] for s in SOURCES}
POSTABLE = ("youtube", "instagram")  # platforms this app can post to

_lock = threading.Lock()
_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_job_campaigns: Dict[str, Dict[str, Any]] = {}


# ------------------------------------------------------------------------------
# Fetching
# ------------------------------------------------------------------------------
def _http_get_text(url: str) -> Tuple[int, str]:
    """GET returning (status, body). Tests replace this function."""
    r = httpx.get(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"},
                  timeout=25, follow_redirects=True)
    return r.status_code, r.text


def _flight(page: str) -> str:
    """The React server-component data a Next.js page streams in self.__next_f.push([1, "..."])."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', page, re.S)
    out = []
    for c in chunks:
        try:
            out.append(json.loads('"' + c + '"'))
        except ValueError:
            continue
    return "".join(out)


def _objects_with(s: str, key: str, max_back: int = 40) -> List[Dict[str, Any]]:
    """Every JSON object in `s` that has `key` as a top-level field. For each occurrence of the key,
    walks back over '{' positions until one decodes into a dict holding it."""
    dec = json.JSONDecoder()
    out, seen_end = [], -1
    needle = f'"{key}":'
    pos = s.find(needle)
    while pos != -1:
        if pos > seen_end:
            start, tries = pos, 0
            while tries < max_back:
                start = s.rfind("{", 0, start)
                if start < 0:
                    break
                tries += 1
                try:
                    obj, end = dec.raw_decode(s, start)
                except ValueError:
                    continue
                if isinstance(obj, dict) and key in obj and end > pos:
                    out.append(obj)
                    seen_end = end
                    break
        pos = s.find(needle, pos + 1)
    return out


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _money_label(v: Any) -> Optional[float]:
    """"$$1.50" / "$1K" (flight data doubles the $) -> 1.5 / 1000."""
    m = re.search(r"([\d.]+)\s*([KkMm]?)", str(v or ""))
    if not m:
        return None
    n = float(m.group(1))
    return n * (1000 if m.group(2).lower() == "k" else 1_000_000 if m.group(2).lower() == "m" else 1)


def _clean_platforms(ps: Any) -> List[str]:
    alias = {"x": "x", "twitter": "x", "yt": "youtube", "youtube_shorts": "youtube", "ig": "instagram"}
    out = []
    for p in ps or []:
        p = alias.get(str(p).lower(), str(p).lower())
        if p and p not in out:
            out.append(p)
    return out


def parse_contentrewards_list(page: str) -> List[Dict[str, Any]]:
    s = _flight(page)
    out: Dict[str, Dict[str, Any]] = {}
    for o in _objects_with(s, "ratePer1kLabel"):
        cid = str(o.get("id") or "")
        if not cid or cid in out:
            continue
        total, spent = _num(o.get("budgetTotalRaw")), _num(o.get("budgetSpentRaw"))
        left = _num(o.get("availableBudgetRaw"))
        out[cid] = {
            "id": f"contentrewards:{cid}", "source": "contentrewards", "source_name": SOURCE_NAMES["contentrewards"],
            "source_id": cid, "title": str(o.get("title") or "Campaign").strip(), "brand": o.get("brand"),
            "avatar": o.get("avatar"), "thumbnail": o.get("thumbnail"), "category": o.get("category"),
            "description": str(o.get("description") or "").strip(), "platforms": _clean_platforms(o.get("platforms")),
            "payout_type": o.get("type") or "cpm", "rate_per_1k": _money_label(o.get("ratePer1kLabel")),
            "budget_total": total, "budget_spent": spent,
            "budget_left": left if left is not None else (total - spent if total is not None and spent is not None else None),
            "progress": _num(o.get("progressPercentage")), "creators": o.get("creatorCountRaw"),
            "max_payout": (_num(o.get("maxPayoutCents")) or 0) / 100 or None,
            "requires_application": bool(o.get("requiresApplication")), "verified": bool(o.get("isVerified")),
            "url": f"https://contentrewards.com/c/campaigns/{cid}",
            "launched_at": datetime.fromtimestamp(o["launchedAtMs"] / 1000).isoformat(timespec="seconds")
            if isinstance(o.get("launchedAtMs"), (int, float)) else None,
            "structured": {},
        }
    return list(out.values())


def parse_contentrewards_detail(page: str, cid: str) -> Dict[str, Any]:
    """Per-platform payouts, content types and the full description from a campaign page."""
    s = _flight(page)
    extra: Dict[str, Any] = {}
    for o in _objects_with(s, "payouts"):
        if str(o.get("id") or "") not in ("", cid) or not isinstance(o.get("payouts"), list):
            continue
        pays = [{"platform": p.get("platform"), "rate_per_1k": (_num(p.get("rateCents")) or 0) / 100 or None,
                 "min_payout": (_num(p.get("minPayoutCents")) or 0) / 100 or None,
                 "max_payout": (_num(p.get("maxPayoutCents")) or 0) / 100 or None} for p in o["payouts"]]
        extra["payouts"] = pays
        mins = [p["min_payout"] for p in pays if p["min_payout"]]
        if mins:
            extra.setdefault("structured", {})["min_payout"] = min(mins)
        if o.get("referenceMaterials"):
            extra.setdefault("structured", {})["source_links"] = [
                str(r.get("url") or r) for r in o["referenceMaterials"] if (isinstance(r, dict) and r.get("url")) or isinstance(r, str)]
        if o.get("status"):
            extra["status"] = o["status"]
        break
    for o in _objects_with(s, "contentTypes"):
        if isinstance(o.get("contentTypes"), list):
            extra["content_types"] = [str(t.get("name") or t.get("id")) for t in o["contentTypes"] if isinstance(t, dict)]
            break
    for o in _objects_with(s, "description"):
        if str(o.get("id") or "") == cid and len(str(o.get("description") or "")) > 20:
            extra["description"] = str(o["description"]).strip()
            break
    m = re.search(r'"signedOutJoin":\{[^{}]*?"href":"([^"]+)"', s)
    if m:
        extra["join_url"] = m.group(1)
    return extra


def parse_vyro_list(page: str) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """(campaigns, next page number or None) from the campaigns page or its JSON list"""
    if page.lstrip().startswith("{"):
        lists = [json.loads(page)]
    else:
        lists = [o.get("initialPage") or {} for o in _objects_with(_flight(page), "initialPage")]
    out, nxt = [], None
    for ip in lists:
        nxt = (((ip.get("meta") or {}).get("page")) or {}).get("next")
        for c in ip.get("data") or []:
            req = c.get("requirements") or {}
            text = req.get("text") or {}
            budget = c.get("budget") or {}
            pm = c.get("payoutModel") or {}
            slug = c.get("slug") or c.get("id")
            rate = _num(c.get("headlineRate")) or _num(pm.get("payRate"))
            out.append({
                "id": f"vyro:{c.get('id')}", "source": "vyro", "source_name": SOURCE_NAMES["vyro"],
                "source_id": str(c.get("id")), "title": str(c.get("name") or "Campaign").strip(),
                "brand": (c.get("workspace") or {}).get("name"), "avatar": (c.get("workspace") or {}).get("image"),
                "thumbnail": None, "category": c.get("type"), "description": "",
                "platforms": _clean_platforms((c.get("targeting") or {}).get("platforms")),
                "payout_type": str(pm.get("model") or "cpm").lower(), "rate_per_1k": rate,
                "budget_total": _num(budget.get("value")), "budget_spent": _num(budget.get("spent")),
                "budget_left": _num(budget.get("remaining")),
                "progress": round(100 * _num(budget.get("spent")) / _num(budget.get("value")), 2)
                if _num(budget.get("value")) and _num(budget.get("spent")) is not None else None,
                "creators": None, "max_payout": None, "requires_application": bool(c.get("isLocked")),
                "verified": c.get("serviceModel") == "enterprise",
                "url": f"https://vyro.com/campaigns/{slug}", "launched_at": c.get("startDate"),
                "ends_at": c.get("endDate"),
                "structured": {
                    "hashtags": [h for h in text.get("hashtags") or [] if h],
                    "disclosure_tags": [h for h in text.get("ftcDisclosureHashtags") or [] if h],
                    "subtitles_required": (req.get("subtitles") or {}).get("required"),
                    "min_views": req.get("minViewsPerClip"),
                    "languages": (c.get("targeting") or {}).get("languages") or [],
                    "source_links": [str(m.get("url")) for m in (c.get("media") or {}).get("links") or [] if m.get("url")],
                    "logo_links": [str(u) for u in (req.get("logo") or {}).get("urls") or []],
                    "audio_links": [str(a.get("url") if isinstance(a, dict) else a) for a in (req.get("audio") or {}).get("links") or []],
                    "formats": [f.get("type") for f in req.get("formats") or [] if f.get("type")],
                    "fresh_account": bool((req.get("socialAccount") or {}).get("requireFreshProfile")),
                    "collab_allowed": (req.get("collaboration") or {}).get("allowCollabAndTagging"),
                },
            })
    return out, (int(nxt) if isinstance(nxt, (int, float)) or str(nxt or "").isdigit() else None)


def _fetch_contentrewards() -> List[Dict[str, Any]]:
    st, page = _http_get_text("https://contentrewards.com/discover")
    if st != 200:
        raise RuntimeError(f"Content Rewards answered HTTP {st}")
    found = parse_contentrewards_list(page)
    if not found:
        raise RuntimeError("Content Rewards changed its page; no campaigns could be read from it")
    return found


def _fetch_vyro() -> List[Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    url, pages = "https://vyro.com/campaigns", 0
    while url and pages < 5:
        try:
            st, page = _http_get_text(url)
            if st != 200:
                raise RuntimeError(f"Vyro answered HTTP {st}")
            got, nxt = parse_vyro_list(page)
        except Exception as e:
            if not found:
                raise
            logger.warning(f"Vyro: kept {len(found)} campaigns, the next page failed: {e}")
            break
        new = [c for c in got if c["id"] not in found]
        found.update((c["id"], c) for c in new)
        pages += 1
        # a page with nothing new means the site is repeating itself
        url = f"https://vyro.com/api/campaigns?sort=newest&page={nxt}" if nxt and new else None
    if not found:
        raise RuntimeError("Vyro changed its page; no campaigns could be read from it")
    return list(found.values())


CK_BASE = "https://clipkontrast.com"


def _ck_tags(tag: str) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for t in re.split(r"[\s,]+", tag or ""):
        if re.fullmatch(r"@[\w.]{2,30}", t):
            out.setdefault("mentions", []).append(t)
        elif re.fullmatch(r"#\w{2,40}", t):
            out.setdefault("hashtags", []).append(t)
    return out


def _ck_streams(c: Dict[str, Any]) -> List[Dict[str, Any]]:
    streams = []
    for st in c.get("streams") or c.get("moments") or []:
        if not isinstance(st, dict) or not st.get("url"):
            continue
        ms = [{"t": m.get("t"), "end": m.get("end"), "label": str(m.get("label") or "").strip()}
              for m in st.get("moments") or [] if isinstance(m, dict) and isinstance(m.get("t"), (int, float))]
        streams.append({"name": st.get("name") or st.get("title") or "Stream", "url": st["url"],
                        "moments": sorted(ms, key=lambda m: m["t"])})
    return streams


def parse_clipkontrast(c: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One ClipKontrast campaign (overview list item or the full campaign) -> our campaign record.
    Ended campaigns are skipped."""
    state = str(c.get("state") or c.get("status") or "").lower()
    if not c.get("id") or state in ("ended", "closed", "full"):
        return None
    rules = [str(r).strip() for r in c.get("rules") or [] if str(r).strip()]
    text = "\n\n".join(x for x in (c.get("tagline"), c.get("brief"),
                                    ("Rules:\n" + "\n".join(f"- {r}" for r in rules)) if rules else "",
                                    c.get("notice")) if x)
    total, paid = _num(c.get("budget")), _num(c.get("committed")) or _num(c.get("paid"))
    cover = str(c.get("cover") or "")
    streams = _ck_streams(c)
    structured: Dict[str, Any] = {**_ck_tags(str(c.get("required_tag") or "")), "notes": rules,
                                  "min_views": c.get("min_views") or None}
    if streams:
        structured["source_links"] = [st["url"] for st in streams]
    elif c.get("creator_url"):
        structured["source_links"] = [c["creator_url"]]
    return {
        "id": f"clipkontrast:{c['id']}", "source": "clipkontrast", "source_name": SOURCE_NAMES["clipkontrast"],
        "source_id": str(c["id"]), "title": str(c.get("title") or "Campaign").strip(), "brand": c.get("creator_name"),
        "avatar": None, "thumbnail": (CK_BASE + cover) if cover.startswith("/") else (cover or None),
        "category": c.get("category"), "description": text, "platforms": _clean_platforms(c.get("platforms")),
        "payout_type": "cpm", "currency": "INR", "rate_per_1k": _num(c.get("rate_per_1k")),
        "budget_total": total, "budget_spent": paid, "budget_left": _num(c.get("remaining")),
        "progress": _num(c.get("used_pct")), "creators": c.get("clippers"),
        "max_payout": _num(c.get("max_per_clip")) or None, "requires_application": bool(c.get("premium")),
        "verified": True, "status": "soon" if state == "soon" else "open",
        "url": f"{CK_BASE}/earn#c={c.get('slug') or c['id']}",
        "launched_at": datetime.fromtimestamp(c["starts_at"]).isoformat(timespec="seconds")
        if isinstance(c.get("starts_at"), (int, float)) else None,
        "ends_at": datetime.fromtimestamp(c["ends_at"]).isoformat(timespec="seconds")
        if isinstance(c.get("ends_at"), (int, float)) else None,
        "tier_rates": c.get("tier_rates") or None, "streams": streams, "structured": structured,
    }


def _fetch_clipkontrast() -> List[Dict[str, Any]]:
    st, body = _http_get_text(f"{CK_BASE}/api/earn/public/overview")
    if st != 200:
        raise RuntimeError(f"ClipKontrast answered HTTP {st}")
    try:
        data = json.loads(body)
    except ValueError:
        raise RuntimeError("ClipKontrast changed its API; the campaign list could not be read")
    return [x for x in (parse_clipkontrast(c) for c in data.get("campaigns") or []) if x]


def _clipkontrast_detail(c: Dict[str, Any]) -> Dict[str, Any]:
    st, body = _http_get_text(f"{CK_BASE}/api/earn/public/campaigns/{c['source_id']}")
    if st != 200:
        return {}
    full = parse_clipkontrast(json.loads(body))
    return {k: full[k] for k in ("description", "streams", "structured", "budget_left", "status")} if full else {}


FETCHERS = {"contentrewards": _fetch_contentrewards, "vyro": _fetch_vyro, "clipkontrast": _fetch_clipkontrast}


def browse(force: bool = False) -> Dict[str, Any]:
    """Live campaigns from every source that has a public list, cached for CACHE_SEC."""
    with _lock:
        cached = _cache.get("browse")
        if cached and not force and time.time() - cached[0] < CACHE_SEC:
            return {**cached[1], "cached": True}

    def run(item):
        sid, fn = item
        try:
            return sid, fn(), None
        except httpx.HTTPError as e:
            return sid, [], f"Could not reach {SOURCE_NAMES[sid]}: {e}. Check the internet connection and press Refresh."
        except Exception as e:
            logger.warning(f"Campaigns from {sid} failed: {e}")
            return sid, [], str(e)[:200]

    with ThreadPoolExecutor(max_workers=len(FETCHERS)) as ex:
        results = list(ex.map(run, FETCHERS.items()))
    saved = _load()["saved"]
    campaigns, sources = [], []
    for s in SOURCES:
        res = next((r for r in results if r[0] == s["id"]), None)
        entry = {**s, "count": len(res[1]) if res else None, "error": res[2] if res else None}
        sources.append(entry)
        for c in res[1] if res else []:
            c["rules"] = build_rules(c)
            c["saved"] = c["id"] in saved
            campaigns.append(c)
    campaigns.sort(key=lambda c: (c.get("status") == "soon", -(c.get("rate_per_1k") or 0), -(c.get("budget_left") or 0)))
    data = {"campaigns": campaigns, "sources": sources, "updated_at": datetime.now().isoformat(timespec="seconds"),
            "cache_sec": CACHE_SEC}
    with _lock:
        _cache["browse"] = (time.time(), data)
    return {**data, "cached": False}


def _find_browsed(cid: str) -> Optional[Dict[str, Any]]:
    cached = _cache.get("browse")
    for c in (cached[1]["campaigns"] if cached else []):
        if c["id"] == cid:
            return dict(c)
    return None


def details(cid: str) -> Optional[Dict[str, Any]]:
    """A campaign with everything known: saved copy or the browsed one, plus its own page's extras."""
    c = get(cid) or _find_browsed(cid)
    if c is None:
        browse()
        c = _find_browsed(cid)
    if c is None:
        return None
    if c.get("source") == "contentrewards" and not c.get("payouts"):
        try:
            st, page = _http_get_text(c["url"])
            if st == 200:
                extra = parse_contentrewards_detail(page, c["source_id"])
                structured = {**(c.get("structured") or {}), **(extra.pop("structured", None) or {})}
                c.update(extra)
                c["structured"] = structured
        except Exception as e:
            logger.info(f"Campaign page {c['url']} could not be read: {e}")
    if c.get("source") == "clipkontrast":
        try:
            c.update(_clipkontrast_detail(c))
        except Exception as e:
            logger.info(f"ClipKontrast campaign {c.get('source_id')} could not be read: {e}")
    c["rules"] = build_rules(c)
    if cid in _load()["saved"]:
        c["saved"] = True
        with _lock:
            data = _load()
            if cid in data["saved"]:
                keep = {k: data["saved"][cid].get(k) for k in ("user_rules", "rules_text", "saved_at", "notes")}
                data["saved"][cid] = {**c, **{k: v for k, v in keep.items() if v is not None}}
                _save(data)
    return c


# ------------------------------------------------------------------------------
# Rules
# ------------------------------------------------------------------------------
_RULE_WORDS = re.compile(r"\b(must|required?|only|don'?t|do not|never|not allowed|no\s+\w+|make sure|need(?:s|ed)?|"
                         r"avoid|include|tag|credit|mention|link in bio|banned|prohibited|at least|minimum|maximum|"
                         r"under|original|watermark|caption|subtitle|hashtag|discord|reupload|repost|niche)\b", re.I)
_URL = re.compile(r"https?://[^\s\"'<>)\]]+", re.I)
_SOURCE_HOSTS = re.compile(r"(youtube\.com|youtu\.be|twitch\.tv|kick\.com|drive\.google|dropbox|f\.io|frame\.io|"
                           r"mega\.nz|wetransfer|tiktok\.com|instagram\.com|x\.com|twitter\.com)", re.I)


def _secs(n: str, unit: str) -> float:
    return float(n) * (60 if unit.lower().startswith("m") else 1)


def parse_rules(text: str) -> Dict[str, Any]:
    """Rules read from free text (a campaign description or pasted brief). Only what is clearly said."""
    t = htmllib.unescape(text or "")
    low = t.lower()
    r: Dict[str, Any] = {}
    unit = r"(s|sec|secs|second|seconds|m|min|mins|minute|minutes)\b"
    m = re.search(r"(\d{1,3})\s*(?:-|–|to)\s*(\d{1,3})\s*" + unit, t, re.I)
    if m:
        a, b = _secs(m.group(1), m.group(3)), _secs(m.group(2), m.group(3))
        if 3 <= a < b <= 600:
            r["min_sec"], r["max_sec"] = a, b
    if "min_sec" not in r:
        m = re.search(r"(?:at least|minimum(?: of)?|min\.?|longer than|over|no shorter than)\s*(\d{1,3})\s*" + unit, t, re.I)
        if m and 3 <= _secs(m.group(1), m.group(2)) <= 600:
            r["min_sec"] = _secs(m.group(1), m.group(2))
        m = re.search(r"(?:under|max(?:imum)?(?: of)?\.?|no longer than|shorter than|less than|up to|at most)\s*(\d{1,3})\s*"
                      + unit, t, re.I)
        if m and 3 <= _secs(m.group(1), m.group(2)) <= 600:
            r["max_sec"] = _secs(m.group(1), m.group(2))
    if r.get("min_sec") and r.get("max_sec") and r["min_sec"] >= r["max_sec"]:
        r.pop("min_sec")
    tags = []
    for h in re.findall(r"(?<![\w&/])#([A-Za-z][A-Za-z0-9_]{1,39})", t):
        if f"#{h}" not in tags:
            tags.append(f"#{h}")
    if tags:
        r["hashtags"] = tags
    ments = []
    for h in re.findall(r"(?<![\w.@/])@([A-Za-z0-9_][A-Za-z0-9_.]{1,29})(?![\w@])", t):
        h = h.rstrip(".")
        if f"@{h}" not in ments:
            ments.append(f"@{h}")
    if ments:
        r["mentions"] = ments
    if re.search(r"(captions?|subtitles?)\s+(are\s+)?(required|mandatory|needed)|must\s+(have|include|add|use)\s+"
                 r"(\w+\s+)?(captions?|subtitles?)|(add|include|burn)\s+(\w+\s+)?(captions?|subtitles?)|"
                 r"burn(ed|t)[\s-]*in\s+(captions?|subtitles?)", low):
        r["subtitles_required"] = True
    elif re.search(r"\bno\s+(captions?|subtitles?)\b", low):
        r["subtitles_required"] = False
    if re.search(r"no\s+watermarks?|without\s+(a\s+|any\s+)?watermarks?|watermarks?\s+(are\s+)?(not\s+allowed|banned|"
                 r"prohibited)|remove\s+(the\s+|any\s+)?watermarks?|don'?t\s+(add|use|put)\s+(a\s+|any\s+)?watermarks?", low):
        r["no_watermark"] = True
    if "discord" in low:
        r["discord_required"] = bool(re.search(r"discord[^.]{0,60}(required|must|join)|(join|must)[^.]{0,60}discord", low))
    links = [u.rstrip(".,;") for u in _URL.findall(t) if _SOURCE_HOSTS.search(u)]
    if links:
        r["source_links"] = list(dict.fromkeys(links))[:10]
    plats = [p for p, rx in (("youtube", r"youtube|yt shorts|shorts"), ("instagram", r"instagram|reels?\b|\big\b"),
                             ("tiktok", r"tik\s?tok"), ("x", r"\bx\b|twitter")) if re.search(rx, low)]
    if plats:
        r["platforms_mentioned"] = plats
    notes = []
    for sent in re.split(r"(?<=[.!?])\s+|\n+|•|•|(?:^|\n)\s*[-*]\s+", t):
        sent = sent.strip(" -*•\t")
        if 8 <= len(sent) <= 240 and _RULE_WORDS.search(sent) and sent not in notes:
            notes.append(sent)
    if notes:
        r["notes"] = notes[:15]
    return r


RULE_KEYS = ("min_sec", "max_sec", "hashtags", "mentions", "disclosure_tags", "subtitles_required", "no_watermark",
             "platforms", "languages", "min_views", "min_payout", "source_links", "notes", "discord_required",
             "caption_text", "extra")


def build_rules(c: Dict[str, Any]) -> Dict[str, Any]:
    """Structured fields > what the description and pasted rules say; the user's own edits win."""
    text = "\n".join(x for x in (c.get("description") or "", c.get("rules_text") or "") if x)
    parsed = parse_rules(text)
    st = {k: v for k, v in (c.get("structured") or {}).items() if v not in (None, [], "")}
    rules: Dict[str, Any] = {}
    for k in RULE_KEYS:
        v = st.get(k) if k in st else parsed.get(k)
        if isinstance(v, list) and k in parsed and k in st and isinstance(parsed[k], list):
            v = list(dict.fromkeys([*st[k], *parsed[k]]))
        if v not in (None, [], ""):
            rules[k] = v
    rules["platforms"] = c.get("platforms") or parsed.get("platforms_mentioned") or []
    rules["requires_application"] = bool(c.get("requires_application"))
    if c.get("rate_per_1k"):
        rules["rate_per_1k"] = c["rate_per_1k"]
    if c.get("max_payout"):
        rules["max_payout"] = c["max_payout"]
    for k, v in (c.get("user_rules") or {}).items():
        if v is None:
            rules.pop(k, None)
        else:
            rules[k] = v
    return rules


def _clean_user_rules(changes: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in changes.items():
        if k not in RULE_KEYS:
            continue
        if k in ("min_sec", "max_sec", "min_views", "min_payout"):
            n = _num(v)
            out[k] = None if n is None or n <= 0 else min(n, 600 if k.endswith("sec") else 1e9)
        elif k in ("hashtags", "disclosure_tags", "mentions"):
            items = v if isinstance(v, list) else re.split(r"[\s,]+", str(v or ""))
            pre = "@" if k == "mentions" else "#"
            out[k] = [x if x.startswith(pre) else pre + x for x in (str(i).strip() for i in items) if x.strip(pre)][:20]
        elif k in ("subtitles_required", "no_watermark", "discord_required"):
            out[k] = None if v is None else bool(v)
        elif k in ("platforms", "languages", "source_links", "notes"):
            items = v if isinstance(v, list) else str(v or "").splitlines()
            out[k] = [str(i).strip() for i in items if str(i).strip()][:30]
        elif k in ("caption_text", "extra"):
            out[k] = str(v or "").strip()[:2000] or None
    return out


# ------------------------------------------------------------------------------
# Saved campaigns
# ------------------------------------------------------------------------------
def _load() -> Dict[str, Any]:
    try:
        data = json.loads(CAMPAIGNS_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    data.setdefault("saved", {})
    return data


def _save(data: Dict[str, Any]) -> None:
    CAMPAIGNS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CAMPAIGNS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CAMPAIGNS_FILE)


def list_saved() -> List[Dict[str, Any]]:
    out = []
    for c in _load()["saved"].values():
        c = dict(c)
        c["rules"] = build_rules(c)
        c["saved"] = True
        out.append(c)
    out.sort(key=lambda c: c.get("saved_at") or "", reverse=True)
    return out


def get(cid: str) -> Optional[Dict[str, Any]]:
    c = _load()["saved"].get(cid)
    if c is None:
        return None
    c = dict(c)
    c["rules"] = build_rules(c)
    c["saved"] = True
    return c


def save_campaign(cid: str) -> Optional[Dict[str, Any]]:
    """Keeps a browsed campaign in My campaigns (with its page's extra details)."""
    c = details(cid)
    if c is None:
        return None
    with _lock:
        data = _load()
        old = data["saved"].get(cid) or {}
        c = {**c, "user_rules": old.get("user_rules") or {}, "rules_text": old.get("rules_text") or "",
             "saved_at": old.get("saved_at") or datetime.now().isoformat(timespec="seconds")}
        c.pop("rules", None)
        c.pop("saved", None)
        data["saved"][cid] = c
        _save(data)
    _mark_browsed(cid, True)
    return get(cid)


def _mark_browsed(cid: str, saved: bool) -> None:
    cached = _cache.get("browse")
    for c in (cached[1]["campaigns"] if cached else []):
        if c["id"] == cid:
            c["saved"] = saved


def update_campaign(cid: str, changes: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Changes rules (`rules`: {key: value, None = drop it}), the pasted rules text or the title."""
    with _lock:
        data = _load()
        c = data["saved"].get(cid)
        if c is None:
            return None
        if isinstance(changes.get("rules"), dict):
            ur = {**(c.get("user_rules") or {}), **_clean_user_rules(changes["rules"])}
            c["user_rules"] = ur
        if "reset_rules" in changes and changes["reset_rules"]:
            c["user_rules"] = {}
        if "rules_text" in changes:
            c["rules_text"] = str(changes["rules_text"] or "")[:20000]
        if changes.get("title"):
            c["title"] = str(changes["title"])[:200]
        _save(data)
    return get(cid)


def remove_campaign(cid: str) -> bool:
    with _lock:
        data = _load()
        found = data["saved"].pop(cid, None) is not None
        _save(data)
    _mark_browsed(cid, False)
    return found


def _page_text(page: str) -> Tuple[str, str]:
    """(title, readable text) of an HTML page, for a campaign link from any site."""
    title = ""
    for rx in (r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', r"<title[^>]*>(.*?)</title>"):
        m = re.search(rx, page, re.I | re.S)
        if m and m.group(1).strip():
            title = htmllib.unescape(m.group(1)).strip()
            break
    desc = ""
    m = re.search(r'<meta[^>]+(?:property="og:description"|name="description")[^>]+content="([^"]*)"', page, re.I)
    if m:
        desc = htmllib.unescape(m.group(1)).strip()
    body = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", page)
    body = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d|tr)>", "\n", body)
    body = htmllib.unescape(re.sub(r"<[^>]+>", " ", body))
    body = "\n".join(ln.strip() for ln in re.sub(r"[ \t]+", " ", body).splitlines() if len(ln.strip()) > 2)
    text = (desc + "\n" + body).strip() if desc and desc not in body else body
    return title, text[:8000]


def import_link(url: str = "", rules_text: str = "", title: str = "") -> Dict[str, Any]:
    """Adds a campaign from any site: its link (read if the site allows) and/or pasted rules."""
    url, rules_text = (url or "").strip(), (rules_text or "").strip()
    if not url and not rules_text:
        raise ValueError("Paste a campaign link, its rules, or both.")
    if url and not re.match(r"https?://", url, re.I):
        url = "https://" + url
    m = re.search(r"contentrewards\.com/(?:c/campaigns|discover)/([0-9a-f-]{36})", url)
    if m:
        cid = f"contentrewards:{m.group(1)}"
        if not _find_browsed(cid):
            browse()
        if _find_browsed(cid):
            c = save_campaign(cid)
            if rules_text and c:
                c = update_campaign(cid, {"rules_text": rules_text})
            if c:
                return c
    m = re.search(r"clipkontrast\.com/.*?[#?&]c=([\w-]+)", url)
    if m:
        cached = browse()
        hit = next((c for c in cached["campaigns"] if c["source"] == "clipkontrast"
                    and (c["url"].endswith("=" + m.group(1)) or c["source_id"] == m.group(1))), None)
        if hit:
            c = save_campaign(hit["id"])
            if rules_text and c:
                c = update_campaign(hit["id"], {"rules_text": rules_text})
            if c:
                return c
    m = re.search(r"vyro\.com/campaigns/([\w-]+)", url)
    if m:
        cached = browse()
        hit = next((c for c in cached["campaigns"] if c["source"] == "vyro" and c["url"].endswith("/" + m.group(1))), None)
        if hit:
            c = save_campaign(hit["id"])
            if rules_text and c:
                c = update_campaign(hit["id"], {"rules_text": rules_text})
            if c:
                return c
    page_title, page_text, note = "", "", None
    if url:
        try:
            st, page = _http_get_text(url)
            if st == 200:
                page_title, page_text = _page_text(page)
            else:
                note = f"The site answered HTTP {st}, so only the rules you pasted are used."
        except Exception as e:
            note = f"The page could not be read ({str(e)[:120]}), so only the rules you pasted are used."
    host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", url).split("/")[0]) if url else ""
    src = next((s for s in SOURCES if s["id"] in host.replace(".", "")), None)
    cid = f"custom:{uuid.uuid4().hex[:10]}"
    c = {"id": cid, "source": src["id"] if src else "custom",
         "source_name": src["name"] if src else (host or "Pasted rules"),
         "title": (title or page_title or (rules_text.splitlines()[0][:80] if rules_text else host) or "Campaign").strip(),
         "brand": None, "description": page_text, "platforms": [], "url": url or None, "rate_per_1k": None,
         "structured": {}, "rules_text": rules_text, "user_rules": {}, "import_note": note,
         "saved_at": datetime.now().isoformat(timespec="seconds")}
    rate = re.search(r"\$\s?([\d.]+)\s*(?:/|per)\s*(?:1,?000|1k|k)\b", f"{page_text}\n{rules_text}", re.I)
    if rate:
        c["rate_per_1k"] = float(rate.group(1))
    c["platforms"] = parse_rules(f"{page_text}\n{rules_text}").get("platforms_mentioned") or []
    with _lock:
        data = _load()
        data["saved"][cid] = c
        _save(data)
    return get(cid)  # type: ignore[return-value]


# ------------------------------------------------------------------------------
# Applying a campaign to a job and its clips
# ------------------------------------------------------------------------------
def bind_job(job_id: str, cid: Optional[str]) -> Optional[Dict[str, Any]]:
    """Remembers which campaign a job clips for. Saves a browsed campaign so its rules stay put."""
    if not cid:
        return None
    c = get(cid) or save_campaign(cid)
    if c:
        _job_campaigns[job_id] = c
    return c


def for_job(job_id: str) -> Optional[Dict[str, Any]]:
    return _job_campaigns.get(job_id)


def fit_length(rules: Dict[str, Any], min_d: Optional[float], max_d: Optional[float],
               duration: float) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """The clip length range kept inside the campaign's (min_sec / max_sec). Returns (min, max, note)."""
    lo, hi = rules.get("min_sec"), rules.get("max_sec")
    if not lo and not hi:
        return min_d, max_d, None
    cur_lo = min_d if min_d else float(duration)
    cur_hi = max_d if max_d else float(duration)
    new_lo = max(cur_lo, lo) if lo else cur_lo
    new_hi = min(cur_hi, hi) if hi else cur_hi
    if new_lo > new_hi:  # the user's range lies outside the campaign's: use the campaign's
        new_lo, new_hi = (lo or max(5.0, (hi or 60) * 0.5)), (hi or max(lo or 0, 60))
    new_lo, new_hi = max(5.0, min(new_lo, 180.0)), max(5.0, min(new_hi, 180.0))
    if (new_lo, new_hi) == (cur_lo, cur_hi):
        return min_d, max_d, None
    note = (f"clip length {int(new_lo)}-{int(new_hi)} s to fit the campaign" if new_lo < new_hi
            else f"clip length {int(new_hi)} s to fit the campaign")
    return new_lo, new_hi, note


def _clip_checks(rules: Dict[str, Any], meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    checks = []
    dur = _num(meta.get("duration"))
    if dur and (rules.get("min_sec") or rules.get("max_sec")):
        lo, hi = rules.get("min_sec") or 0, rules.get("max_sec") or 1e9
        rng = f"{int(lo)}-{int(hi)} s" if rules.get("min_sec") and rules.get("max_sec") else \
            (f"at least {int(lo)} s" if rules.get("min_sec") else f"at most {int(hi)} s")
        checks.append({"rule": f"Length {rng}", "ok": lo - 0.5 <= dur <= hi + 1.5, "note": f"clip is {dur:.0f} s"})
    if rules.get("subtitles_required"):
        checks.append({"rule": "Captions on the video", "ok": True, "note": "burned in"})
    if rules.get("no_watermark"):
        checks.append({"rule": "No watermark", "ok": not meta.get("has_watermark"),
                       "note": "left off" if not meta.get("has_watermark") else "this clip has your watermark"})
    tags = [*rules.get("hashtags", []), *rules.get("disclosure_tags", [])]
    if tags:
        checks.append({"rule": "Hashtags " + " ".join(tags), "ok": True, "note": "added to the post text"})
    if rules.get("mentions"):
        checks.append({"rule": "Tag " + " ".join(rules["mentions"]), "ok": True, "note": "added to the caption"})
    if rules.get("min_views"):
        checks.append({"rule": f"Pays after {int(rules['min_views']):,} views", "ok": None, "note": "after posting"})
    if rules.get("requires_application"):
        checks.append({"rule": "Apply / join the campaign first", "ok": None, "note": "on the campaign's site"})
    if rules.get("discord_required"):
        checks.append({"rule": "Join the campaign's Discord", "ok": None, "note": "needed to get paid"})
    return checks


def stamp_clip(job_id: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    """Adds the job's campaign to a new clip: a `campaign` block (rules + checklist) and its hashtags."""
    c = for_job(job_id)
    if not c:
        return meta
    rules = c.get("rules") or build_rules(c)
    block = {"id": c["id"], "title": c.get("title"), "brand": c.get("brand"), "source": c.get("source"),
             "source_name": c.get("source_name"), "url": c.get("url"), "rate_per_1k": c.get("rate_per_1k"),
             "currency": c.get("currency") or "USD",
             "platforms": rules.get("platforms") or [], "hashtags": rules.get("hashtags") or [],
             "disclosure_tags": rules.get("disclosure_tags") or [], "mentions": rules.get("mentions") or [],
             "caption_text": rules.get("caption_text"), "checks": _clip_checks(rules, meta)}
    meta = {**meta, "campaign": block}
    tags = list(dict.fromkeys([*block["hashtags"], *block["disclosure_tags"],
                               *[t if str(t).startswith("#") else f"#{t}" for t in meta.get("hashtags") or []]]))
    if tags:
        meta["hashtags"] = tags[:15]
    note = f"for campaign \"{c.get('title')}\""
    meta["style_reason"] = f"{meta['style_reason']}; {note}" if meta.get("style_reason") else note
    return meta


def post_text_for(camp: Dict[str, Any], title: str, caption: str, tags: List[str]) -> Tuple[str, str, List[str]]:
    """Post text for a campaign clip: required hashtags first, @mentions and fixed caption text added."""
    req = [*camp.get("hashtags", []), *camp.get("disclosure_tags", [])]
    tags = list(dict.fromkeys([*req, *tags]))
    extra = [x for x in (camp.get("caption_text"), " ".join(camp.get("mentions") or [])) if x]
    for x in extra:
        if x not in caption:
            caption = f"{caption}\n{x}".strip()
    return title, caption, tags[:15]
