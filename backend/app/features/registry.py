"""Lookup of known ``FeatureSetDefinition`` versions.

Mirrors the flat, explicit dict-lookup pattern used elsewhere in this
codebase's versioned-configuration objects (ADR-0011) rather than any
dynamic plugin discovery: every known feature-set version is registered
here by hand.
"""

from app.features.feature_set import DEFAULT_FEATURE_SET, FeatureSetDefinition

_KNOWN_FEATURE_SETS: dict[str, FeatureSetDefinition] = {
    DEFAULT_FEATURE_SET.version: DEFAULT_FEATURE_SET,
}


class UnknownFeatureSetVersionError(Exception):
    """Raised when a requested feature-set version has no registered definition."""


def resolve_feature_set(version: str) -> FeatureSetDefinition:
    try:
        return _KNOWN_FEATURE_SETS[version]
    except KeyError:
        raise UnknownFeatureSetVersionError(version) from None
