r"""
Subtitle Generator Module for AutoShorts Pipeline.

Converts Whisper JSON word timestamps into dynamic SubStation Alpha (.ass) subtitles.
Features:
1. Strict timestamp clamping: eliminates text overlapping and sentence bleeding.
2. Trending short-form video templates:
   - Hormozi Classic: bold uppercase with active electric yellow highlight and black stroke.
   - Beast Mode: heavy stroke (BorderStyle=1, Outline=3), uppercase, energetic active word pop.
   - Educational Pill: BorderStyle=3 (opaque box), semi-transparent black background, clean sans-serif font, pastel active word.
   - Dimmed Karaoke: secondary color set to translucent grey (&H808080&), primary color fully opaque.
   - Karaoke Glow: active word glows with a bright neon outline & aura.
   - Typewriter: letter-by-letter reveal cadence in clean monospace font.
   - Comic Pop: bouncy colorful words, thick black stroke, scale-pop on active word.
   - Retro Yellow: classic retro yellow text with hard black shadow (vintage VHS).
   - Gradient Pop: active word gets a vibrant dual-tone color shift & pop.
   - Emoji Auto: auto-detects emotion/hype keywords and inserts relevant emojis (🔥, 💰, 😂, 💀, 🤯, ⚡, etc.).
   - One Word at a Time: single big centered punchy word flashing in sync.
   - Sentence Box: full-sentence caption on a rounded box at the bottom.
3. Custom color injection: dynamically converts HTML hex (#RRGGBB) to ASS format (&HBBGGRR& / &HAABBGGRR).
"""

import os
import re
import logging
from pathlib import Path
from typing import List, Dict, Any, Union, Optional, Tuple

logger = logging.getLogger("autoshorts.subtitle_generator")


def format_ass_time(seconds: float) -> str:
    """
    Converts seconds float to SubStation Alpha time format: H:MM:SS.cs
    Example: 65.45 -> "0:01:05.45"
    """
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centisecs = int(round((seconds - int(seconds)) * 100))
    if centisecs >= 100:
        centisecs = 99
    return f"{hours}:{minutes:02d}:{secs:02d}.{centisecs:02d}"


def html_hex_to_ass_color(hex_str: Optional[str], default_ass: str = "&H00FFFFFF", alpha_hex: str = "00") -> str:
    """
    Converts HTML hex color (#RRGGBB or RRGGBB) to ASS color format (&HAABBGGRR).
    In ASS: &HAABBGGRR where Alpha 00 = 100% opaque, and Blue comes before Red.
    Example: #2E7D32 -> &H00327D2E
    """
    if not hex_str:
        return default_ass
    clean = hex_str.lstrip("#").strip()
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return default_ass

    r = clean[0:2]
    g = clean[2:4]
    b = clean[4:6]
    return f"&H{alpha_hex}{b}{g}{r}".upper()


def html_hex_to_ass_tag_color(hex_str: Optional[str], default_tag: str = "&H00FFFF&") -> str:
    """
    Converts HTML hex color (#RRGGBB or RRGGBB) to ASS inline tag format (&HBBGGRR&).
    Example: #FFFF00 -> &H00FFFF&
    Example: #2E7D32 -> &H327D2E&
    """
    if not hex_str:
        return default_tag
    clean = hex_str.lstrip("#").strip()
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return default_tag

    r = clean[0:2]
    g = clean[2:4]
    b = clean[4:6]
    return f"&H{b}{g}{r}&".upper()


# Keyword to Emoji lookup for Emoji Auto style
EMOJI_KEYWORD_MAP = {
    "fire": "🔥", "lit": "🔥", "flame": "🔥", "hot": "🔥",
    "money": "💰", "cash": "💰", "dollar": "💵", "rich": "🤑", "crypto": "🪙", "million": "💰",
    "laugh": "😂", "lol": "🤣", "lmao": "💀", "joke": "🃏", "dead": "💀", "died": "💀",
    "insane": "🤯", "crazy": "🤯", "mind": "🧠", "shock": "⚡", "shook": "😱", "wow": "😮",
    "win": "🏆", "winning": "🥇", "champ": "👑", "king": "👑", "goat": "🐐", "best": "⭐",
    "love": "❤️", "heart": "❤️", "danger": "⚠️", "warn": "⚠️", "warning": "⚠️", "stop": "🛑",
    "secret": "🤫", "power": "⚡", "fast": "🚀", "speed": "🏎️", "car": "🏎️",
    "food": "🍔", "god": "🙏", "pray": "🙏", "strong": "💪", "gym": "💪",
    "music": "🎵", "song": "🎶", "star": "⭐", "party": "🎉", "congrats": "🎉",
    "hack": "💡", "trick": "✨", "magic": "🪄", "alert": "🚨", "fake": "❌", "real": "✅"
}


