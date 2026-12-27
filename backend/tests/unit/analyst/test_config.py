"""Unit tests for the Phase 6 analyst configuration functions added to
``app.config`` (ADR-0014, Task 6A): ``get_analyst_provider``,
``get_anthropic_api_key``, ``get_analyst_model_id``, and
``get_analyst_prompt_template_path``.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.analyst.errors import (
    PromptTemplateNotFoundError,
    UnknownAnalystProviderError,
    UntrustedPromptTemplatePathError,
)
from app.config import (
    _ANALYST_PROMPTS_DIR,
    _DEFAULT_ANALYST_PROMPT_TEMPLATE_PATH,
    get_analyst_model_id,
    get_analyst_prompt_template_path,
    get_analyst_provider,
    get_anthropic_api_key,
)

# --- get_analyst_provider ---


def test_get_analyst_provider_defaults_to_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANALYST_PROVIDER", raising=False)
    assert get_analyst_provider() == "deterministic"


def test_get_analyst_provider_accepts_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANALYST_PROVIDER", "deterministic")
    assert get_analyst_provider() == "deterministic"


def test_get_analyst_provider_accepts_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")
    assert get_analyst_provider() == "anthropic"


def test_get_analyst_provider_rejects_invalid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANALYST_PROVIDER", "not-a-real-provider")
    with pytest.raises(UnknownAnalystProviderError):
        get_analyst_provider()


# --- get_anthropic_api_key ---


def test_get_anthropic_api_key_returns_none_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert get_anthropic_api_key() is None


def test_get_anthropic_api_key_returns_set_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key-value")
    assert get_anthropic_api_key() == "fixture-key-value"


# --- get_analyst_model_id ---


def test_get_analyst_model_id_returns_none_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    assert get_analyst_model_id() is None


def test_get_analyst_model_id_returns_set_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANALYST_MODEL_ID", "fixture-model-id")
    assert get_analyst_model_id() == "fixture-model-id"


# --- get_analyst_prompt_template_path ---


def test_default_prompt_template_path_is_confined_and_named_correctly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Proves the default-path resolution math itself is correct (lands
    inside ``backend/app/analyst/prompts/`` and is named
    ``analyst_v1.txt``), independent of whether that file exists yet --
    Task 6B owns the file's content."""
    monkeypatch.delenv("ANALYST_PROMPT_TEMPLATE_PATH", raising=False)
    assert _DEFAULT_ANALYST_PROMPT_TEMPLATE_PATH.name == "analyst_v1.txt"
    assert _DEFAULT_ANALYST_PROMPT_TEMPLATE_PATH.parent.resolve() == _ANALYST_PROMPTS_DIR.resolve()
    assert _ANALYST_PROMPTS_DIR.resolve().name == "prompts"
    assert _ANALYST_PROMPTS_DIR.resolve().parent.name == "analyst"


@pytest.fixture
def confined_fixture_prompt_file() -> Iterator[Path]:
    """Creates and cleans up a real file inside the actual, confined
    ``backend/app/analyst/prompts/`` directory -- used for both the
    positive (found) and negative (not-found) confined-path tests."""
    fixture_path = _ANALYST_PROMPTS_DIR.resolve() / "_test_6a_fixture_prompt.txt"
    fixture_path.write_text("fixture prompt content", encoding="utf-8")
    try:
        yield fixture_path
    finally:
        fixture_path.unlink(missing_ok=True)


def test_prompt_template_path_returns_existing_confined_file(
    monkeypatch: pytest.MonkeyPatch, confined_fixture_prompt_file: Path
) -> None:
    monkeypatch.setenv("ANALYST_PROMPT_TEMPLATE_PATH", str(confined_fixture_prompt_file))
    resolved = get_analyst_prompt_template_path()
    assert resolved == confined_fixture_prompt_file.resolve()


def test_prompt_template_not_found_for_confined_nonexistent_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nonexistent = _ANALYST_PROMPTS_DIR.resolve() / "_test_6a_does_not_exist.txt"
    assert not nonexistent.exists()
    monkeypatch.setenv("ANALYST_PROMPT_TEMPLATE_PATH", str(nonexistent))
    with pytest.raises(PromptTemplateNotFoundError):
        get_analyst_prompt_template_path()


def test_prompt_template_untrusted_path_outside_confined_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    outside_file = tmp_path / "untrusted_prompt.txt"
    outside_file.write_text("untrusted content", encoding="utf-8")
    monkeypatch.setenv("ANALYST_PROMPT_TEMPLATE_PATH", str(outside_file))
    with pytest.raises(UntrustedPromptTemplatePathError):
        get_analyst_prompt_template_path()
