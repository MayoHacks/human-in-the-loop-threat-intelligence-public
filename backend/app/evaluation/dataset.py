"""Immutable, reproducible dataset snapshot manifests (ADR-0011).

Dataset construction here is pure and PostgreSQL-independent: it operates
directly over ``generate_dataset``'s in-memory output, since the ground
truth label source (``signal_level``, ``is_contradictory``, ``is_incomplete``)
lives on ``Scenario`` itself and needs no separate persisted table to
derive from. Per-row data -- feature vectors, per-scenario labels, and
per-scenario split assignments -- is not independently persisted anywhere
by this module; only the resulting ``DatasetManifest`` (with its checksum)
is meant to be persisted (a later Phase 4A persistence task owns that).
Reproducibility is proven, not stored: recomputing
``build_dataset_snapshot`` from the same ``(seed, scenario_count,
feature_set, label_definition, split_config)`` and comparing the resulting
``checksum`` against a persisted manifest's ``checksum`` is how a dataset
snapshot is checksum-verified after the fact.

``build_dataset_snapshot`` is itself pure and deterministic: it never reads
the wall clock or generates a fresh id internally. ``dataset_id`` and
``created_at`` are caller-supplied, mirroring this codebase's existing
clock-injection convention (``app.clock.Clock``) -- the only difference
being that here the caller passes an already-resolved instant rather than
a ``Clock`` object, since this module has no other reason to depend on the
``Clock`` Protocol.
"""

import hashlib
import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.evaluation.splitting import SplitConfig, SplitName, split_dataset
from app.evaluation.warnings import EvaluationWarning
from app.features.extraction import FeatureVector, extract_features
from app.features.feature_set import FeatureSetDefinition
from app.labeling.label_set import LabelDefinition
from app.labeling.labels import LabelResult, compute_label
from app.schemas.enums import ProvenanceOrigin
from app.schemas.provenance import GenerationMetadata, Provenance
from app.schemas.scenario import Scenario
from app.schemas.validators import UtcDatetime
from synthetic_data.generators.scenario_generator import (
    GENERATOR_NAME,
    GENERATOR_VERSION,
    generate_dataset,
)

DATASET_SCHEMA_VERSION = "evaluation-dataset-v1"

DISCLOSURE_TEXT = (
    "Synthetic benchmark environment only. Reported metrics measure a predictor's "
    "ability to recover this generator's own scenario-construction structure, not "
    "general real-world predictive validity. See ADR-0011."
)


class DatasetManifest(BaseModel):
    """Full lineage and integrity record for one reproducible dataset
    snapshot.

    Everything needed to recompute and checksum-verify this exact snapshot
    -- ``seed``, the feature-set and label-definition versions, and the
    split configuration used -- is captured here rather than assumed to be
    tracked elsewhere. ``disclosure`` is mandatory and non-empty per
    ADR-0011's leakage/disclosure boundary: every dataset manifest must
    carry a plain statement that its metrics measure recovery of synthetic
    generator structure, not general real-world predictive validity.
    """

    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    schema_version: str
    generator_name: str
    generator_version: str
    seed: int
    scenario_count: int
    scenario_ids: list[UUID]
    feature_set_version: str
    label_definition_version: str
    created_at: UtcDatetime
    row_count: int
    class_counts: dict[str, int]
    split_assignments: dict[UUID, SplitName]
    split_config: SplitConfig
    exclusion_rules: list[str]
    checksum: str
    provenance: Provenance
    disclosure: str = Field(min_length=1)