# ==============================================================================
# ASS Style configurations & Registry
# ==============================================================================

# Left/right caption margins (px of 1080): captions wrap well inside the frame instead of running
# edge to edge.
SIDE_MARGIN = 110

STYLE_CONFIGS: Dict[str, Dict[str, Any]] = {
    # 1. Hormozi Classic
    "hormozi": {
        "id": "hormozi",
        "name": "Hormozi Classic",
        "badge": "Viral Standard",
        "description": "Bold heavy uppercase typography with word-by-word electric yellow active highlight.",
        "font_name": "Montserrat Black",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Franklin Gothic Heavy",  # installed font used if Montserrat Black is missing
        "font_size": 72,
        "primary_color": "&H0000E6FF",       # #FFE600 active highlight in ASS format
        "secondary_color": "&H00FFFFFF",     # White text
        "outline_color": "&H00000000",       # Black outline
        "back_color": "&H90000000",          # Soft shadow
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 5.0,
        "shadow": 3.0,
        "alignment": 2,
        "margin_v": 576,                     # ~70% of 1920 height (TikTok/Reels safe zone)
        "uppercase": True,
        "highlight_color": "&H00E6FF&",      # #FFE600 inline tag
        "base_color": "&HFFFFFF&",           # White inline tag
        "scale_pop": r"\fscx112\fscy112",
    },
    # 2. Beast Mode
    "beast_mode": {
        "id": "beast_mode",
        "name": "Beast Mode",
        "badge": "Heavy Stroke",
        "description": "Ultra-bold Impact font with heavy Outline=3 stroke, uppercase, and electric lime word pop.",
        "font_name": "Luckiest Guy",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Impact",  # installed font used if Luckiest Guy is missing
        "font_size": 84,
        "primary_color": "&H0055FF00",       # Electric Lime (#00FF55 -> BGR &H55FF00&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H00000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 3.0,
        "shadow": 1.5,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&H55FF00&",      # Electric Lime in ASS BGR
        "base_color": "&HFFFFFF&",
        "scale_pop": r"\fscx120\fscy120",
    },
    # 3. Educational Pill
    "educational_pill": {
        "id": "educational_pill",
        "name": "Educational Pill",
        "badge": "Opaque Box",
        "description": "Clean sans-serif typography enclosed in a semi-transparent black pill box with pastel active words.",
        "font_name": "Poppins ExtraBold",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "font_size_scale": 1.15,  # this font runs small; only applied when it is used
        "fallback_font": "Trebuchet MS",  # installed font used if Poppins ExtraBold is missing
        "font_size": 66,
        "primary_color": "&H008BEA78",
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H80000000",
        "back_color": "&H80000000",
        "bold": 1,
        "italic": 0,
        "border_style": 3,
        "outline": 8.0,
        "shadow": 0.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": False,
        "highlight_color": "&H78EA8B&",
        "base_color": "&HFFFFFF&",
        "scale_pop": "",
    },
    # 4. Dimmed Karaoke
    "dimmed_karaoke": {
        "id": "dimmed_karaoke",
        "name": "Dimmed Karaoke",
        "badge": "Translucent Grey",
        "description": "Translucent grey unspoken text with bright sky-blue highlight on active word.",
        "font_name": "Archivo Black",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Gill Sans MT",  # installed font used if Archivo Black is missing
        "font_size": 76,
        "primary_color": "&H00FFD200",       # Sky Blue (#00D2FF -> BGR &HFFD200&)
        "secondary_color": "&H80808080",
        "outline_color": "&H00000000",
        "back_color": "&H90000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 4.0,
        "shadow": 2.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&HFFD200&",      # Sky Blue in ASS BGR
        "base_color": "&H808080&",
        "scale_pop": r"\fscx108\fscy108",
    },
    # 5. Karaoke Glow
    "karaoke_glow": {
        "id": "karaoke_glow",
        "name": "Karaoke Glow",
        "badge": "Neon Aura",
        "description": "Active word glows with a vibrant neon cyan aura & neon outline.",
        "font_name": "Audiowide",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Segoe UI Black",  # installed font used if Audiowide is missing
        "font_size": 80,
        "primary_color": "&H00FFF500",       # Neon Cyan (#00F5FF -> BGR &HFFF500&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00FFFF00",       # Neon Cyan Outline
        "back_color": "&H4000FFFF",          # Neon Glow aura
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 5.5,
        "shadow": 4.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&HFFF500&",      # Neon Cyan text
        "base_color": "&HFFFFFF&",
        # active word: cyan letters, dark navy edge, cyan aura (a cyan edge melts into cyan letters)
        "scale_pop": r"\fscx115\fscy115\3c&H401400&\4c&HFFFF00&",
    },
    # 6. Typewriter
    "typewriter": {
        "id": "typewriter",
        "name": "Typewriter",
        "badge": "Monospace Box",
        "description": "Monospace font with phosphor green reveal cadence over a dark terminal backdrop.",
        "font_name": "Special Elite",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Courier New",  # installed font used if Special Elite is missing
        "font_size": 68,
        "primary_color": "&H0033FF33",       # Terminal Phosphor Green (#33FF33 -> BGR &H33FF33&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H80101520",
        "back_color": "&H80101520",
        "bold": 1,
        "italic": 0,
        "border_style": 3,
        "outline": 8.0,
        "shadow": 0.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": False,
        "highlight_color": "&H33FF33&",      # Phosphor green
        "base_color": "&HFFFFFF&",
        "scale_pop": "",
    },
    # 7. Comic Pop
    "comic_pop": {
        "id": "comic_pop",
        "name": "Comic Pop",
        "badge": "Bouncy Colorful",
        "description": "Bouncy energetic words with thick black stroke and dynamic scale-pop.",
        "font_name": "Bangers",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "font_size_scale": 1.3,  # this font runs small; only applied when it is used
        "fallback_font": "Showcard Gothic",  # installed font used if Bangers is missing
        "font_size": 86,
        "primary_color": "&H0000D0FF",     # Warm Gold/Orange
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H00000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 6.0,
        "shadow": 3.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&H00D0FF&",
        "base_color": "&HFFFFFF&",
        "scale_pop": r"\fscx126\fscy126",
    },
    # 8. Retro Yellow
    "retro_yellow": {
        "id": "retro_yellow",
        "name": "Retro Yellow",
        "badge": "Hard Shadow",
        "description": "Classic vintage retro yellow text with hard black shadow and no blur (90s VHS look).",
        "font_name": "Righteous",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Cooper Black",  # installed font used if Righteous is missing
        "font_size": 82,
        "primary_color": "&H0000E0FF",     # Amber/Yellow
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H00000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 3.0,
        "shadow": 5.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&H00E0FF&",
        "base_color": "&HFFFFFF&",
        "scale_pop": r"\fscx110\fscy110",
    },
    # 9. Gradient Pop
    "gradient_pop": {
        "id": "gradient_pop",
        "name": "Gradient Pop",
        "badge": "Color Shift",
        "description": "Active word pops in vivid hot magenta with electric coral shift.",
        "font_name": "Lilita One",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Berlin Sans FB Demi",  # installed font used if Lilita One is missing
        "font_size": 80,
        "primary_color": "&H00852AFF",       # Hot Magenta (#FF2A85 -> BGR &H852AFF&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H90000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 4.5,
        "shadow": 2.5,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&H852AFF&",      # Hot Magenta in ASS BGR
        "base_color": "&HFFFFFF&",
        "scale_pop": r"\fscx118\fscy118\2c&H6B6BFF&",
    },
    # 10. Emoji Auto
    "emoji_auto": {
        "id": "emoji_auto",
        "name": "Emoji Auto",
        "badge": "Smart Emojis",
        "description": "Auto-detects hype keywords and displays expressive emojis (🔥, 💰, 😂, 💀, 🤯, ⚡) with radiant fire orange highlight.",
        "font_name": "Titan One",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Arial Rounded MT Bold",  # installed font used if Titan One is missing
        "font_size": 76,
        "primary_color": "&H002257FF",       # Fire Orange (#FF5722 -> BGR &H2257FF&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H90000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 4.5,
        "shadow": 2.5,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&H2257FF&",      # Fire Orange in ASS BGR
        "base_color": "&HFFFFFF&",
        "scale_pop": r"\fscx112\fscy112",
        "emoji_mode": True,
    },
    # 11. One Word at a Time
    "one_word": {
        "id": "one_word",
        "name": "One Word at a Time",
        "badge": "Ultra Punchy",
        "description": "Single big centered punchy word flashing in sync at center screen.",
        "font_name": "Anton",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Gill Sans Ultra Bold",  # installed font used if Anton is missing
        "font_size": 108,
        "primary_color": "&H0000E6FF",       # Sunshine Gold (#FFE600 -> BGR &H00E6FF&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "back_color": "&H90000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 6.0,
        "shadow": 4.0,
        "alignment": 5,                    # Center-Middle of frame
        "margin_v": 0,
        "uppercase": True,
        "highlight_color": "&H00E6FF&",      # Sunshine Gold in ASS BGR
        "base_color": "&HFFFFFF&",
        "scale_pop": r"\fscx115\fscy115",
        "word_by_word_single": True,
    },
    # 12. Sentence Box
    "sentence_box": {
        "id": "sentence_box",
        "name": "Sentence Box",
        "badge": "Full Sentence",
        "description": "Full-sentence caption enclosed in a modern dark rounded box with golden amber highlight.",
        "font_name": "Paytone One",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "fallback_font": "Segoe UI Semibold",  # installed font used if Paytone One is missing
        "font_size": 58,
        "primary_color": "&H0000D2FF",       # Golden Amber (#FFD200 -> BGR &H00D2FF&)
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H85080C14",
        "back_color": "&H85080C14",
        "bold": 1,
        "italic": 0,
        "border_style": 3,
        "outline": 10.0,
        "shadow": 0.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": False,
        "highlight_color": "&H00D2FF&",      # Golden Amber in ASS BGR
        "base_color": "&HFFFFFF&",
        "scale_pop": "",
        "sentence_mode": True,
    },
    # Streamer Phrases: the gaming-reel look (whole phrase in sentence case, words turn yellow as
    # they are spoken, no pop), sitting at the top of the gameplay just under the facecam.
    "streamer_phrase": {
        "id": "streamer_phrase",
        "name": "Streamer Phrases",
        "badge": "Reel Style",
        "description": "Whole phrases in sentence case that fill in yellow as they are spoken, under the facecam like gaming reels.",
        "font_name": "Poppins ExtraBold",
        "font_bold": 0,
        "font_size_scale": 1.0,
        "fallback_font": "Segoe UI Semibold",
        "font_size": 74,
        "primary_color": "&H0042E3FF",       # #FFE342 warm yellow
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00140A05",       # near-black navy outline
        "back_color": "&H96000000",          # soft drop shadow
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 4.5,
        "shadow": 3.0,
        "alignment": 8,                      # top-anchored: margin_v is the distance from the top
        "margin_v": 700,                     # no facecam seam known: near the top of the main picture
        "uppercase": False,
        "highlight_color": "&H42E3FF&",      # spoken words
        "base_color": "&HFFFFFF&",           # words still to come
        "scale_pop": "",
        "phrase_mode": True,                 # up to ~8 words, broken at punctuation / pauses
        "fill_mode": True,                   # every word up to the current one is highlighted
        "anchor_top": True,
    },
    # Minimalist & Bold Neon
    "minimalist": {
        "id": "minimalist",
        "name": "Minimalist Clean",
        "badge": "Aesthetic",
        "description": "Clean modern sans-serif typography with subtle drop shadow.",
        "font_name": "Bebas Neue",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "font_size_scale": 1.35,  # this font runs small; only applied when it is used
        "fallback_font": "Century Gothic",  # installed font used if Bebas Neue is missing
        "font_size": 62,
        "primary_color": "&H00E0D030",
        "secondary_color": "&H00FFFFFF",
        "outline_color": "&H00202020",
        "back_color": "&H00000000",
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 2.5,
        "shadow": 0.0,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": False,
        "highlight_color": "&H30D0E0&",
        "base_color": "&HFFFFFF&",
        "scale_pop": "",
    },
    "bold_neon": {
        "id": "bold_neon",
        "name": "Bold Neon",
        "badge": "Cyberpunk",
        "description": "High-contrast glowing text with neon cyan core and magenta outline for gaming clips.",
        "font_name": "Bungee",  # catchy display font (storage/assets/fonts)
        "font_bold": 0,  # the font is already heavy; faux bold would smear it
        "font_size_scale": 1.4,  # this font runs small; only applied when it is used
        "fallback_font": "Eras Bold ITC",  # installed font used if Bungee is missing
        "font_size": 84,
        "primary_color": "&H00FFFF00",       # Neon Cyan (#00FFFF -> BGR &HFFFF00&)
        "secondary_color": "&H0000FFFF",     # Electric Yellow (#FFFF00 -> BGR &H00FFFF&)
        "outline_color": "&H00FF00FF",       # Cyberpunk Magenta
        "back_color": "&H50FF00FF",          # Magenta glow aura
        "bold": 1,
        "italic": 0,
        "border_style": 1,
        "outline": 5.5,
        "shadow": 3.5,
        "alignment": 2,
        "margin_v": 576,
        "uppercase": True,
        "highlight_color": "&HFFFF00&",      # Neon Cyan active word
        "base_color": "&H00FFFF&",           # Electric Yellow inactive base
        "scale_pop": r"\fscx115\fscy115\3c&HFF00FF&\4c&HFF00FF&",
    },
}

