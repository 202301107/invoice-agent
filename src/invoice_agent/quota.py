"""Keeps us inside the provider's limits and our budget, and remembers usage between runs.

Every request is one line in a file, with its tokens and its cost.
"""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

from invoice_agent.config import Limits

MINUTE = 60


class StopRun(RuntimeError):
    """Stop now and continue later. This is never a wrong answer."""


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
        self.out_of_requests: dict[str, float] = {}  # per model: when the provider said so
        self.lock = threading.Lock()  # two models can run at once and share the file

    def rows(self) -> list[dict]:
        if not self.file.exists():
            return []
        with self.lock:
            lines = self.file.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def spent(self) -> float:
        """Dollars for every request so far. Rows from the earlier free plan have no cost."""
        return sum(row.get("cost", 0) for row in self.rows())

    def wait_for_room(self, model: str, tokens_needed: int, highest_cost: float) -> None:
        """Wait until the next request fits this minute. Raise if it could pass the budget."""
        spent = self.spent()
        if spent + highest_cost > self.limits.dollars:
            raise StopRun(
                f"${spent:.2f} is spent, and the next request could pass the budget of "
                f"${self.limits.dollars:.2f}. Ask before raising it in config.toml."
            )
        # The provider gives requests back one by one and not all at once.
        seen_at = self.out_of_requests.pop(model, None)
        if seen_at is not None:
            wait = seen_at + MINUTE / self.limits.requests_per_minute - self.now()
            if wait > 0:
                self.sleep(wait + 1)

        tokens_needed = min(tokens_needed, self.limits.tokens_per_minute)
        while True:
            start = self.now() - MINUTE
            recent = [r for r in self.rows() if r["model"] == model and r["time"] > start]
            tokens = sum(row["tokens"] for row in recent)
            if (
                len(recent) < self.limits.requests_per_minute
                and tokens + tokens_needed <= self.limits.tokens_per_minute
            ):
                return
            self.sleep(min(row["time"] for row in recent) - start + 1)

    def record(
        self,
        provider: str,
        model: str,
        tokens: int,
        cost: float,
        headers: dict[str, str],
        error: str | None = None,
    ) -> None:
        """Save one request. A failed one is saved too, with the reason."""
        row = {
            "time": self.now(),
            "provider": provider,
            "model": model,
            "tokens": tokens,
            "cost": cost,
            "error": error,
        }
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, open(self.file, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        if headers.get("x-ratelimit-remaining-requests") == "0":
            self.out_of_requests[model] = self.now()