def compute_dataset_checksum(
    scenarios: list[Scenario],
    features_by_scenario: dict[UUID, FeatureVector],
    labels_by_scenario: dict[UUID, LabelResult],
    split_assignments: dict[UUID, SplitName],
) -> str:
    """Sha256 hex digest over deterministic JSON of every scenario's
    ``(scenario_id, feature values, label, split)`` tuple, sorted by
    ``scenario_id``.

    Deliberately excludes scenario title/narrative/description text --
    only ``scenario_id``, extracted feature values, label fields, and the
    split assignment feed the checksum. Checksum stability across runs is
    therefore a structural property of this fixed exclusion, not something
    that needs separate special-casing: any change to a scenario's
    generated free text never changes the checksum, but any change to its
    features, label, or split assignment always does.
    """
    entries: list[dict[str, Any]] = []
    for scenario in scenarios:
        scenario_id = scenario.scenario_id
        feature_vector = features_by_scenario[scenario_id]
        label = labels_by_scenario[scenario_id]
        split = split_assignments[scenario_id]
        entries.append(
            {
                "scenario_id": str(scenario_id),
                "features": {
                    name: feature_vector.values[name] for name in sorted(feature_vector.values)
                },
                "label": {
                    "is_positive": label.is_positive,
                    "severity": label.severity.value,
                    "is_ambiguous": label.is_ambiguous,
                    "excluded": label.excluded,
                },
                "split": split.value,
            }
        )
    entries.sort(key=lambda entry: str(entry["scenario_id"]))
    payload = json.dumps(entries, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_dataset_snapshot(
    *,
    dataset_id: UUID,
    seed: int,
    scenario_count: int,
    feature_set: FeatureSetDefinition,
    label_definition: LabelDefinition,
    split_config: SplitConfig,
    created_at: datetime,
) -> tuple[DatasetManifest, list[EvaluationWarning]]:
    """Generate, feature-extract, label, split, and checksum one
    reproducible dataset snapshot.

    Pure and deterministic: calling this twice with identical arguments
    always produces an identical ``DatasetManifest.checksum``, and no
    argument here is ever read from the wall clock or freshly generated
    inside this function -- ``dataset_id`` and ``created_at`` are entirely
    caller-supplied.
    """
    scenarios = generate_dataset(seed, scenario_count)

    features_by_scenario: dict[UUID, FeatureVector] = {
        scenario.scenario_id: extract_features(scenario, feature_set) for scenario in scenarios
    }
    labels_by_scenario: dict[UUID, LabelResult] = {
        scenario.scenario_id: compute_label(scenario, label_definition) for scenario in scenarios
    }

    split_assignments, warnings = split_dataset(scenarios, label_definition, split_config)

    checksum = compute_dataset_checksum(
        scenarios, features_by_scenario, labels_by_scenario, split_assignments
    )

    non_excluded = [
        scenario for scenario in scenarios if not labels_by_scenario[scenario.scenario_id].excluded
    ]
    row_count = len(non_excluded)
    positive_count = sum(
        1 for scenario in non_excluded if labels_by_scenario[scenario.scenario_id].is_positive
    )
    class_counts = {"positive": positive_count, "negative": row_count - positive_count}

    provenance = Provenance(
        source_system=GENERATOR_NAME,
        source_id=str(dataset_id),
        retrieved_or_ingested_at=created_at,
        transformation_chain=["dataset-snapshot"],
        origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
        generation_metadata=GenerationMetadata(
            generator_name=GENERATOR_NAME,
            generator_version=GENERATOR_VERSION,
            seed=seed,
            generated_at=created_at,
        ),
    )

    manifest = DatasetManifest(
        dataset_id=dataset_id,
        schema_version=DATASET_SCHEMA_VERSION,
        generator_name=GENERATOR_NAME,
        generator_version=GENERATOR_VERSION,
        seed=seed,
        scenario_count=len(scenarios),
        scenario_ids=[scenario.scenario_id for scenario in scenarios],
        feature_set_version=feature_set.version,
        label_definition_version=label_definition.version,
        created_at=created_at,
        row_count=row_count,
        class_counts=class_counts,
        split_assignments=split_assignments,
        split_config=split_config,
        exclusion_rules=[
            "ambiguous scenarios excluded when label_definition.ambiguous_policy == 'exclude'"
        ],
        checksum=checksum,
        provenance=provenance,
        disclosure=DISCLOSURE_TEXT,
    )

    return manifest, warnings