# Style key normalization aliases
STYLE_ALIASES = {
    "hormozi_classic": "hormozi",
    "hormozi classic": "hormozi",
    "beast": "beast_mode",
    "beast mode": "beast_mode",
    "pill": "educational_pill",
    "educational": "educational_pill",
    "educational pill": "educational_pill",
    "dimmed": "dimmed_karaoke",
    "dimmed karaoke": "dimmed_karaoke",
    "glow": "karaoke_glow",
    "karaoke glow": "karaoke_glow",
    "typewriter": "typewriter",
    "comic": "comic_pop",
    "comic pop": "comic_pop",
    "retro": "retro_yellow",
    "retro yellow": "retro_yellow",
    "gradient": "gradient_pop",
    "gradient pop": "gradient_pop",
    "emoji": "emoji_auto",
    "emoji auto": "emoji_auto",
    "one_word": "one_word",
    "one word": "one_word",
    "single_word": "one_word",
    "one_word_at_a_time": "one_word",
    "one word at a time": "one_word",
    "sentence": "sentence_box",
    "sentence box": "sentence_box",
    "sentence_box": "sentence_box",
    "minimalist": "minimalist",
    "minimalist_clean": "minimalist",
    "minimalist clean": "minimalist",
    "minimal": "minimalist",
    "clean": "minimalist",
    "bold_neon": "bold_neon",
    "bold neon": "bold_neon",
    "neon": "bold_neon",
    "streamer": "streamer_phrase",
    "streamer phrases": "streamer_phrase",
    "streamer_phrases": "streamer_phrase",
    "reel": "streamer_phrase",
}


