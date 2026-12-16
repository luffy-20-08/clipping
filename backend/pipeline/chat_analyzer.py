"""
Chat Reaction Clipping Engine for AutoShorts Pipeline.

Parses Twitch & YouTube VOD chat logs (JSON or raw timestamped text) and detects
emotional reaction/hype spikes (e.g. 'LMAO', 'LOL', 'W', 'OMEGALUL', 'Pog', 'KEKW').
Applies a time-shift window (T - 25s to T + 5s) to capture the build-up and the reaction.
"""

import json
import logging
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple, Union

logger = logging.getLogger("autoshorts.chat_analyzer")

# High-impact hype and reaction keywords (case-insensitive)
HYPE_KEYWORDS = {
    # Laughs
    "lmao": 1.5,
    "lol": 1.0,
    "omegalul": 2.0,
    "kekw": 2.0,
    "lmfao": 1.5,
    "haha": 1.0,
    "hahaha": 1.2,
    "lul": 1.2,
    "xd": 1.0,
    "dead": 1.0,
    # Hype & Celebrations
    "w": 1.2,
    "pog": 1.8,
    "poggers": 2.0,
    "pogu": 1.8,
    "sheesh": 1.5,
    "letsgo": 1.5,
    "let's go": 1.5,
    "goat": 1.5,
    "insane": 1.5,
    "holy": 1.2,
    "omg": 1.2,
    "clutch": 1.8,
    "fire": 1.2,
    "gg": 1.0,
    # Shock & Reactions
    "wtf": 1.5,
    "what": 1.0,
    "yoooo": 1.5,
    "brooo": 1.5,
    "no way": 1.8,
    "noway": 1.8,
    "clip it": 2.0,
    "clip": 1.5,
    "rip": 1.0,
    "monkas": 1.5,
}


def parse_timestamp_string(ts_str: str) -> Optional[float]:
    """
    Parses various timestamp representations into seconds.
    Examples:
        '01:24:05' -> 5045.0
        '24:05.5' -> 1445.5
        '124.5' -> 124.5
        '[01:24:05]' -> 5045.0
    """
    cleaned = ts_str.strip().strip("[]()<>{}: ")
    # Direct float / int
    try:
        return float(cleaned)
    except ValueError:
        pass

    # HH:MM:SS or MM:SS
    parts = cleaned.split(":")
    try:
        if len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        elif len(parts) == 2:
            return float(parts[0]) * 60 + float(parts[1])
    except ValueError:
        pass

    return None


