"""Unit tests for ``app.analyst.prompts`` (ADR-0014 D9, Phase 6 Task 6B):
approved-version resolution, unsupported ``(prompt_id, prompt_version)``
rejection, checksum-mismatch rejection, and template/registry placeholder
drift detection.
"""

import pytest

import app.analyst.prompts as prompts_module
from app.analyst.errors import UnsupportedPromptVersionError
from app.analyst.prompts import (
    AnalystPromptTemplate,
    _PromptRegistryEntry,
    resolve_prompt_template,
)


def test_approved_version_resolves() -> None:
    template = resolve_prompt_template("analyst_v1", "1.0")
    assert isinstance(template, AnalystPromptTemplate)
    assert template.prompt_id == "analyst_v1"
    assert template.prompt_version == "1.0"
    assert len(template.template_text) > 0


def test_unsupported_prompt_id_raises() -> None:
    with pytest.raises(UnsupportedPromptVersionError):
        resolve_prompt_template("not-a-registered-prompt", "1.0")


def test_unsupported_prompt_version_raises() -> None:
    with pytest.raises(UnsupportedPromptVersionError):
        resolve_prompt_template("analyst_v1", "99.9-not-registered")


def test_checksum_mismatch_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """A registry entry whose recorded checksum no longer matches the
    (real, unmodified) on-disk file content must be rejected -- simulated by
    monkeypatching the registry's recorded checksum, never by mutating the
    real checked-in template file."""
    corrupted_registry = {
        ("analyst_v1", "1.0"): _PromptRegistryEntry(
            filename="analyst_v1.txt",
            required_placeholders=prompts_module._ANALYST_V1_REQUIRED_PLACEHOLDERS,
            content_checksum="0" * 64,
            is_configured_default=True,
        ),
    }
    monkeypatch.setattr(prompts_module, "_PROMPT_REGISTRY", corrupted_registry)
    with pytest.raises(UnsupportedPromptVersionError):
        resolve_prompt_template("analyst_v1", "1.0")


def test_required_placeholders_are_present_in_template_text() -> None:
    """Sanity test that the checked-in file and the registry's declared
    ``required_placeholders`` have not drifted apart."""
    template = resolve_prompt_template("analyst_v1", "1.0")
    for placeholder in template.required_placeholders:
        assert f"{{{placeholder}}}" in template.template_text


def test_required_placeholders_are_sufficient_for_str_format() -> None:
    """The template must not reference any placeholder beyond
    ``required_placeholders`` -- str.format() with exactly that
    substitution set must succeed."""
    template = resolve_prompt_template("analyst_v1", "1.0")
    substitutions = {placeholder: "x" for placeholder in template.required_placeholders}
    rendered = template.template_text.format(**substitutions)
    assert "{" not in rendered
    assert "}" not in rendered