def resolve_style_config(style_name: str) -> Dict[str, Any]:
    """Resolves style configuration allowing for aliases, case-insensitivity, spaces, and hyphens."""
    norm = (style_name or "").lower().strip()
    norm = STYLE_ALIASES.get(norm, norm)
    cleaned = norm.replace(" ", "_").replace("-", "_")
    canonical = STYLE_ALIASES.get(cleaned, cleaned)
    return STYLE_CONFIGS.get(canonical) or STYLE_CONFIGS.get(norm) or STYLE_CONFIGS["hormozi"]


def _style_font(cfg: Dict[str, Any]) -> Tuple[str, int, float]:
    """(font, bold flag, size factor) for a style: its own display font, or its installed fallback
    when the font file is missing (storage/assets/fonts or the system fonts)."""
    from pipeline.fonts import _installed_fonts
    name = cfg["font_name"]
    fallback = cfg.get("fallback_font")
    if fallback and name.lower() not in {k.lower() for k in _installed_fonts()}:
        return fallback, int(cfg.get("bold", 1)), 1.0
    return name, int(cfg.get("font_bold", cfg.get("bold", 1))), float(cfg.get("font_size_scale", 1.0))


def build_ass_header(
    style_name: str,
    width: int = 1080,
    height: int = 1920,
    text_color: Optional[str] = None,
    highlight_color: Optional[str] = None,
    font_family: Optional[str] = None,
    margin_v: Optional[int] = None,
    font_scale: float = 1.0,
) -> str:
    """
    Constructs the ASS Script Info and Styles section with dynamic color and font overrides.
    """
    cfg = resolve_style_config(style_name)
    style_font, bold_flag, size_k = _style_font(cfg)
    if font_family:
        bold_flag, size_k = int(cfg.get("bold", 1)), 1.0
    font_name = (font_family or style_font).replace(",", " ")

    primary_col = cfg["primary_color"]
    secondary_col = cfg["secondary_color"]

    # Inject dynamic user-selected colors if provided
    if highlight_color:
        primary_col = html_hex_to_ass_color(highlight_color, default_ass=primary_col)
    if text_color:
        # In Dimmed Karaoke, preserve the translucent grey secondary; otherwise apply text_color
        if cfg != STYLE_CONFIGS["dimmed_karaoke"]:
            secondary_col = html_hex_to_ass_color(text_color, default_ass=secondary_col)

    header = f"""[Script Info]
; Script generated by AutoShorts Subtitle Engine
Title: AutoShorts Subtitles
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{int(round(cfg['font_size'] * font_scale * size_k))},{primary_col},{secondary_col},{cfg['outline_color']},{cfg['back_color']},{bold_flag},{cfg['italic']},0,0,100,100,0,0,{cfg['border_style']},{cfg['outline']},{cfg['shadow']},{cfg['alignment']},{SIDE_MARGIN},{SIDE_MARGIN},{margin_v if margin_v is not None else cfg['margin_v']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    return header


def extract_words_from_input(whisper_input: Union[Dict[str, Any], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Extracts a flat list of normalized words with start and end timestamps."""
    words: List[Dict[str, Any]] = []

    if isinstance(whisper_input, list):
        for item in whisper_input:
            if isinstance(item, dict) and "word" in item:
                words.append({
                    "word": str(item["word"]).strip(),
                    "start": float(item.get("start", 0.0)),
                    "end": float(item.get("end", 0.0)),
                    "speaker": item.get("speaker"),
                })
    elif isinstance(whisper_input, dict):
        if "words" in whisper_input and isinstance(whisper_input["words"], list):
            words = extract_words_from_input(whisper_input["words"])
        elif "segments" in whisper_input and isinstance(whisper_input["segments"], list):
            for seg in whisper_input["segments"]:
                if "words" in seg and seg["words"]:
                    words.extend(extract_words_from_input(seg["words"]))
                else:
                    tokens = seg.get("text", "").strip().split()
                    if tokens:
                        s = float(seg.get("start", 0.0))
                        e = float(seg.get("end", s + 1.0))
                        step = (e - s) / max(1, len(tokens))
                        for idx, tok in enumerate(tokens):
                            words.append({
                                "word": tok,
                                "start": s + idx * step,
                                "end": s + (idx + 1) * step,
                            })

    valid_words = [w for w in words if w["word"]]
    valid_words.sort(key=lambda x: x["start"])
    return valid_words


