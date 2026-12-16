"""
Custom font resolution for subtitles and on-screen text.

The UI's "Custom Font Family" field accepts either a font file path (.ttf/.otf) or an installed
font's family name ("Impact", "Montserrat"). Both are resolved to (font_file, family_name):
  - the family name goes into the .ass style so libass picks the font for subtitles,
  - the file's folder is passed to the subtitles filter as fontsdir (covers fonts that are not
    installed system-wide),
  - the file path is used by drawtext (hook title, CTA, top title bar).
"""

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger("autoshorts.fonts")

# Caption display fonts shipped with the app (downloaded from Google Fonts, OFL) come first.
APP_FONTS_DIR = Path(__file__).resolve().parents[1] / "storage" / "assets" / "fonts"
FONT_DIRS = [
    APP_FONTS_DIR,
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path.home() / ".fonts",
]
FONT_EXTS = {".ttf", ".otf", ".ttc"}


def _family_of(path: Path) -> Optional[str]:
    try:
        from fontTools.ttLib import TTFont

        font = TTFont(str(path), fontNumber=0, lazy=True)
        name = font["name"]
        # 1 = family, 16 = typographic family; prefer the plain family libass matches on.
        for nid in (1, 16, 4):
            rec = name.getDebugName(nid)
            if rec:
                return rec.strip()
    except Exception as e:
        logger.debug(f"Could not read font name from {path}: {e}")
    return None


@lru_cache(maxsize=1)
def _installed_fonts() -> Dict[str, Path]:
    """lowercased family name / file stem -> font file, for every installed font."""
    index: Dict[str, Path] = {}
    for d in FONT_DIRS:
        if not d.is_dir():
            continue
        for f in d.rglob("*"):
            if f.suffix.lower() not in FONT_EXTS:
                continue
            index.setdefault(f.stem.lower(), f)
            fam = _family_of(f)
            if fam:
                # Prefer the regular weight file as the family's representative.
                key = fam.lower()
                if key not in index or "regular" in f.stem.lower() or len(f.stem) < len(index[key].stem):
                    index[key] = f
    return index


def resolve_font(spec: Optional[str]) -> Optional[Tuple[Path, str]]:
    """
    Returns (font_file, family_name) for a font path or installed family name, or None if the
    font cannot be found (callers then keep the style's default font).
    """
    if not spec or not spec.strip():
        return None
    spec = spec.strip().strip('"')
    p = Path(spec)
    if p.suffix.lower() in FONT_EXTS and p.is_file():
        fam = _family_of(p) or p.stem
        return p.resolve(), fam
    key = spec.lower()
    index = _installed_fonts()
    hit = index.get(key) or index.get(key.replace(" ", "")) or next(
        (f for k, f in index.items() if k.startswith(key)), None)
    if hit:
        return hit.resolve(), (_family_of(hit) or spec)
    logger.warning(f"Custom font '{spec}' not found (not a font file and not installed); using the style's font.")
    return None
