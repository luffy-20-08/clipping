"""
Live chat capture for currently-live YouTube, Twitch and Kick streams.

Every collector runs in a background thread and appends ChatMessage objects stamped with
wall-clock UNIX time, so chat lines up with the live recorder's segments (which are also
named by wall-clock time). No platform login is needed:

- YouTube: yt-dlp's live_chat "subtitle" downloader in a subprocess; we tail its JSON-lines file.
- Twitch:  anonymous IRC (justinfan nick) on irc.chat.twitch.tv:6667.
- Kick:    Pusher websocket when KICK_PUSHER_KEY is configured, otherwise polling the public
           /api/v2/channels/<id>/messages endpoint (latest 25 messages) every ~1.5 s.
"""

import json
import logging
import os
import random
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("autoshorts.live_chat")

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0 Safari/537.36"
)


@dataclass
class ChatMessage:
    ts: float  # wall-clock UNIX seconds
    text: str
    author: str


def detect_platform(url: str) -> Optional[str]:
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("youtube.com") or host.endswith("youtu.be"):
        return "youtube"
    if host.endswith("twitch.tv"):
        return "twitch"
    if host.endswith("kick.com"):
        return "kick"
    return None


def _channel_slug(url: str) -> str:
    """First path segment: twitch.tv/<name>, kick.com/<name>."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    if not parts:
        raise ValueError(f"Could not find a channel name in URL: {url}")
    return parts[0].lower()


def server_clock_offset(url: str) -> float:
    """
    Seconds this PC's clock is ahead of the platform's servers (HTTP Date header, ~1 s precision).
    Server-stamped chat must be shifted by this to line up with locally-timed video segments;
    a PC clock that is a minute off would otherwise misplace every clip by a minute.
    """
    try:
        host = urlparse(url).hostname or ""
        t0 = time.time()
        r = httpx.head(f"https://{host}/", headers={"User-Agent": BROWSER_UA}, timeout=10, follow_redirects=False)
        local_mid = (t0 + time.time()) / 2
        server = parsedate_to_datetime(r.headers["date"]).timestamp() + 0.5  # Date is truncated to the second
        offset = local_mid - server
        return offset if abs(offset) >= 1.5 else 0.0
    except Exception as e:
        logger.debug(f"[Chat] Clock offset check failed: {e}")
        return 0.0


class LiveChatCollector:
    """Base class: thread-safe message buffer plus start/stop lifecycle."""

    platform = "unknown"
    display_name = "Chat"
    # True when message timestamps come from the platform's servers (need clock correction).
    server_timestamps = False
    # How long after a message is posted it may still show up here. The spike detector waits
    # this long before judging a moment, so late messages are not missed.
    delivery_delay_sec = 3.0

    def __init__(self, url: str):
        self.url = url
        self._messages: List[ChatMessage] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.connected = False
        self.error: Optional[str] = None  # last error; fatal only if never connected
        self.clock_offset = 0.0  # added to server timestamps to convert them to this PC's clock

    # -- public API ---------------------------------------------------------
    def start(self) -> None:
        if self.server_timestamps:
            self.clock_offset = server_clock_offset(self.url)
            if self.clock_offset:
                logger.warning(f"[Chat:{self.platform}] This PC's clock is {self.clock_offset:+.1f}s off "
                               f"from {self.display_name}'s servers; correcting chat timestamps.")
        self._thread = threading.Thread(target=self._run_safe, name=f"chat-{self.platform}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._on_stop()
        if self._thread:
            self._thread.join(timeout=10)

    def snapshot(self) -> List[ChatMessage]:
        with self._lock:
            return list(self._messages)

    def since(self, ts: float) -> List[ChatMessage]:
        """Messages with timestamp >= ts. Walks back from the end so long streams stay cheap."""
        with self._lock:
            i = len(self._messages)
            # small slack: platform timestamps can arrive slightly out of order
            while i > 0 and self._messages[i - 1].ts >= ts - 30:
                i -= 1
            return [m for m in self._messages[i:] if m.ts >= ts]

    def count(self) -> int:
        with self._lock:
            return len(self._messages)

    # -- helpers for subclasses ----------------------------------------------
    def _add(self, ts: float, text: str, author: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.server_timestamps:
            ts += self.clock_offset
        with self._lock:
            self._messages.append(ChatMessage(ts=ts, text=text, author=author or "viewer"))

    def _run_safe(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                self._run()
                if self._stop.is_set():
                    return
                logger.info(f"[Chat:{self.platform}] Connection ended; reconnecting...")
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
                logger.warning(f"[Chat:{self.platform}] {self.error}; retrying in {backoff:.0f}s")
            self._stop.wait(backoff)
            backoff = min(30.0, backoff * 2)

    def _run(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def _on_stop(self) -> None:
        pass


class YouTubeLiveChat(LiveChatCollector):
    platform = "youtube"
    display_name = "YouTube"
    server_timestamps = True
    delivery_delay_sec = 45.0  # yt-dlp follows chat in batches; measured ~18 s median, up to ~55 s

    def __init__(self, url: str, work_dir: Path, cookies_file: Optional[str] = None,
                 cookies_from_browser: Optional[str] = None):
        super().__init__(url)
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.cookies_file = cookies_file
        # The same YouTube sign-in as the video: without it YouTube's bot check blocks the chat too.
        self.cookies_from_browser = cookies_from_browser
        self._proc: Optional[subprocess.Popen] = None

    def _on_stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def _run(self) -> None:
        # Fresh file per connection: yt-dlp skips a run whose output already exists
        # ("already downloaded"), which would silently stop chat after any reconnect.
        self._attempt = getattr(self, "_attempt", 0) + 1
        stem = f"chat_{int(time.time())}_{self._attempt}"
        out_tmpl = str(self.work_dir / f"{stem}.%(ext)s")
        cmd = [
            sys.executable, "-m", "yt_dlp",
            "--skip-download", "--write-subs", "--sub-langs", "live_chat",
            "--no-part", "--quiet", "--no-warnings",
            "-o", out_tmpl,
        ]
        try:
            from pipeline.downloader import DETECTED_JS_RUNTIMES
            if DETECTED_JS_RUNTIMES:
                cmd += ["--js-runtimes", ",".join(DETECTED_JS_RUNTIMES.keys())]
        except Exception:
            pass
        if self.cookies_file and Path(self.cookies_file).is_file():
            cmd += ["--cookies", self.cookies_file]
        elif self.cookies_from_browser and str(self.cookies_from_browser).lower() not in ("none", "off", "false", ""):
            cmd += ["--cookies-from-browser", str(self.cookies_from_browser)]
        cmd.append(self.url)

        chat_file = self.work_dir / f"{stem}.live_chat.json"
        offset = 0
        log_path = self.work_dir / "yt_dlp_chat.log"
        with open(log_path, "ab") as log:  # file, not a pipe: an unread pipe can fill and stall yt-dlp
            self._proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        logger.info(f"[Chat:youtube] Following live chat via yt-dlp (pid {self._proc.pid})")
        pending = b""
        while not self._stop.is_set():
            if chat_file.exists():
                # Reopen each poll so yt-dlp is never blocked from writing/renaming on Windows.
                with open(chat_file, "rb") as fh:
                    fh.seek(offset)
                    data = fh.read()
                offset += len(data)
                pending += data
                *lines, pending = pending.split(b"\n")
                for line in lines:
                    self._parse_line(line)
            if self._proc.poll() is not None:
                err = log_path.read_bytes()[-600:].decode("utf-8", "replace").strip()
                if err and self._proc.returncode != 0:
                    raise RuntimeError(err.splitlines()[-1][:300])
                return
            self._stop.wait(1.0)

    def _parse_line(self, line: bytes) -> None:
        line = line.strip()
        if not line:
            return
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            return
        self.connected = True
        actions = (obj.get("replayChatItemAction") or {}).get("actions") or []
        for act in actions:
            item = (act.get("addChatItemAction") or {}).get("item") or {}
            r = item.get("liveChatTextMessageRenderer")
            if not r:
                continue
            parts = []
            for run in (r.get("message") or {}).get("runs", []):
                if "text" in run:
                    parts.append(run["text"])
                elif "emoji" in run:
                    em = run["emoji"]
                    eid = em.get("emojiId", "")
                    # Unicode emojis use the character itself as id; custom ones get a :shortcut:
                    parts.append(eid if len(eid) <= 8 else ((em.get("shortcuts") or [eid])[0]))
            try:
                ts = int(r.get("timestampUsec")) / 1_000_000
            except (TypeError, ValueError):
                ts = time.time()
            author = (r.get("authorName") or {}).get("simpleText", "viewer")
            self._add(ts, " ".join(parts), author)


class TwitchLiveChat(LiveChatCollector):
    platform = "twitch"
    display_name = "Twitch"
    delivery_delay_sec = 3.0  # IRC pushes instantly; stamped on arrival with this PC's clock

    def __init__(self, url: str):
        super().__init__(url)
        self.channel = _channel_slug(url)
        self._sock: Optional[socket.socket] = None

    def _on_stop(self) -> None:
        try:
            if self._sock:
                self._sock.close()
        except Exception:
            pass

    def _run(self) -> None:
        nick = f"justinfan{random.randint(10000, 99999)}"
        self._sock = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=15)
        self._sock.sendall(f"NICK {nick}\r\nJOIN #{self.channel}\r\n".encode())
        self._sock.settimeout(2.0)
        logger.info(f"[Chat:twitch] Joined #{self.channel} anonymously")
        self.connected = True
        buf = b""
        last_rx = time.time()
        while not self._stop.is_set():
            try:
                data = self._sock.recv(65536)
            except socket.timeout:
                if time.time() - last_rx > 330:  # Twitch PINGs every ~5 min
                    raise ConnectionError("no data from Twitch IRC for 330s")
                continue
            if not data:
                raise ConnectionError("Twitch IRC closed the connection")
            last_rx = time.time()
            buf += data
            *lines, buf = buf.split(b"\r\n")
            for raw in lines:
                line = raw.decode("utf-8", "replace")
                if line.startswith("PING"):
                    self._sock.sendall(b"PONG :tmi.twitch.tv\r\n")
                    continue
                # :nick!nick@nick.tmi.twitch.tv PRIVMSG #chan :message
                m = re.match(r"^:([^!]+)![^ ]+ PRIVMSG #[^ ]+ :(.*)$", line)
                if m:
                    self._add(time.time(), m.group(2), m.group(1))


class KickLiveChat(LiveChatCollector):
    platform = "kick"
    display_name = "Kick"
    server_timestamps = True
    delivery_delay_sec = 12.0  # 1.5 s polling + 1 s timestamp precision; measured ~6-11 s

    def __init__(self, url: str):
        super().__init__(url)
        self.slug = _channel_slug(url)
        self.pusher_key = os.getenv("KICK_PUSHER_KEY", "").strip()
        self.pusher_cluster = os.getenv("KICK_PUSHER_CLUSTER", "us2").strip()
        self._client = httpx.Client(headers={"User-Agent": BROWSER_UA, "Accept": "application/json"}, timeout=15)
        self._seen: set = set()

    def _channel_ids(self):
        r = self._client.get(f"https://kick.com/api/v2/channels/{self.slug}")
        r.raise_for_status()
        j = r.json()
        return j["id"], (j.get("chatroom") or {}).get("id")

    def _run(self) -> None:
        channel_id, chatroom_id = self._channel_ids()
        if self.pusher_key and chatroom_id:
            try:
                return self._run_pusher(chatroom_id)
            except Exception as e:
                logger.warning(f"[Chat:kick] Pusher websocket failed ({e}); falling back to polling")
        self._run_poll(channel_id)

    def _record(self, msg: dict) -> None:
        mid = msg.get("id")
        if mid in self._seen:
            return
        self._seen.add(mid)
        ts = time.time()
        created = msg.get("created_at")
        if created:
            try:
                ts = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        self._add(ts, msg.get("content", ""), (msg.get("sender") or {}).get("username", "viewer"))

    def _run_poll(self, channel_id: int) -> None:
        logger.info(f"[Chat:kick] Polling chat for '{self.slug}' (channel {channel_id})")
        first = True
        while not self._stop.is_set():
            r = self._client.get(f"https://kick.com/api/v2/channels/{channel_id}/messages")
            r.raise_for_status()
            msgs = ((r.json() or {}).get("data") or {}).get("messages") or []
            self.connected = True
            if first:
                # Only mark the backlog as seen so it does not count as a burst right now.
                self._seen.update(m.get("id") for m in msgs)
                first = False
            else:
                for m in reversed(msgs):  # API returns newest first
                    self._record(m)
            if len(self._seen) > 20000:
                self._seen = set(list(self._seen)[-5000:])
            self._stop.wait(1.5)

    def _run_pusher(self, chatroom_id: int) -> None:
        from websockets.sync.client import connect

        url = (f"wss://ws-{self.pusher_cluster}.pusher.com/app/{self.pusher_key}"
               "?protocol=7&client=js&version=8.4.0&flash=false")
        with connect(url, open_timeout=10) as ws:
            hello = json.loads(ws.recv(timeout=10))
            if hello.get("event") != "pusher:connection_established":
                raise ConnectionError(str(hello)[:200])
            ws.send(json.dumps({"event": "pusher:subscribe",
                                "data": {"auth": "", "channel": f"chatrooms.{chatroom_id}.v2"}}))
            logger.info(f"[Chat:kick] Subscribed to chatroom {chatroom_id} via Pusher")
            self.connected = True
            while not self._stop.is_set():
                try:
                    m = json.loads(ws.recv(timeout=2))
                except TimeoutError:
                    continue
                ev = m.get("event", "")
                if ev == "pusher:ping":
                    ws.send(json.dumps({"event": "pusher:pong", "data": {}}))
                elif ev.endswith("ChatMessageEvent"):
                    self._record(json.loads(m.get("data") or "{}"))


def create_chat_collector(url: str, work_dir: Path, cookies_file: Optional[str] = None,
                          cookies_from_browser: Optional[str] = None) -> LiveChatCollector:
    platform = detect_platform(url)
    if platform == "youtube":
        return YouTubeLiveChat(url, work_dir, cookies_file, cookies_from_browser)
    if platform == "twitch":
        return TwitchLiveChat(url)
    if platform == "kick":
        return KickLiveChat(url)
    raise ValueError("Live chat clipping supports YouTube, Twitch and Kick URLs only.")
