"""Loads settings from config.toml and secrets from .env."""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class LLMSettings:
    provider: str
    base_url: str
    api_key_env: str
    reasoning_effort: str
    extraction_candidates: list[str]
    agent_candidates: list[str]


def load_llm_settings() -> LLMSettings:
    with open(ROOT / "config.toml", "rb") as f:
        return LLMSettings(**tomllib.load(f)["llm"])


def get_secret(name: str) -> str:
    """Return a secret from the environment or .env. The error never includes a value."""
    load_dotenv(ROOT / ".env")
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value
