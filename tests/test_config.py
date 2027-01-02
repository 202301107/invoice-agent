import pytest

from invoice_agent.config import ROOT, Model, get_secret, load_llm_settings


def test_config_file_loads():
    settings = load_llm_settings()
    assert settings.base_url.startswith("https://")
    assert settings.extraction_candidates
    assert settings.agent_candidates
    used = {settings.extraction_model, *settings.extraction_candidates, *settings.agent_candidates}
    assert used == set(settings.models)  # each has a price and a reasoning effort


def test_cached_tokens_are_part_of_the_input_and_have_their_own_price():
    model = Model(reasoning_effort="high", input=2.0, cached=0.5, output=10.0)
    assert model.cost(1_000_000, 400_000, 100_000) == pytest.approx(1.2 + 0.2 + 1.0)


def test_missing_secret_says_what_to_do():
    with pytest.raises(RuntimeError, match="NOT_A_REAL_KEY is not set"):
        get_secret("NOT_A_REAL_KEY")


def test_provider_is_named_only_in_config_file():
    """Switching provider should mean editing config.toml and nothing else."""
    provider = load_llm_settings().provider
    code = [p for d in ("src", "scripts", "evaluation") for p in (ROOT / d).rglob("*.py")]
    assert code
    assert [p.name for p in code if provider in p.read_text(encoding="utf-8").lower()] == []