def parse_chat_messages(file_path: str) -> List[Dict[str, Any]]:
    """
    Parses chat log file into structured messages: [{'timestamp': float, 'text': str, 'author': str}]
    Supports:
    1. Twitch Downloader JSON format ({"comments": [{"content_offset_seconds": 12.5, "message": {"body": "..."}}]})
    2. YouTube Chat Downloader JSON ([{"time_in_seconds": 12.5, "message": "..."}])
    3. Generic list of dicts ([{"timestamp": 12.5, "text": "..."}])
    4. Raw text lines ([01:24:05] User: Message or 01:24:05 User: Message)
    """
    path = Path(file_path)
    if not path.exists():
        logger.warning(f"Chat log file does not exist: {file_path}")
        return []

    content = path.read_text(encoding="utf-8", errors="replace")
    messages: List[Dict[str, Any]] = []

    # 1. Try parsing as JSON
    try:
        data = json.loads(content)
        if isinstance(data, dict):
            # Twitch Downloader style: {"comments": [...]}
            if "comments" in data and isinstance(data["comments"], list):
                for c in data["comments"]:
                    t = float(c.get("content_offset_seconds", 0.0))
                    msg_body = ""
                    if isinstance(c.get("message"), dict):
                        msg_body = c["message"].get("body", "")
                    elif isinstance(c.get("message"), str):
                        msg_body = c["message"]
                    author = c.get("commenter", {}).get("display_name", "Viewer")
                    if msg_body:
                        messages.append({"timestamp": t, "text": msg_body, "author": author})
            elif "messages" in data and isinstance(data["messages"], list):
                for m in data["messages"]:
                    t = float(m.get("timestamp", m.get("time", 0.0)))
                    txt = m.get("text", m.get("message", ""))
                    if txt:
                        messages.append({"timestamp": t, "text": txt, "author": m.get("author", "Viewer")})

        elif isinstance(data, list):
            # YouTube chat or generic list
            for item in data:
                if not isinstance(item, dict):
                    continue
                t = None
                for key in ("time_in_seconds", "timestamp", "time_offset", "time", "offset"):
                    if key in item:
                        try:
                            t = float(item[key])
                            break
                        except (ValueError, TypeError):
                            pass
                if t is None and "time_text" in item:
                    t = parse_timestamp_string(str(item["time_text"]))

                txt = item.get("message", item.get("text", item.get("body", "")))
                author = item.get("author", item.get("user", "Viewer"))
                if t is not None and txt:
                    messages.append({"timestamp": float(t), "text": str(txt), "author": str(author)})

        if messages:
            logger.info(f"Parsed {len(messages)} chat messages from JSON: {path.name}")
            messages.sort(key=lambda x: x["timestamp"])
            return messages

    except json.JSONDecodeError:
        pass

    # 2. Parse raw text lines
    # Matches patterns like: [01:23:45] Username: Message or (124.5) User: Message
    line_regex = re.compile(r'^[\[\(\<]?([0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)[\]\)\>]?\s*[-:]?\s*([^:]+?)?:\s*(.*)$')

    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue

        match = line_regex.match(line)
        if match:
            ts_str, author, txt = match.groups()
            t = parse_timestamp_string(ts_str)
            if t is not None and txt:
                messages.append({
                    "timestamp": t,
                    "text": txt.strip(),
                    "author": (author or "Viewer").strip(),
                })
        else:
            # Fallback: check if line starts with timestamp
            parts = line.split(maxsplit=2)
            if parts:
                t = parse_timestamp_string(parts[0])
                if t is not None:
                    txt = " ".join(parts[1:])
                    messages.append({"timestamp": t, "text": txt, "author": "Viewer"})

    messages.sort(key=lambda x: x["timestamp"])
    logger.info(f"Parsed {len(messages)} chat messages from text: {path.name}")
    return messages


def score_message_hype(text: str) -> Tuple[float, List[str]]:
    """
    Computes a hype score for a single chat message based on reaction keywords and emotes.
    Returns (score, list_of_matched_keywords).
    """
    words = re.findall(r'\b[a-zA-Z\']+\b', text.lower())
    score = 0.0
    matched = []

    for w in words:
        if w in HYPE_KEYWORDS:
            weight = HYPE_KEYWORDS[w]
            score += weight
            matched.append(w.upper())

    # Emote spam bonus (e.g. repeated words like 'LMAO LMAO LMAO' or 'W W W')
    if len(words) >= 3 and len(set(words)) == 1 and words[0] in HYPE_KEYWORDS:
        score *= 1.5

    # Caps lock intensity bonus
    if len(text) > 4 and text.isupper():
        score *= 1.25

    return score, matched


