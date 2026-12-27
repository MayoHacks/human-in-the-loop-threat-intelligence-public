"""Unit tests for ``app.analyst.schema_registry`` (ADR-0014, Phase 6 Task
6A): supported/unsupported ``AnalystOutput.schema_version`` membership and
registry completeness.
"""

from app.analyst.schema_registry import (
    _SUPPORTED_ANALYST_OUTPUT_SCHEMA_VERSIONS,
    is_analyst_output_schema_version_supported,
)

# Every AnalystOutput.schema_version this task's contract document claims to
# support, mirrored here as an independent expectation (not merely a copy of
# the registry under test) so the completeness test below is a real
# assertion rather than a tautology.
_DOCUMENTED_SUPPORTED_VERSIONS = frozenset({"1.0"})


def test_supported_version_is_reported_as_supported() -> None:
    assert is_analyst_output_schema_version_supported("1.0") is True


def test_unregistered_version_is_reported_as_unsupported() -> None:
    assert is_analyst_output_schema_version_supported("99.9-not-registered") is False


def test_registry_is_complete_for_every_documented_supported_version() -> None:
    for version in _DOCUMENTED_SUPPORTED_VERSIONS:
        assert is_analyst_output_schema_version_supported(version) is True


def test_registry_contains_exactly_the_documented_versions() -> None:
    assert _SUPPORTED_ANALYST_OUTPUT_SCHEMA_VERSIONS == _DOCUMENTED_SUPPORTED_VERSIONS
