import pytest

from invoice_agent.config import ROOT, get_secret, load_llm_settings


def test_config_file_loads():
    settings = load_llm_settings()
    assert settings.base_url.startswith("https://")
    assert settings.extraction_candidates
    assert settings.agent_candidates


def test_missing_secret_says_what_to_do():
    with pytest.raises(RuntimeError, match="NOT_A_REAL_KEY is not set"):
        get_secret("NOT_A_REAL_KEY")


def test_provider_is_named_only_in_config_file():
    """Switching provider should mean editing config.toml and nothing else."""
    provider = load_llm_settings().provider
    code = [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    assert code
    assert [p.name for p in code if provider in p.read_text(encoding="utf-8").lower()] == []
