"""
Local SaaS Token Tracking System for AutoShorts.

Simulates a modern SaaS credit/token consumption engine locally:
- Starts with an initial quota of 50,000 free tokens.
- Calculates consumption based on:
  - Video duration analyzed: 5 tokens/second (300 tokens/minute)
  - Words transcribed by Whisper: 2 tokens/word
  - Vertical 9:16 clips rendered: 350 tokens/clip
- Persists user balance in backend/storage/user_tokens.json.
- Allows 1-click free refill to mimic an unlimited sandbox tier.
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, Tuple

from core.config import STORAGE_DIR

logger = logging.getLogger("autoshorts.tokens")

TOKEN_FILE = STORAGE_DIR / "user_tokens.json"
INITIAL_TOKEN_QUOTA = 50_000


class TokenTracker:
    def __init__(self, token_file: Path = TOKEN_FILE, default_quota: int = INITIAL_TOKEN_QUOTA):
        self.token_file = token_file
        self.default_quota = default_quota
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        """Initializes token file if not present or empty."""
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.token_file.exists() or self.token_file.stat().st_size == 0:
            data = {
                "tokens_remaining": self.default_quota,
                "total_allocated": self.default_quota,
                "tokens_used_total": 0,
                "jobs_processed": 0,
            }
            self._save(data)

    def _load(self) -> Dict[str, Any]:
        try:
            if self.token_file.exists() and self.token_file.stat().st_size > 0:
                return json.loads(self.token_file.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning(f"Failed to load token file: {e}")
        return {
            "tokens_remaining": self.default_quota,
            "total_allocated": self.default_quota,
            "tokens_used_total": 0,
            "jobs_processed": 0,
        }

    def _save(self, data: Dict[str, Any]) -> None:
        try:
            self.token_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to save token file: {e}")

    def get_status(self) -> Dict[str, Any]:
        """Returns current token quota and usage statistics."""
        return self._load()

    def calculate_cost(
        self,
        video_duration_sec: float,
        words_count: int,
        clip_count: int,
    ) -> Dict[str, int]:
        """
        Calculates simulated token cost for a job:
        - 5 tokens per second of video analyzed
        - 2 tokens per transcribed word
        - 350 tokens per rendered clip
        """
        dur_cost = int(max(10.0, video_duration_sec) * 5)
        words_cost = int(max(0, words_count) * 2)
        clip_cost = int(max(1, clip_count) * 350)
        total_cost = dur_cost + words_cost + clip_cost

        return {
            "duration_tokens": dur_cost,
            "transcription_tokens": words_cost,
            "rendering_tokens": clip_cost,
            "total_tokens": total_cost,
            "per_clip_tokens": int(total_cost // max(1, clip_count)),
        }

    def deduct(self, amount: int) -> Tuple[int, int]:
        """
        Deducts tokens from balance.
        Returns: (tokens_used, tokens_remaining)
        """
        data = self._load()
        cur_remaining = data.get("tokens_remaining", self.default_quota)
        used_total = data.get("tokens_used_total", 0)
        jobs = data.get("jobs_processed", 0)

        new_remaining = max(0, cur_remaining - amount)
        data["tokens_remaining"] = new_remaining
        data["tokens_used_total"] = used_total + amount
        data["jobs_processed"] = jobs + 1

        self._save(data)
        logger.info(f"Tokens deducted: -{amount}. Remaining: {new_remaining}")
        return amount, new_remaining

    def refill(self, amount: int = INITIAL_TOKEN_QUOTA) -> Dict[str, Any]:
        """Refills balance back to quota (free unlimited local tier)."""
        data = self._load()
        data["tokens_remaining"] = data.get("tokens_remaining", 0) + amount
        data["total_allocated"] = data.get("total_allocated", 0) + amount
        self._save(data)
        logger.info(f"Tokens refilled: +{amount}. New remaining: {data['tokens_remaining']}")
        return data


# Global singleton tracker
token_tracker = TokenTracker()
