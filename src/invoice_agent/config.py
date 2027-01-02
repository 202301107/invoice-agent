"""Loads settings from config.toml and secrets from .env."""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Limits:
    requests_per_minute: int
    tokens_per_minute: int
    dollars: float  # the budget for everything together


@dataclass(frozen=True)
class Model:
    """How to call a model, and its price in US dollars for a million tokens."""

    reasoning_effort: str
    input: float
    cached: float
    output: float

    def cost(self, input_tokens: int, cached_tokens: int, output_tokens: int) -> float:
        """Dollars for one request. The cached tokens are part of the input tokens."""
        new_tokens = input_tokens - cached_tokens
        total = new_tokens * self.input + cached_tokens * self.cached + output_tokens * self.output
        return total / 1_000_000


@dataclass(frozen=True)
class LLMSettings:
    provider: str
    base_url: str
    api_key_env: str
    extraction_model: str
    extraction_candidates: list[str]
    agent_candidates: list[str]
    limits: Limits
    models: dict[str, Model]


def load_llm_settings() -> LLMSettings:
    with open(ROOT / "config.toml", "rb") as f:
        settings = tomllib.load(f)["llm"]
    models = {name: Model(**values) for name, values in settings["models"].items()}
    return LLMSettings(**settings | {"limits": Limits(**settings["limits"]), "models": models})


def get_secret(name: str) -> str:
    """Return a secret from the environment or .env. The error never includes a value."""
    load_dotenv(ROOT / ".env")
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value
