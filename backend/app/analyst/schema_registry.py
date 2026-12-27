"""Lookup of known ``AnalystOutput.schema_version`` values (Phase 6 Task
6A, ADR-0014).

Mirrors ``app.features.registry``'s flat, explicit dict-lookup pattern
rather than any dynamic plugin discovery: every known
``AnalystOutput`` schema version is registered here by hand.

Unlike ``app.features.registry.resolve_feature_set``, this registry only
needs a boolean membership check -- there is no
``AnalystOutputSchemaDefinition`` object to resolve a version string to,
only a version-string allowlist that Task 6C's
``VerificationCheckId.SCHEMA_VERSION_SUPPORTED`` verifier check consumes
directly.
"""

_SUPPORTED_ANALYST_OUTPUT_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0"})


class UnknownAnalystOutputSchemaVersionError(Exception):
    """Raised when a requested ``AnalystOutput.schema_version`` has no
    registered support."""


def is_analyst_output_schema_version_supported(version: str) -> bool:
    """Returns ``True`` iff ``version`` is a registered, supported
    ``AnalystOutput.schema_version`` value."""
    return version in _SUPPORTED_ANALYST_OUTPUT_SCHEMA_VERSIONS
