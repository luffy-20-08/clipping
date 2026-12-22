"""
Real sound effects from Openverse (openverse.org), public domain (CC0) only, so clips need no credit.

Run (from the project root):
  .\\backend\\venv\\Scripts\\python.exe backend\\pipeline\\openverse_sfx.py            every missing kind
  .\\backend\\venv\\Scripts\\python.exe backend\\pipeline\\openverse_sfx.py punch siren  only these kinds

Files go to storage/assets/sfx_openverse/<kind>/, with their source and creator in credits.json.
Openverse allows 10 searches a day without a key. Every answer is saved, so a run that hits the
limit stops there and the next run carries on. A free key (OPENVERSE_CLIENT_ID / _SECRET in .env)
lifts that limit. Restart the backend afterwards to see new kinds in Studio.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import STORAGE_DIR, redact_secrets  # noqa: E402

API = "https://api.openverse.org/v1"
UA = "Mozilla/5.0 (compatible; sfx-fetch/1.0)"
SFX_DIR = STORAGE_DIR / "assets" / "sfx_openverse"
CACHE = SFX_DIR / "searches.json"
CREDITS = SFX_DIR / "credits.json"
PER_KIND = 3
# Titles that match but are something else: toys, spoken words (ll-q = Wikimedia word recordings), reversed sounds.
NOT_IT = ("toy", "ll-q", "voice", "reverse", "spacey")
MAX_BYTES = 15 * 1024 * 1024

# kind -> (search words, words of which one must be in the title, longest length in seconds).
# Most useful first, because the free limit may stop a run part-way.
KINDS = {
    "cash_register": ("cash register", ("cash", "register", "ching"), 3.0),
    "explosion": ("explosion", ("explo",), 4.0),
    "punch": ("punch hit", ("punch",), 1.5),
    "crowd_cheer": ("crowd cheer", ("cheer",), 4.5),
    "laugh_track": ("audience laugh", ("laugh",), 4.0),
    "sad_trombone": ("sad trombone", ("trombone",), 4.5),
    "siren": ("police siren", ("siren",), 4.0),
    "tire_screech": ("tire screech", ("tire", "tyre", "screech", "skid"), 3.0),
    "car_crash": ("car crash", ("crash",), 3.5),
    "glass_break": ("glass break", ("glass",), 2.5),
    "gunshot": ("gunshot", ("gun", "shot"), 2.0),
    "crickets": ("crickets", ("cricket",), 4.0),
    "applause": ("applause", ("applause", "clap"), 4.5),
    "gasp": ("crowd gasp", ("gasp",), 2.5),
    "car_horn": ("car horn", ("horn",), 2.0),
    "engine_rev": ("engine rev", ("rev", "engine"), 4.0),
    "slap": ("slap", ("slap",), 1.0),
    "notification": ("notification", ("notif", "message", "alert"), 2.0),
    "typing": ("keyboard typing", ("typing", "keyboard"), 3.0),
    "thunder": ("thunder", ("thunder",), 4.5),
    "alarm": ("alarm beep", ("alarm",), 3.0),
    "door_slam": ("door slam", ("door", "slam"), 2.0),
    # More variety for kinds the app already makes itself.
    "whoosh": ("whoosh", ("whoosh", "swoosh"), 1.5),
    "impact": ("cinematic impact", ("impact", "hit", "boom"), 3.0),
    "riser": ("riser", ("riser",), 3.0),
    "pop": ("pop", ("pop",), 0.8),
    "record_scratch": ("record scratch", ("scratch",), 2.0),
    "airhorn": ("air horn", ("horn",), 2.5),
}


class SearchLimit(Exception):
    """Openverse says to wait; .hours is how long."""

    def __init__(self, seconds: float):
        self.hours = seconds / 3600
        super().__init__(f"Openverse's search limit is used up. Try again in about {self.hours:.1f} hours, "
                         + ("or click the link in Openverse's confirmation email if you have not yet."
                            if os.getenv("OPENVERSE_CLIENT_ID") else "or add a free Openverse key to .env."))


def _load(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _open(url: str, data: Optional[bytes] = None, token: Optional[str] = None, limit: int = MAX_BYTES) -> bytes:
    headers = {"User-Agent": UA}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=30) as r:
        body = r.read(limit + 1)
    if len(body) > limit:
        raise ValueError("file is too large")
    return body


def get_token() -> Optional[str]:
    cid, secret = os.getenv("OPENVERSE_CLIENT_ID", "").strip(), os.getenv("OPENVERSE_CLIENT_SECRET", "").strip()
    if not (cid and secret):
        return None
    form = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid, "client_secret": secret})
    return json.loads(_open(f"{API}/auth_tokens/token/", form.encode()))["access_token"]


def search(kind: str, token: Optional[str] = None) -> List[Dict[str, Any]]:
    """Search results for a kind; saved, so the same search is never spent twice."""
    cache = _load(CACHE)
    if kind in cache:
        return cache[kind]
    q = urllib.parse.urlencode({"q": KINDS[kind][0], "license": "cc0", "page_size": 20})
    try:
        found = json.loads(_open(f"{API}/audio/?{q}", token=token))["results"]
    except urllib.error.HTTPError as e:
        if e.code == 429:   # never retried: retries only burn the limit
            raise SearchLimit(float(e.headers.get("Retry-After") or 86400)) from None
        raise
    keep = ("id", "title", "creator", "license", "url", "foreign_landing_url", "source", "duration", "mature")
    cache[kind] = [{k: r.get(k) for k in keep} for r in found]
    _save(CACHE, cache)
    return cache[kind]


def choose(kind: str, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """CC0 results whose title fits, in Openverse's order, at most one per creator while others remain."""
    _, words, longest = KINDS[kind]
    ok = [r for r in results
          if r.get("license") == "cc0" and not r.get("mature") and str(r.get("url") or "").startswith("https://")
          and any(w in str(r.get("title") or "").lower() for w in words)
          and not any(w in str(r.get("title") or "").lower() for w in NOT_IT)
          and 0.1 <= (r.get("duration") or 0) / 1000 <= longest * 3]
    first, rest, seen = [], [], set()
    for r in ok:
        (rest if r.get("creator") in seen else first).append(r)
        seen.add(r.get("creator"))
    return first + rest