def detect_chat_reaction_spikes(
    messages: List[Dict[str, Any]],
    total_video_duration: float,
    window_duration: float = 12.0,
    step_size: float = 2.0,
    clip_count: int = 3,
) -> List[Dict[str, Any]]:
    """
    Sliding window algorithm to detect reaction spikes in chat activity.
    
    When a spike occurs at timestamp T:
    - Chat reacts after the event happens.
    - Cliping window: starts at (T - 25s) and ends at (T + 5s) to capture the build-up and reaction!
    """
    if not messages:
        return []

    max_chat_time = max(m["timestamp"] for m in messages)
    effective_duration = max(total_video_duration, max_chat_time)

    # 1. Slide window across timeline
    window_scores: List[Dict[str, Any]] = []
    current_time = 0.0

    while current_time + window_duration <= effective_duration:
        w_start = current_time
        w_end = current_time + window_duration

        # Messages within this sliding window
        window_msgs = [m for m in messages if w_start <= m["timestamp"] < w_end]

        hype_score = 0.0
        keyword_counts: Dict[str, int] = {}

        for m in window_msgs:
            s, matched = score_message_hype(m["text"])
            hype_score += (s + 0.2)  # 0.2 base message volume weight
            for kw in matched:
                keyword_counts[kw] = keyword_counts.get(kw, 0) + 1

        # Peak timestamp within this window (weighted centroid of hype)
        peak_timestamp = w_start + (window_duration / 2.0)
        if window_msgs:
            # Find message timestamp with highest hype
            best_msg = max(window_msgs, key=lambda m: score_message_hype(m["text"])[0], default=None)
            if best_msg:
                peak_timestamp = best_msg["timestamp"]

        top_emotes = sorted(keyword_counts.items(), key=lambda x: x[1], reverse=True)[:3]
        top_emotes_str = " ".join([f"{k}x{v}" for k, v in top_emotes]) if top_emotes else "Hype"

        window_scores.append({
            "window_start": w_start,
            "window_end": w_end,
            "peak_timestamp": peak_timestamp,
            "message_count": len(window_msgs),
            "hype_score": round(hype_score, 2),
            "top_emotes": top_emotes_str,
            "top_keywords": [k for k, _ in top_emotes],
        })

        current_time += step_size

    if not window_scores:
        return []

    # 2. Sort by hype score
    window_scores.sort(key=lambda x: x["hype_score"], reverse=True)

    # 3. Apply Time Shift (T - 25s to T + 5s) and NMS to deduplicate
    selected_clips: List[Dict[str, Any]] = []

    for win in window_scores:
        if len(selected_clips) >= clip_count:
            break

        peak_t = win["peak_timestamp"]

        # Time shift: capture 25s build-up before chat reaction, and 5s after reaction
        clip_start = max(0.0, peak_t - 25.0)
        clip_end = min(effective_duration, peak_t + 5.0)
        clip_dur = clip_end - clip_start

        # Ensure clip is at least 15s
        if clip_dur < 15.0:
            clip_end = min(effective_duration, clip_start + 30.0)
            clip_dur = clip_end - clip_start

        # Check overlap with existing selected clips (allow max 8s overlap)
        overlap = False
        for sel in selected_clips:
            overlap_dur = max(0.0, min(clip_end, sel["end"]) - max(clip_start, sel["start"]))
            if overlap_dur > 8.0:
                overlap = True
                break

        if not overlap and win["hype_score"] > 0:
            top_kw = win["top_keywords"][0] if win["top_keywords"] else "HYPE"
            title = f"Chat Reaction: {top_kw} ({win['top_emotes']})"

            selected_clips.append({
                "clip_index": len(selected_clips) + 1,
                "start": round(clip_start, 2),
                "end": round(clip_end, 2),
                "duration": round(clip_dur, 2),
                "peak_timestamp": round(peak_t, 2),
                "score": min(10.0, round(5.0 + (win["hype_score"] / 10.0), 1)),
                "title": title,
                "chat_spike": {
                    "peak_time": round(peak_t, 2),
                    "message_count": win["message_count"],
                    "hype_score": win["hype_score"],
                    "top_emotes": win["top_emotes"],
                },
                "source": "chat_reaction",
            })

    selected_clips.sort(key=lambda x: x["start"])
    for i, c in enumerate(selected_clips):
        c["clip_index"] = i + 1

    logger.info(f"Chat reaction engine identified {len(selected_clips)} viral reaction clips.")
    return selected_clips
