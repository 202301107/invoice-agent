"""Keeps us inside the provider's limits, and remembers usage between runs.

Every request is one line in a file. The daily count covers the last 24 hours, which is the
safe reading of "per day" because the provider does not say when its day starts.
"""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

from invoice_agent.config import Limits

MINUTE = 60
DAY = 24 * 60 * 60


class DailyLimitReached(RuntimeError):
    """Stop now and continue another day. This is never a wrong answer."""


class Quota:
    def __init__(
        self,
        file: Path,
        limits: Limits,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.file = file
        self.limits = limits
        self.now = now
        self.sleep = sleep
        # Per model: tokens left this minute, and when the provider told us so.
        self.tokens_left: dict[str, tuple[int, float]] = {}
        self.lock = threading.Lock()  # two models can run at once and share the file

    def used(self, model: str, seconds: float) -> tuple[int, int, float]:
        """Requests, tokens and the time of the oldest request in the last few seconds."""
        if not self.file.exists():
            return 0, 0, self.now()
        with self.lock:
            lines = self.file.read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines]
        start = self.now() - seconds
        rows = [row for row in rows if row["model"] == model and row["time"] > start]
        tokens = sum(row["tokens"] for row in rows)
        return len(rows), tokens, min((row["time"] for row in rows), default=self.now())

    def wait_for_room(self, model: str, tokens_needed: int) -> None:
        """Wait until the next request fits this minute. Raise if it does not fit today."""
        requests, tokens, _ = self.used(model, DAY)
        share = self.limits.stop_at
        if (
            requests + 1 > share * self.limits.requests_per_day
            or tokens + tokens_needed > share * self.limits.tokens_per_day
        ):
            raise DailyLimitReached(
                f"{model} has used {requests} requests and {tokens} tokens in 24 hours. "
                f"We stop at {share:.0%} of the daily limit. Run this again later to continue."
            )

        recent, _, oldest = self.used(model, MINUTE)
        if recent >= self.limits.requests_per_minute:
            self.sleep(oldest + MINUTE - self.now() + 1)

        if model in self.tokens_left:
            # The allowance refills steadily, so work out how much has come back by now.
            left, seen_at = self.tokens_left[model]
            per_second = self.limits.tokens_per_minute / MINUTE
            left += (self.now() - seen_at) * per_second
            missing = min(tokens_needed, self.limits.tokens_per_minute) - left
            if missing > 0:
                self.sleep(missing / per_second + 1)

    def record(
        self, model: str, tokens: int, headers: dict[str, str], error: str | None = None
    ) -> None:
        """Save one request. A failed one is saved too, with the reason."""
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, open(self.file, "a", encoding="utf-8") as f:
            row = {"time": self.now(), "model": model, "tokens": tokens, "error": error}
            f.write(json.dumps(row) + "\n")
        if "x-ratelimit-remaining-tokens" in headers:
            left = int(headers["x-ratelimit-remaining-tokens"])
            self.tokens_left[model] = (left, self.now())