def convert(src: Path, dst: Path, longest: float) -> bool:
    """48 kHz stereo WAV: starts on the sound, cut to length with a short fade, peak at about -1 dB."""
    trim = ("aresample=48000,aformat=channel_layouts=stereo,"   # first: mono to stereo costs 3 dB
            "silenceremove=start_periods=1:start_threshold=-45dB,"
            f"atrim=0:{longest},asetpts=PTS-STARTPTS")
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(src), "-map", "0:a:0", "-af",
                            f"{trim},volumedetect", "-f", "null", "-"], capture_output=True, text=True, timeout=60)
    peak = next((float(ln.split("max_volume:")[1].split()[0]) for ln in probe.stderr.splitlines()
                 if "max_volume:" in ln), None)
    if probe.returncode or peak is None or peak < -40:   # broken or as good as silent
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".part")
    h, m, sec = re.findall(r"time=(\d+):(\d+):([\d.]+)", probe.stderr)[-1]
    fade = max(0.004, min(0.3, 0.08 * (int(h) * 3600 + int(m) * 60 + float(sec))))   # short, so pops and risers keep their peak
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-i", str(src), "-map", "0:a:0", "-af",
                          f"{trim},volume={-1 - peak:.2f}dB,areverse,afade=t=in:d={fade:.3f},areverse,"
                          "alimiter=limit=0.89:level=0",
                          "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", "-f", "wav", str(tmp)],
                         capture_output=True, text=True, timeout=60)
    if res.returncode or tmp.stat().st_size < 8000:   # under about 0.04 s
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(dst)
    return True


def fetch_kind(kind: str, results: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Downloads up to PER_KIND sounds of one kind. Returns their credits by file."""
    made: Dict[str, Dict[str, Any]] = {}
    have = len(list((SFX_DIR / kind).glob("*.wav")))
    with tempfile.TemporaryDirectory(prefix="sfx_") as tmp:
        for r in choose(kind, results):
            if have + len(made) >= PER_KIND:
                break
            dst = SFX_DIR / kind / f"{r['id']}.wav"
            if dst.exists():
                continue
            try:
                raw = Path(tmp) / "download"
                raw.write_bytes(_open(r["url"]))
                if convert(raw, dst, KINDS[kind][2]):
                    made[f"{kind}/{dst.name}"] = {k: r.get(k) for k in
                                                  ("title", "creator", "license", "source", "foreign_landing_url")}
            except Exception as e:   # one bad file must not stop the rest
                print(f"  {kind}: skipped '{r.get('title')}' ({redact_secrets(str(e))})")
    return made


def main(kinds: List[str]) -> int:
    unknown = [k for k in kinds if k not in KINDS]
    if unknown:
        print(f"Unknown kind(s): {', '.join(unknown)}. Known: {', '.join(KINDS)}")
        return 2
    todo = [k for k in (kinds or KINDS) if len(list((SFX_DIR / k).glob("*.wav"))) < PER_KIND]
    found: Dict[str, List[Dict[str, Any]]] = {}
    code = 0
    try:
        token = get_token()
    except Exception as e:
        print(f"Could not sign in to Openverse, going on without the key: {redact_secrets(str(e))}")
        token = None
    limit: Optional[SearchLimit] = None
    for k in todo:
        if limit and k not in _load(CACHE):
            continue
        try:
            found[k] = search(k, token)
        except SearchLimit as e:
            limit, code = e, 1
        except Exception as e:
            print(f"  {k}: search failed ({redact_secrets(str(e))})")
            code = 1
    credits = _load(CREDITS)
    with ThreadPoolExecutor(8) as pool:
        for k, made in zip(found, pool.map(lambda k: fetch_kind(k, found[k]), found)):
            credits.update(made)
            print(f"{k}: {len(made)} new")
    if found:
        _save(CREDITS, credits)
    if limit:
        print(f"{limit} Still to search: {', '.join(k for k in todo if k not in found)}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