def clamp_word_timestamps(words: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Timestamp clamping algorithm:
    Iterates through Whisper word timestamps:
    If word[i].end > word[i+1].start, force word[i].end = word[i+1].start.
    Guarantees words never overlap in time.
    """
    if not words:
        return []

    clamped: List[Dict[str, Any]] = [dict(w) for w in words]
    clamped.sort(key=lambda x: x["start"])

    for i in range(len(clamped) - 1):
        curr_w = clamped[i]
        next_w = clamped[i + 1]

        # Enforce word[i].end = word[i+1].start on overlap
        if curr_w["end"] > next_w["start"]:
            curr_w["end"] = next_w["start"]

        # Clamp lower bound
        if curr_w["end"] < curr_w["start"]:
            curr_w["end"] = curr_w["start"]

    if clamped:
        last_w = clamped[-1]
        if last_w["end"] < last_w["start"]:
            last_w["end"] = last_w["start"] + 0.10

    return clamped


def chunk_words_into_lines(
    words: List[Dict[str, Any]],
    words_per_line: int = 3,
    max_char_len: int = 20,
    max_pause_sec: float = 0.60,
) -> List[List[Dict[str, Any]]]:
    """
    Groups words into short, digestible max 3-word chunks for punchy vertical retention.
    Breaks on natural speech pauses (>0.60s) or character limits.
    """
    if not words:
        return []

    lines: List[List[Dict[str, Any]]] = []
    current_line: List[Dict[str, Any]] = []
    current_char_count = 0

    for w in words:
        word_text = w.get("word", "").strip()
        if not word_text:
            continue

        if current_line:
            prev_end = current_line[-1].get("end", 0.0)
            curr_start = w.get("start", 0.0)
            speaker_change = w.get("speaker") is not None and w.get("speaker") != current_line[-1].get("speaker")
            if (curr_start - prev_end) > max_pause_sec or speaker_change:
                lines.append(current_line)
                current_line = []
                current_char_count = 0

        current_line.append(w)
        current_char_count += len(word_text) + 1

        if len(current_line) >= words_per_line or current_char_count >= max_char_len:
            lines.append(current_line)
            current_line = []
            current_char_count = 0

    if current_line:
        lines.append(current_line)

    return lines


def generate_ass_subtitles(
    whisper_data: Any = None,
    output_ass_path: str = "",
    style: str = "hormozi",
    video_width: int = 1080,
    video_height: int = 1920,
    words: Any = None,
    text_color: Optional[str] = None,
    highlight_color: Optional[str] = None,
    **kwargs,
) -> str:
    """
    Converts Whisper word timestamps into a valid SubStation Alpha (.ass) file
    with strict overlap clamping and trending short-form video styles.

    Args:
        whisper_data: Dict with 'words' or 'segments', or list of word dicts.
        output_ass_path: Target path to write the .ass file.
        style: Subtitle style ('hormozi', 'beast_mode', 'educational_pill', 'dimmed_karaoke', etc.).
        video_width: Video canvas width (default: 1080).
        video_height: Video canvas height (default: 1920).
        words: Alternative parameter name for whisper_data.
        text_color: Optional HTML hex for primary text (e.g. #FFFFFF).
        highlight_color: Optional HTML hex for active karaoke word (e.g. #2E7D32 or #FFFF00).

    Returns:
        str: Absolute path of generated .ass file.
    """
    input_data = words if words is not None else whisper_data
    if input_data is None:
        input_data = []
    profanity_censor = bool(kwargs.get("profanity_censor"))
    font_family = kwargs.get("font_family")  # custom font family name (see pipeline/fonts.py)
    margin_v = kwargs.get("margin_v")  # layout-specific caption height (e.g. on the seam of a call layout)
    font_scale = float(kwargs.get("font_scale") or 1.0)  # smaller captions for multi-cam layouts
    speaker_colors = kwargs.get("speaker_colors") or []  # hex per speaker index
    speaker_tags = [html_hex_to_ass_tag_color(c) for c in speaker_colors]

    out_file = Path(output_ass_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    cfg = resolve_style_config(style)
    uppercase = cfg.get("uppercase", True)
    scale_pop = cfg.get("scale_pop", r"\fscx112\fscy112")
    is_emoji_mode = cfg.get("emoji_mode", False)
    is_single_word = cfg.get("word_by_word_single", False)
    is_sentence_mode = cfg.get("sentence_mode", False)
    is_phrase_mode = cfg.get("phrase_mode", False)
    is_fill_mode = cfg.get("fill_mode", False)

    # Resolve inline ASS tag colors (using custom hex if provided)
    active_hl_tag = html_hex_to_ass_tag_color(highlight_color, default_tag=cfg["highlight_color"])
    inactive_base_tag = html_hex_to_ass_tag_color(text_color, default_tag=cfg["base_color"])

    raw_words = extract_words_from_input(input_data)
    if not raw_words:
        logger.warning("No words provided for subtitle generation; writing empty ASS events.")
        header = build_ass_header(style, width=video_width, height=video_height, text_color=text_color, highlight_color=highlight_color, font_family=font_family, margin_v=margin_v, font_scale=font_scale)
        out_file.write_text(header, encoding="utf-8")
        return str(out_file)

    # 1. Clean words and apply casing + emoji detection
    clean_words = []
    for w in raw_words:
        txt = w["word"].strip()
        txt = txt.replace("{", "").replace("}", "").replace("\\", "")
        if not txt:
            continue

        if profanity_censor:
            from pipeline.profanity import is_profane, mask
            if is_profane(txt):
                txt = mask(txt)

        # Optional Emoji Auto keyword augmentation
        if is_emoji_mode:
            clean_token = re.sub(r"[^\w]", "", txt.lower())
            if clean_token in EMOJI_KEYWORD_MAP:
                txt = f"{txt} {EMOJI_KEYWORD_MAP[clean_token]}"

        clean_words.append({
            "word": txt.upper() if uppercase else txt,
            "start": max(0.0, float(w.get("start", 0.0))),
            "end": max(0.0, float(w.get("end", 0.0))),
            "speaker": w.get("speaker"),
        })

    # 2. Strict timestamp clamping across all words (word[i].end = word[i+1].start on overlap)
    clamped_words = clamp_word_timestamps(clean_words)

    # 3. Chunk words into sequential lines
    if is_single_word:
        # One Word at a time: single word per line
        lines = [[w] for w in clamped_words]
    elif is_phrase_mode:
        # Streamer Phrases: a spoken phrase (up to 8 words / 34 characters, two lines at most),
        # ending early after . ! ? or a comma once it has 4+ words, or at a pause.
        lines = []
        for chunk in chunk_words_into_lines(clamped_words, words_per_line=8, max_char_len=34, max_pause_sec=0.55):
            cur: List[Dict[str, Any]] = []
            for w in chunk:
                cur.append(w)
                t = w["word"].rstrip()
                if t.endswith((".", "!", "?")) or (t.endswith(",") and len(cur) >= 4):
                    lines.append(cur)
                    cur = []
            if cur:
                lines.append(cur)
    elif is_sentence_mode:
        # Sentence Box: 7-8 words per line
        lines = chunk_words_into_lines(clamped_words, words_per_line=7, max_char_len=38, max_pause_sec=0.80)
    else:
        # Standard: max 3 words on screen
        lines = chunk_words_into_lines(clamped_words, words_per_line=3, max_char_len=18, max_pause_sec=0.65)

    # 4. Generate sequential dialogue events with zero millisecond bleed
    raw_events: List[Dict[str, Any]] = []

    for l_idx, line in enumerate(lines):
        if not line:
            continue

        next_line_start = lines[l_idx + 1][0]["start"] if (l_idx + 1 < len(lines) and lines[l_idx + 1]) else None

        # Sentence chunk End time strictly matches the end time of its final word
        # with zero millisecond bleed into the next sentence block
        line_final_end = line[-1]["end"]
        if next_line_start is not None and line_final_end > next_line_start:
            line_final_end = next_line_start
            line[-1]["end"] = next_line_start

        # Iterate active words in this sentence chunk
        for idx, active_word in enumerate(line):
            w_start = active_word["start"]

            if idx + 1 < len(line):
                # Within line: active until next word starts
                w_end = min(line[idx + 1]["start"], active_word["end"] if active_word["end"] > w_start else line[idx + 1]["start"])
            else:
                # Final word of sentence chunk: exactly line_final_end, zero bleed
                w_end = line_final_end

            # Guard against zero or inverted durations
            if w_end <= w_start:
                w_end = w_start + 0.08
            if next_line_start is not None and w_end > next_line_start:
                w_end = next_line_start

            if w_end <= w_start:
                continue

            # Build line text with karaoke durations and active highlight
            line_parts = []
            for j, w in enumerate(line):
                w_text = w["word"]
                dur_cs = max(1, int(round((w["end"] - w["start"]) * 100)))

                spk = w.get("speaker")
                if spk is not None and speaker_tags:
                    # Several people talking: the whole line in that speaker's colour, the word
                    # being spoken in white with the pop.
                    colour = speaker_tags[spk % len(speaker_tags)]
                    if j == idx:
                        line_parts.append(f"{{\\c&HFFFFFF&{scale_pop}}}{w_text}{{\\r}}")
                    else:
                        line_parts.append(f"{{\\c{colour}}}{w_text}{{\\r}}")
                elif is_fill_mode:
                    # Spoken so far in the highlight colour, the rest still white
                    tag = active_hl_tag if j <= idx else inactive_base_tag
                    line_parts.append(f"{{\\c{tag}}}{w_text}{{\\r}}")
                elif j == idx:
                    # Active word: Highlight color + scale pop
                    line_parts.append(f"{{\\c{active_hl_tag}{scale_pop}}}{w_text}{{\\r}}")
                else:
                    # Inactive word: Base color
                    line_parts.append(f"{{\\c{inactive_base_tag}}}{w_text}{{\\r}}")

            line_text = " ".join(line_parts)
            raw_events.append({
                "start": w_start,
                "end": w_end,
                "text": line_text,
            })

    # 5. Final sequential boundary enforcement: ensure event[k].end <= event[k+1].start
    for k in range(len(raw_events) - 1):
        if raw_events[k]["end"] > raw_events[k + 1]["start"]:
            raw_events[k]["end"] = raw_events[k + 1]["start"]

    dialogue_lines: List[str] = []
    for ev in raw_events:
        if ev["end"] <= ev["start"]:
            continue
        start_str = format_ass_time(ev["start"])
        end_str = format_ass_time(ev["end"])
        dialogue_lines.append(
            f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{ev['text']}"
        )

    header = build_ass_header(
        style_name=style,
        width=video_width,
        height=video_height,
        text_color=text_color,
        highlight_color=highlight_color,
        font_family=font_family,
        margin_v=margin_v,
        font_scale=font_scale,
    )
    content = header + "\n".join(dialogue_lines) + "\n"

    out_file.write_text(content, encoding="utf-8")
    logger.info(
        f"Generated ASS subtitles ({cfg['name']}): {out_file.name} "
        f"({len(dialogue_lines)} sequential non-overlapping events)"
    )
    return str(out_file)
