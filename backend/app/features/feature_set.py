"""Versioned feature-set declarations for Phase 4A evaluation (ADR-0011).

Mirrors the versioning pattern established by ``RiskRuleset``
(``backend/app/scoring/ruleset.py``): a frozen, versioned Pydantic model
that declares a fixed schema which a corresponding pure function
(``app.features.extraction.extract_features``) is required to produce
exactly, rather than scattering feature-name literals through extraction
code. Swapping to a new ``FeatureSetDefinition`` version is how feature
schema evolves without changing the meaning of an existing version's
values, matching ``RiskRuleset``'s role for scoring weights.
"""

from pydantic import BaseModel, ConfigDict


class FeatureSetDefinition(BaseModel):
    """A named, ordered, versioned declaration of feature names.

    ``feature_names`` is the authoritative declared schema: any
    ``FeatureVector`` produced against this definition must have
    ``values.keys() == set(feature_names)`` exactly.
    """

    model_config = ConfigDict(frozen=True)

    version: str
    feature_names: tuple[str, ...]


DEFAULT_FEATURE_SET = FeatureSetDefinition(
    version="featureset-2026.1",
    feature_names=(
        "evidence_count",
        "entity_count",
        "has_source_record",
        "evidence_density",
        "occurred_to_observed_seconds",
        "evidence_collection_spread_seconds",
        "reliability_low_fraction",
        "reliability_medium_fraction",
        "reliability_high_fraction",
        "reliability_unknown_fraction",
        "corroborated_fraction",
        "contradicted_fraction",
        "uncorroborated_fraction",
        "partially_corroborated_fraction",
        "evidence_type_diversity",
        "source_format_diversity",
        "missing_entity_description",
        "missing_event_source_record",
        "missing_evidence_source_record",
        "missing_uncertainty_bounds",
        "confidence_score",
        "uncertainty_level_ordinal",
    ),
)
