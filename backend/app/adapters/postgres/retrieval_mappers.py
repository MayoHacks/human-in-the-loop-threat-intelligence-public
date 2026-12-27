"""Pure domain-model <-> row conversions for the three Task 5A-2A
evidence-corpus tables, widened in Task 5A-2B to also cover the four
retrieval-run/evidence-bundle tables (ADR-0013).

Sibling to ``app.adapters.postgres.mappers`` and ``app.adapters.postgres
.evaluation_mappers``, not a modification of either: same style, same rules,
applied to the ``evidence_corpus_manifests``, ``evidence_documents``, and
``evidence_chunks`` tables in ``app.db.evidence_corpus_models``, and (as of
Task 5A-2B) the ``retrieval_configs``, ``retrieval_runs``,
``retrieval_results``, and ``evidence_bundles`` tables in
``app.db.retrieval_run_models``, instead. No I/O here -- every function is a
plain, synchronous transformation.
``*_to_row`` builds the ``dict[str, Any]`` passed to ``sqlalchemy.insert(...)
.values(**row)``/``.values([...])``; ``row_to_*`` rebuilds the frozen
Pydantic domain type from a ``sqlalchemy.RowMapping``.

Top-level scalar columns (a primary-key ``UUID``, a ``TIMESTAMP(timezone=
True)``) are passed as native Python ``uuid.UUID``/``datetime.datetime``
objects in both directions. Nested Pydantic submodels (``provenance``) go
through that submodel's own ``model_dump(mode="json")`` on write and
``Provenance.model_validate(...)`` on read -- never a manual field-by-field
string conversion of a whole nested structure. ``scenario_ids``,
``related_entity_ids``, and ``related_evidence_item_ids`` are plain
``list[UUID]`` fields with no submodel of their own, so each is written as
``[str(x) for x in ...]`` and read back as ``[UUID(x) for x in ...]``.

**Checksum algorithm -- the one place it is defined for the persistence
layer:** ``recompute_content_checksum`` below implements the IDENTICAL
algorithm already used by
``backend/synthetic_data/generators/evidence_corpus_generator.py``'s
``_sha256_hex`` (``hashlib.sha256(content.encode("utf-8")).hexdigest()``).
``app.adapters.memory_retrieval`` (the in-memory adapter) imports and reuses
this exact function rather than reimplementing the algorithm a second time,
so adapter parity is guaranteed by construction, not merely by matching test
expectations. This function has zero SQLAlchemy imports, so importing it
does not pull SQLAlchemy into the in-memory adapter's runtime behaviour.

**Write-side verification is a repository-layer responsibility, not a
mapper-layer one** (see ``app.adapters.postgres.retrieval_repositories``):
``evidence_document_to_row``/``evidence_chunk_to_row`` do NOT independently
verify the checksum on write. The repository is what decides whether to
raise ``ChecksumIntegrityError`` before touching the database at all, and
``add_many`` batches must be all-or-nothing -- a mapper function converting
one record at a time has no way to abort a batch that has already partially
run through ``*_to_row``, so the check must happen in the repository, over
the whole batch, before any ``*_to_row`` call or ``insert(...)`` statement is
built. ``row_to_evidence_document``/``row_to_evidence_chunk``, by contrast,
DO perform load-side verification themselves (recomputing the checksum over
the row's ``content`` and comparing it to the row's ``content_checksum``,
raising ``ChecksumIntegrityError`` on mismatch) because a single loaded row
is never part of a multi-row atomic decision the way a write batch is -- each
row stands alone at load time.

**``recompute_bundle_checksum`` -- the one place the Task 5A-2B
``EvidenceBundle`` checksum algorithm is defined** (plan section G's
field-list reconciliation, section L Decision 1): a fixed, ordered canonical
``dict`` of ``bundle``'s own fields (plus ``results``, the ordered
``RankedEvidenceItem`` list about to be/already persisted) is
``json.dumps(..., sort_keys=False, separators=(",", ":"))``-serialized and
sha256-hashed, exactly mirroring ``recompute_content_checksum``'s
"one algorithm, reused everywhere" role for Task 5A-2A. Both
``app.adapters.postgres.retrieval_repositories`` (write-time, in
``add_complete_aggregate``, and load-time, in ``row_to_evidence_bundle``
below) and ``app.adapters.memory_retrieval`` (both write- and load-time)
call this exact function rather than reimplementing the algorithm, so
adapter parity is guaranteed by construction here too.
"""

import hashlib
import json
import math
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import RowMapping

from app.repositories.errors import ChecksumIntegrityError, ExplanationAggregateError
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import (
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceReliability,
    EvidentiaryStance,
    ExplanationKind,
    ExplanationWarning,
    RetrievalRelevanceLabel,
    RetrievalWarning,
    ReviewStatus,
    RiskTier,
    RuleComponentKind,
)
from app.schemas.evidence_corpus import EvidenceChunk, EvidenceCorpusManifest, EvidenceDocument
from app.schemas.explanation import ExplanationPacket, FeatureContribution, RuleExplanationComponent
from app.schemas.provenance import Provenance
from app.schemas.retrieval import (
    EvidenceBundle,
    RankedEvidenceItem,
    RetrievalConfiguration,
    RetrievalFilterSpecification,
    RetrievalRun,
)
from app.schemas.retrieval_evaluation import RetrievalEvaluationResult, RetrievalGroundTruthLabel


def recompute_content_checksum(content: str) -> str:
    """Sha256 hex digest over ``content``'s UTF-8 bytes -- identical to
    ``evidence_corpus_generator.py``'s ``_sha256_hex``, reused rather than
    reimplemented. The one place this algorithm is defined for the
    persistence layer; see module docstring."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def evidence_corpus_manifest_to_row(manifest: EvidenceCorpusManifest) -> dict[str, Any]:
    return {
        "manifest_id": manifest.manifest_id,
        "dataset_snapshot_id": manifest.dataset_snapshot_id,
        "scenario_ids": [str(scenario_id) for scenario_id in manifest.scenario_ids],
        "generator_id": manifest.generator_id,
        "generator_version": manifest.generator_version,
        "generator_config_version": manifest.generator_config_version,
        "seed": manifest.seed,
        "document_count": manifest.document_count,
        "chunk_count": manifest.chunk_count,
        "content_checksum": manifest.content_checksum,
        "provenance": manifest.provenance.model_dump(mode="json"),
        "created_at": manifest.created_at,
    }


def row_to_evidence_corpus_manifest(row: RowMapping) -> EvidenceCorpusManifest:
    # The manifest's own content_checksum is round-trip-tested for storage/
    # retrieval like any other field, but is explicitly not subject to the
    # write/load checksum-verification design (which scopes to
    # EvidenceDocument/EvidenceChunk only) -- see plan section S's
    # persistence-bullet note.
    return EvidenceCorpusManifest(
        manifest_id=row["manifest_id"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_ids=[UUID(scenario_id) for scenario_id in row["scenario_ids"]],
        generator_id=row["generator_id"],
        generator_version=row["generator_version"],
        generator_config_version=row["generator_config_version"],
        seed=row["seed"],
        document_count=row["document_count"],
        chunk_count=row["chunk_count"],
        content_checksum=row["content_checksum"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
    )


def evidence_document_to_row(document: EvidenceDocument) -> dict[str, Any]:
    return {
        "evidence_document_id": document.evidence_document_id,
        "evidence_corpus_id": document.evidence_corpus_id,
        "dataset_snapshot_id": document.dataset_snapshot_id,
        "scenario_id": document.scenario_id,
        "document_type": document.document_type.value,
        "source_category": document.source_category.value,
        "document_timestamp": document.document_timestamp,
        "content": document.content,
        "evidentiary_stance": document.evidentiary_stance.value,
        "reliability": document.reliability.value if document.reliability is not None else None,
        "content_checksum": document.content_checksum,
        "schema_version": document.schema_version,
        "related_entity_ids": [str(entity_id) for entity_id in document.related_entity_ids],
        "related_evidence_item_ids": [
            str(item_id) for item_id in document.related_evidence_item_ids
        ],
        "provenance": document.provenance.model_dump(mode="json"),
    }


def row_to_evidence_document(row: RowMapping) -> EvidenceDocument:
    """Rebuilds an ``EvidenceDocument`` from a persisted row, verifying the
    content checksum before returning -- raises ``ChecksumIntegrityError`` if
    the persisted ``content`` no longer matches the stored
    ``content_checksum`` (see module docstring on why this load-side check
    lives here rather than in the repository)."""
    content = row["content"]
    stored_checksum = row["content_checksum"]
    recomputed = recompute_content_checksum(content)
    if recomputed != stored_checksum:
        raise ChecksumIntegrityError(
            f"EvidenceDocument {row['evidence_document_id']} stored content_checksum "
            f"{stored_checksum!r} does not match recomputed checksum {recomputed!r}."
        )
    return EvidenceDocument(
        evidence_document_id=row["evidence_document_id"],
        evidence_corpus_id=row["evidence_corpus_id"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        document_type=row["document_type"],
        source_category=row["source_category"],
        document_timestamp=row["document_timestamp"],
        content=content,
        evidentiary_stance=row["evidentiary_stance"],
        reliability=row["reliability"],
        content_checksum=stored_checksum,
        schema_version=row["schema_version"],
        related_entity_ids=[UUID(entity_id) for entity_id in row["related_entity_ids"]],
        related_evidence_item_ids=[
            UUID(item_id) for item_id in row["related_evidence_item_ids"]
        ],
        provenance=Provenance.model_validate(row["provenance"]),
    )


def evidence_chunk_to_row(chunk: EvidenceChunk) -> dict[str, Any]:
    return {
        "evidence_chunk_id": chunk.evidence_chunk_id,
        "evidence_document_id": chunk.evidence_document_id,
        "evidence_corpus_id": chunk.evidence_corpus_id,
        "dataset_snapshot_id": chunk.dataset_snapshot_id,
        "scenario_id": chunk.scenario_id,
        "chunk_index": chunk.chunk_index,
        "start_char": chunk.start_char,
        "end_char": chunk.end_char,
        "content": chunk.content,
        "document_timestamp": chunk.document_timestamp,
        "source_category": chunk.source_category.value,
        "content_checksum": chunk.content_checksum,
        "schema_version": chunk.schema_version,
        "provenance": chunk.provenance.model_dump(mode="json"),
    }


def row_to_evidence_chunk(row: RowMapping) -> EvidenceChunk:
    """Rebuilds an ``EvidenceChunk`` from a persisted row, verifying the
    content checksum before returning -- raises ``ChecksumIntegrityError`` if
    the persisted ``content`` no longer matches the stored
    ``content_checksum`` (see module docstring on why this load-side check
    lives here rather than in the repository)."""
    content = row["content"]
    stored_checksum = row["content_checksum"]
    recomputed = recompute_content_checksum(content)
    if recomputed != stored_checksum:
        raise ChecksumIntegrityError(
            f"EvidenceChunk {row['evidence_chunk_id']} stored content_checksum "
            f"{stored_checksum!r} does not match recomputed checksum {recomputed!r}."
        )
    return EvidenceChunk(
        evidence_chunk_id=row["evidence_chunk_id"],
        evidence_document_id=row["evidence_document_id"],
        evidence_corpus_id=row["evidence_corpus_id"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        chunk_index=row["chunk_index"],
        start_char=row["start_char"],
        end_char=row["end_char"],
        content=content,
        document_timestamp=row["document_timestamp"],
        source_category=row["source_category"],
        content_checksum=stored_checksum,
        schema_version=row["schema_version"],
        provenance=Provenance.model_validate(row["provenance"]),
    )


def recompute_bundle_checksum(
    run: RetrievalRun, results: list[RankedEvidenceItem], bundle: EvidenceBundle
) -> str:
    """Sha256 hex digest over ``bundle``'s canonical JSON representation --
    the one place this checksum algorithm is defined for the persistence
    layer (plan section G's field-list reconciliation, section L Decision
    1; see module docstring).

    ``run`` is accepted for call-site symmetry with ``row_to_evidence_bundle``
    (which needs the full aggregate -- the bundle's own run and
    persisted-order results -- to verify a freshly-loaded row), but every
    canonical field below is deliberately sourced from ``bundle``'s own
    attributes, not ``run``'s: ``evidence_bundles.dataset_snapshot_id``/
    ``scenario_id``/``retrieval_configuration_id`` deliberately carry no
    foreign key (see ``app.db.retrieval_run_models``'s module docstring), so
    only checksumming the bundle row's own persisted copies actually detects
    independent corruption of those columns -- sourcing them from ``run``
    instead would make that protection vacuous.

    ``results`` is a plain parameter, not ``bundle.items``, so both
    write-time (results about to be inserted) and load-time (results
    reconstructed in persisted order) call sites can reuse this identical
    function.

    **Canonicalization always sorts ``results`` by ``rank`` internally,
    before hashing, regardless of the order the ``results`` argument was
    passed in.** Callers do not need to pre-sort ``results`` -- and
    pre-sorting has no effect on the result, since this function sorts its
    own local copy unconditionally. This is safe because
    ``EvidenceBundle``'s own validator (``_check_items``) already guarantees
    every ``items``/``results`` list has unique ranks, so sorting by
    ``rank`` is a well-defined, deterministic, stable canonicalization --
    write-time call sites (caller-supplied order) and load-time call sites
    (both adapters reconstruct ``results`` pre-sorted by ``rank`` already)
    are therefore guaranteed to produce the identical checksum for the same
    underlying data, regardless of incidental list order at either call
    site. A genuine reordering of which *content* sits at which *rank* is
    still a different sorted sequence, so still detected -- only incidental
    caller/insertion order stops mattering.

    Canonical field order (fixed, never re-sorted at the top level -- order
    is part of what's protected): ``bundle_id``, ``schema_version``,
    ``dataset_snapshot_id``, ``scenario_id``, ``retrieval_configuration_id``,
    ``retrieval_run_id``, ``items`` (``results`` sorted by ``rank``
    ascending, each contributing ``rank``, ``evidence_document_id``,
    ``evidence_chunk_id``, ``score``, ``classification``), ``warnings``,
    ``missing_evidence_indicators``, ``provenance``, ``is_synthetic``.
    ``bundle.checksum``/``run.created_at``/``bundle.created_at``/
    ``bundle.disclosure`` are excluded -- outside the checksum envelope.
    """
    sorted_results = sorted(results, key=lambda item: item.rank)
    canonical: dict[str, Any] = {
        "bundle_id": str(bundle.bundle_id),
        "schema_version": bundle.schema_version,
        "dataset_snapshot_id": str(bundle.dataset_snapshot_id),
        "scenario_id": str(bundle.scenario_id),
        "retrieval_configuration_id": str(bundle.retrieval_configuration_id),
        "retrieval_run_id": str(bundle.retrieval_run_id),
        "items": [
            {
                "rank": item.rank,
                "evidence_document_id": str(item.evidence_document_id),
                "evidence_chunk_id": str(item.evidence_chunk_id),
                "score": item.score,
                "classification": item.classification.value,
            }
            for item in sorted_results
        ],
        "warnings": [warning.value for warning in bundle.warnings],
        "missing_evidence_indicators": bundle.missing_evidence_indicators,
        "provenance": bundle.provenance.model_dump(mode="json"),
        "is_synthetic": bundle.is_synthetic,
    }
    del run  # Unused: see docstring -- accepted for call-site symmetry only.
    serialized = json.dumps(canonical, sort_keys=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def retrieval_configuration_to_row(config: RetrievalConfiguration) -> dict[str, Any]:
    return {
        "retrieval_configuration_id": config.retrieval_configuration_id,
        "schema_version": config.schema_version,
        "retriever_name": config.retriever_name,
        "retriever_version": config.retriever_version,
        "query_construction_version": config.query_construction_version,
        "top_k": config.top_k,
        "filter_specification": config.filter_specification.model_dump(mode="json"),
        "tie_break_strategy": config.tie_break_strategy,
        "provenance": config.provenance.model_dump(mode="json"),
        "created_at": config.created_at,
    }


def row_to_retrieval_configuration(row: RowMapping) -> RetrievalConfiguration:
    return RetrievalConfiguration(
        retrieval_configuration_id=row["retrieval_configuration_id"],
        schema_version=row["schema_version"],
        retriever_name=row["retriever_name"],
        retriever_version=row["retriever_version"],
        query_construction_version=row["query_construction_version"],
        top_k=row["top_k"],
        filter_specification=RetrievalFilterSpecification.model_validate(
            row["filter_specification"]
        ),
        tie_break_strategy=row["tie_break_strategy"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
    )


def retrieval_run_to_row(run: RetrievalRun) -> dict[str, Any]:
    return {
        "retrieval_run_id": run.retrieval_run_id,
        "retrieval_configuration_id": run.retrieval_configuration_id,
        "dataset_snapshot_id": run.dataset_snapshot_id,
        "scenario_id": run.scenario_id,
        "schema_version": run.schema_version,
        "status": run.status.value,
        "query_manifest": run.query_manifest,
        "warnings": [warning.value for warning in run.warnings],
        "provenance": run.provenance.model_dump(mode="json"),
        "created_at": run.created_at,
    }


def row_to_retrieval_run(row: RowMapping) -> RetrievalRun:
    return RetrievalRun(
        retrieval_run_id=row["retrieval_run_id"],
        retrieval_configuration_id=row["retrieval_configuration_id"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        schema_version=row["schema_version"],
        status=row["status"],
        query_manifest=dict(row["query_manifest"]),
        warnings=[RetrievalWarning(warning) for warning in row["warnings"]],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
    )


def ranked_evidence_item_to_row(item: RankedEvidenceItem, retrieval_run_id: UUID) -> dict[str, Any]:
    """Builds one ``retrieval_results`` row. ``retrieval_result_id`` is this
    table's own synthetic primary key -- ``RankedEvidenceItem`` carries no
    such id itself, since its domain identity is
    ``(retrieval_run_id, rank)``, enforced by
    ``uq_retrieval_results_run_rank`` (see ``app.db.retrieval_run_models``'s
    module docstring) -- a fresh one is minted here, at write time, for
    every row."""
    return {
        "retrieval_result_id": uuid4(),
        "retrieval_run_id": retrieval_run_id,
        "evidence_chunk_id": item.evidence_chunk_id,
        "evidence_document_id": item.evidence_document_id,
        "rank": item.rank,
        "score": item.score,
        "classification": item.classification.value,
    }


def row_to_ranked_evidence_item(row: RowMapping) -> RankedEvidenceItem:
    return RankedEvidenceItem(
        evidence_chunk_id=row["evidence_chunk_id"],
        evidence_document_id=row["evidence_document_id"],
        rank=row["rank"],
        score=row["score"],
        classification=row["classification"],
    )


def evidence_bundle_to_row(bundle: EvidenceBundle) -> dict[str, Any]:
    return {
        "bundle_id": bundle.bundle_id,
        "retrieval_run_id": bundle.retrieval_run_id,
        "retrieval_configuration_id": bundle.retrieval_configuration_id,
        "dataset_snapshot_id": bundle.dataset_snapshot_id,
        "scenario_id": bundle.scenario_id,
        "schema_version": bundle.schema_version,
        "warnings": [warning.value for warning in bundle.warnings],
        "missing_evidence_indicators": bundle.missing_evidence_indicators,
        "checksum": bundle.checksum,
        "provenance": bundle.provenance.model_dump(mode="json"),
        "created_at": bundle.created_at,
        "disclosure": bundle.disclosure,
    }


def row_to_evidence_bundle(
    row: RowMapping, run: RetrievalRun, results: list[RankedEvidenceItem]
) -> EvidenceBundle:
    """Rebuilds an ``EvidenceBundle`` from a persisted row, verifying the
    canonical checksum before returning -- raises ``ChecksumIntegrityError``
    if the persisted row's fields (together with ``results``, the row's
    persisted-order ``RankedEvidenceItem``s) no longer match the stored
    ``checksum``. Needs the full aggregate (``run``, ``results``), not just
    the bare bundle row, since checksum verification recomputes over the
    whole aggregate -- see ``recompute_bundle_checksum``."""
    bundle = EvidenceBundle(
        bundle_id=row["bundle_id"],
        schema_version=row["schema_version"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        retrieval_configuration_id=row["retrieval_configuration_id"],
        retrieval_run_id=row["retrieval_run_id"],
        items=list(results),
        warnings=[RetrievalWarning(warning) for warning in row["warnings"]],
        missing_evidence_indicators=row["missing_evidence_indicators"],
        provenance=Provenance.model_validate(row["provenance"]),
        checksum=row["checksum"],
        created_at=row["created_at"],
        disclosure=row["disclosure"],
    )
    recomputed = recompute_bundle_checksum(run, results, bundle)
    if recomputed != bundle.checksum:
        raise ChecksumIntegrityError(
            f"EvidenceBundle {row['bundle_id']} stored checksum {bundle.checksum!r} "
            f"does not match recomputed checksum {recomputed!r}."
        )
    return bundle


# --- Task 5A-4A: explanation-packet mapping/checksum (ADR-0013) ---
#
# ``recompute_explanation_checksum`` is the one place the
# ``ExplanationPacket`` checksum algorithm is defined (plan section L's
# updated Decision 3, adapting Decision 1's identical pattern to a packet
# plus exactly one ordered child collection): a fixed, ordered canonical
# ``dict`` of the packet's own fields (plus whichever one child collection
# is present, in persisted ``feature_position``/``stable_order`` order) is
# ``json.dumps(..., sort_keys=False, separators=(",", ":"))``-serialized and
# sha256-hashed -- reused a fourth time, never reinvented. Both
# ``app.adapters.postgres.retrieval_repositories`` (write-time, in
# ``PostgresExplanationRepository.add``, and load-time, in ``row_to_
# explanation_packet``) and ``app.adapters.memory_retrieval`` (both write-
# and load-time) call this exact function, so adapter parity is guaranteed
# by construction.
#
# ``created_at``/``disclosure``/``checksum`` are excluded -- outside the
# checksum envelope, mirroring ``EvidenceBundle``'s identical exclusions.


def validate_explanation_aggregate(
    packet: ExplanationPacket,
    feature_contributions: list[FeatureContribution],
    rule_components: list[RuleExplanationComponent],
) -> None:
    """Shared aggregate-invariant validation (plan sections H/L): exactly
    one non-empty child family, matching ``packet.explanation_kind``, and
    every child's own ``explanation_id`` equal to ``packet.explanation_id``.
    Zero SQLAlchemy-session coupling (only the ``RowMapping`` type-only
    import already present in this module), so both
    ``app.adapters.postgres.retrieval_repositories
    .PostgresExplanationRepository`` and
    ``app.adapters.memory_retrieval.InMemoryExplanationRepository`` call
    this exact function, guaranteeing identical accept/reject decisions by
    construction, not merely by matching test expectations."""
    if packet.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
        if not feature_contributions or rule_components:
            raise ExplanationAggregateError(
                f"ExplanationPacket {packet.explanation_id}: LOGISTIC_REGRESSION requires a "
                "non-empty feature_contributions family and zero rule_components rows."
            )
    else:
        if not rule_components or feature_contributions:
            raise ExplanationAggregateError(
                f"ExplanationPacket {packet.explanation_id}: DETERMINISTIC_RULES requires a "
                "non-empty rule_components family and zero feature_contributions rows."
            )
    for feature_value in feature_contributions:
        if feature_value.explanation_id != packet.explanation_id:
            raise ExplanationAggregateError(
                f"FeatureContribution {feature_value.feature_contribution_id} explanation_id "
                f"{feature_value.explanation_id} does not match ExplanationPacket "
                f"{packet.explanation_id}."
            )
    for rule_value in rule_components:
        if rule_value.explanation_id != packet.explanation_id:
            raise ExplanationAggregateError(
                f"RuleExplanationComponent {rule_value.rule_component_id} explanation_id "
                f"{rule_value.explanation_id} does not match ExplanationPacket "
                f"{packet.explanation_id}."
            )


def recompute_explanation_checksum(
    packet: ExplanationPacket,
    feature_contributions: list[FeatureContribution],
    rule_components: list[RuleExplanationComponent],
) -> str:
    """Sha256 hex digest over ``packet``'s canonical JSON representation
    plus its one present ordered child collection -- see module section
    docstring above."""
    sorted_features = sorted(feature_contributions, key=lambda value: value.feature_position)
    sorted_rules = sorted(rule_components, key=lambda value: value.stable_order)
    canonical: dict[str, Any] = {
        "explanation_id": str(packet.explanation_id),
        "schema_version": packet.schema_version,
        "explanation_kind": packet.explanation_kind.value,
        "explanation_generator_id": packet.explanation_generator_id,
        "explanation_generator_version": packet.explanation_generator_version,
        "dataset_snapshot_id": (
            str(packet.dataset_snapshot_id) if packet.dataset_snapshot_id is not None else None
        ),
        "scenario_id": str(packet.scenario_id) if packet.scenario_id is not None else None,
        "assessment_id": str(packet.assessment_id) if packet.assessment_id is not None else None,
        "model_id": str(packet.model_id) if packet.model_id is not None else None,
        "model_version": packet.model_version,
        "training_run_id": (
            str(packet.training_run_id) if packet.training_run_id is not None else None
        ),
        "ruleset_id": packet.ruleset_id,
        "ruleset_version": packet.ruleset_version,
        "retrieval_run_id": (
            str(packet.retrieval_run_id) if packet.retrieval_run_id is not None else None
        ),
        "evidence_bundle_id": (
            str(packet.evidence_bundle_id) if packet.evidence_bundle_id is not None else None
        ),
        "raw_probability": packet.raw_probability,
        "calibrated_probability": packet.calibrated_probability,
        "threshold": packet.threshold,
        "calibration_present": packet.calibration_present,
        "uncertainty_lower": packet.uncertainty_lower,
        "uncertainty_upper": packet.uncertainty_upper,
        "should_abstain": packet.should_abstain,
        "abstention_reason_codes": list(packet.abstention_reason_codes),
        "abstention_rationale": packet.abstention_rationale,
        "warnings": [warning.value for warning in packet.warnings],
        "is_synthetic": packet.is_synthetic,
        "provenance": packet.provenance.model_dump(mode="json"),
        "feature_contributions": [
            {
                "feature_contribution_id": str(value.feature_contribution_id),
                "feature_position": value.feature_position,
                "feature_name": value.feature_name,
                "feature_set_version": value.feature_set_version,
                "raw_value": value.raw_value,
                "preprocessed_value": value.preprocessed_value,
                "coefficient": value.coefficient,
                "contribution": value.contribution,
            }
            for value in sorted_features
        ],
        "rule_components": [
            {
                "rule_component_id": str(value.rule_component_id),
                "rule_id": value.rule_id.value,
                "rule_version": value.rule_version,
                "stable_order": value.stable_order,
                "triggered": value.triggered,
                "contribution": value.contribution,
                "supporting_evidence_ids": [str(sid) for sid in value.supporting_evidence_ids],
                "description": value.description,
                "warning": value.warning,
            }
            for value in sorted_rules
        ],
    }
    serialized = json.dumps(canonical, sort_keys=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def explanation_packet_to_row(packet: ExplanationPacket) -> dict[str, Any]:
    return {
        "explanation_id": packet.explanation_id,
        "schema_version": packet.schema_version,
        "explanation_kind": packet.explanation_kind.value,
        "explanation_generator_id": packet.explanation_generator_id,
        "explanation_generator_version": packet.explanation_generator_version,
        "dataset_snapshot_id": packet.dataset_snapshot_id,
        "scenario_id": packet.scenario_id,
        "assessment_id": packet.assessment_id,
        "model_id": packet.model_id,
        "model_version": packet.model_version,
        "training_run_id": packet.training_run_id,
        "ruleset_id": packet.ruleset_id,
        "ruleset_version": packet.ruleset_version,
        "retrieval_run_id": packet.retrieval_run_id,
        "evidence_bundle_id": packet.evidence_bundle_id,
        "raw_probability": packet.raw_probability,
        "calibrated_probability": packet.calibrated_probability,
        "threshold": packet.threshold,
        "calibration_present": packet.calibration_present,
        "uncertainty_lower": packet.uncertainty_lower,
        "uncertainty_upper": packet.uncertainty_upper,
        "should_abstain": packet.should_abstain,
        "abstention_reason_codes": list(packet.abstention_reason_codes),
        "abstention_rationale": packet.abstention_rationale,
        "warnings": [warning.value for warning in packet.warnings],
        "provenance": packet.provenance.model_dump(mode="json"),
        "created_at": packet.created_at,
        "disclosure": packet.disclosure,
        "checksum": packet.checksum,
    }


_EXPLANATION_ROOT_FLOAT_FIELDS = (
    "raw_probability",
    "calibrated_probability",
    "threshold",
    "uncertainty_lower",
    "uncertainty_upper",
)
_FEATURE_CONTRIBUTION_FLOAT_FIELDS = (
    "raw_value",
    "preprocessed_value",
    "coefficient",
    "contribution",
)
_RULE_COMPONENT_FLOAT_FIELDS = ("contribution",)


def _check_row_floats_finite(row: RowMapping, fields: tuple[str, ...], *, label: str) -> None:
    """Non-finite-value load-boundary guard (plan section L's updated
    Decision 3, added 2026-08-01): a ``NaN``/``+inf``/``-inf`` value could
    only reach the database via a bypass of the ORM's Python-side
    ``FiniteFloat`` construction-time guard -- detected and rejected here,
    before checksum recomputation, reusing ``ChecksumIntegrityError``'s
    "corrupted persisted state" semantics rather than a new class."""
    for field in fields:
        value = row[field]
        if value is not None and (math.isnan(value) or math.isinf(value)):
            raise ChecksumIntegrityError(
                f"{label} carries a non-finite value in column {field!r} ({value!r}) -- "
                "corrupted persisted state, rejected before checksum recomputation."
            )


def row_to_feature_contribution(row: RowMapping) -> FeatureContribution:
    _check_row_floats_finite(row, _FEATURE_CONTRIBUTION_FLOAT_FIELDS, label="FeatureContribution")
    return FeatureContribution(
        feature_contribution_id=row["feature_contribution_id"],
        explanation_id=row["explanation_id"],
        feature_position=row["feature_position"],
        feature_name=row["feature_name"],
        feature_set_version=row["feature_set_version"],
        raw_value=row["raw_value"],
        preprocessed_value=row["preprocessed_value"],
        coefficient=row["coefficient"],
        contribution=row["contribution"],
    )


def feature_contribution_to_row(value: FeatureContribution) -> dict[str, Any]:
    return {
        "feature_contribution_id": value.feature_contribution_id,
        "explanation_id": value.explanation_id,
        "feature_position": value.feature_position,
        "feature_name": value.feature_name,
        "feature_set_version": value.feature_set_version,
        "raw_value": value.raw_value,
        "preprocessed_value": value.preprocessed_value,
        "coefficient": value.coefficient,
        "contribution": value.contribution,
    }


def rule_explanation_component_to_row(value: RuleExplanationComponent) -> dict[str, Any]:
    return {
        "rule_component_id": value.rule_component_id,
        "explanation_id": value.explanation_id,
        "rule_id": value.rule_id.value,
        "rule_version": value.rule_version,
        "stable_order": value.stable_order,
        "triggered": value.triggered,
        "contribution": value.contribution,
        "supporting_evidence_ids": [str(sid) for sid in value.supporting_evidence_ids],
        "description": value.description,
        "warning": value.warning,
    }


def row_to_rule_explanation_component(row: RowMapping) -> RuleExplanationComponent:
    _check_row_floats_finite(row, _RULE_COMPONENT_FLOAT_FIELDS, label="RuleExplanationComponent")
    return RuleExplanationComponent(
        rule_component_id=row["rule_component_id"],
        explanation_id=row["explanation_id"],
        rule_id=RuleComponentKind(row["rule_id"]),
        rule_version=row["rule_version"],
        stable_order=row["stable_order"],
        triggered=row["triggered"],
        contribution=row["contribution"],
        supporting_evidence_ids=tuple(UUID(sid) for sid in row["supporting_evidence_ids"]),
        description=row["description"],
        warning=row["warning"],
    )


def row_to_explanation_packet(
    row: RowMapping,
    feature_contributions: list[FeatureContribution],
    rule_components: list[RuleExplanationComponent],
) -> ExplanationPacket:
    """Rebuilds an ``ExplanationPacket`` from a persisted row plus its one
    present, persisted-order child family -- verifying the non-finite-value
    load-boundary guard and the canonical checksum before returning. Raises
    ``ChecksumIntegrityError`` on either a non-finite loaded value or a
    checksum mismatch; a partially trusted ``ExplanationPacket`` is never
    returned."""
    _check_row_floats_finite(row, _EXPLANATION_ROOT_FLOAT_FIELDS, label="ExplanationPacket")

    packet = ExplanationPacket(
        explanation_id=row["explanation_id"],
        schema_version=row["schema_version"],
        explanation_kind=ExplanationKind(row["explanation_kind"]),
        explanation_generator_id=row["explanation_generator_id"],
        explanation_generator_version=row["explanation_generator_version"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        assessment_id=row["assessment_id"],
        model_id=row["model_id"],
        model_version=row["model_version"],
        training_run_id=row["training_run_id"],
        ruleset_id=row["ruleset_id"],
        ruleset_version=row["ruleset_version"],
        retrieval_run_id=row["retrieval_run_id"],
        evidence_bundle_id=row["evidence_bundle_id"],
        raw_probability=row["raw_probability"],
        calibrated_probability=row["calibrated_probability"],
        threshold=row["threshold"],
        calibration_present=row["calibration_present"],
        uncertainty_lower=row["uncertainty_lower"],
        uncertainty_upper=row["uncertainty_upper"],
        should_abstain=row["should_abstain"],
        abstention_reason_codes=tuple(row["abstention_reason_codes"]),
        abstention_rationale=row["abstention_rationale"],
        warnings=tuple(ExplanationWarning(warning) for warning in row["warnings"]),
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
        disclosure=row["disclosure"],
        checksum=row["checksum"],
    )
    recomputed = recompute_explanation_checksum(packet, feature_contributions, rule_components)
    if recomputed != packet.checksum:
        raise ChecksumIntegrityError(
            f"ExplanationPacket {row['explanation_id']} stored checksum {packet.checksum!r} "
            f"does not match recomputed checksum {recomputed!r}."
        )
    return packet


# --- Task 5A-4B: claim/citation/link/human-review-packet mapping/checksum
# (ADR-0013) ---
#
# ``recompute_human_review_packet_checksum`` is the one place the
# ``HumanReviewPacket`` checksum algorithm is defined (plan section L's
# Decision 4, adapting Decisions 1/3's identical pattern to a packet plus
# THREE ordered child collections instead of one): a fixed, ordered
# canonical ``dict`` of the packet's own fields (every field named in
# Decision 4 point 2) plus every claim/citation/link field, in persisted
# order, is ``json.dumps(..., sort_keys=False, separators=(",", ":"))``
# -serialized and sha256-hashed -- reused a fifth time, never reinvented.
# Both ``app.adapters.postgres.retrieval_repositories`` (write-time, in
# ``PostgresHumanReviewPacketRepository.add``, and load-time, in
# ``row_to_human_review_packet``) and ``app.adapters.memory_retrieval``
# (both write- and load-time) call this exact function, so adapter parity
# is guaranteed by construction.
#
# ``created_at``/``disclosure`` are excluded -- outside the checksum
# envelope, mirroring ``EvidenceBundle``'s/``ExplanationPacket``'s identical
# exclusions (Decision 4, point 3).


def recompute_human_review_packet_checksum(
    packet: HumanReviewPacket,
    claims: list[AnalysisClaim],
    citations: list[EvidenceCitation],
    links: list[ClaimEvidenceLink],
) -> str:
    """Sha256 hex digest over ``packet``'s canonical JSON representation
    plus its claims/citations/links, each in persisted ``stable_order`` --
    see module section docstring above. Covers **every field** of
    ``HumanReviewPacket``/``AnalysisClaim``/``EvidenceCitation``/
    ``ClaimEvidenceLink`` (Decision 4 point 2's corrected, field-by-field
    canonical set), not merely identifiers/ordering.
    """
    canonical: dict[str, Any] = {
        "packet_id": str(packet.packet_id),
        "schema_version": packet.schema_version,
        "dataset_snapshot_id": (
            str(packet.dataset_snapshot_id) if packet.dataset_snapshot_id is not None else None
        ),
        "scenario_id": str(packet.scenario_id) if packet.scenario_id is not None else None,
        "assessment_id": str(packet.assessment_id) if packet.assessment_id is not None else None,
        "explanation_id": str(packet.explanation_id),
        "evidence_bundle_id": str(packet.evidence_bundle_id),
        "explanation_kind": packet.explanation_kind.value,
        "raw_probability": packet.raw_probability,
        "calibrated_probability": packet.calibrated_probability,
        "risk_score": packet.risk_score,
        "risk_tier": packet.risk_tier.value if packet.risk_tier is not None else None,
        "threshold": packet.threshold,
        "should_abstain": packet.should_abstain,
        "abstention_reason_codes": list(packet.abstention_reason_codes),
        "uncertainty_lower": packet.uncertainty_lower,
        "uncertainty_upper": packet.uncertainty_upper,
        "supporting_evidence_count": packet.supporting_evidence_count,
        "contradicting_evidence_count": packet.contradicting_evidence_count,
        "missing_evidence_indicators": packet.missing_evidence_indicators,
        "baseline_vs_trained_comparison": packet.baseline_vs_trained_comparison,
        "model_version": packet.model_version,
        "ruleset_version": packet.ruleset_version,
        "is_synthetic": packet.is_synthetic,
        "provenance": packet.provenance.model_dump(mode="json"),
        "decision": packet.decision.value if packet.decision is not None else None,
        "reviewer_id": packet.reviewer_id,
        "rationale": packet.rationale,
        "decided_at": packet.decided_at.isoformat() if packet.decided_at is not None else None,
        "claims": [
            {
                "claim_id": str(claim.claim_id),
                "claim_type": claim.claim_type.value,
                "claim_text": claim.claim_text,
                "support_level": claim.support_level.value,
                "supporting_citation_ids": [str(cid) for cid in claim.supporting_citation_ids],
                "contradicting_citation_ids": [
                    str(cid) for cid in claim.contradicting_citation_ids
                ],
                "has_sufficient_support": claim.has_sufficient_support,
                "insufficient_support_reason": claim.insufficient_support_reason,
                "generator_id": claim.generator_id,
                "generator_version": claim.generator_version,
                "provenance": claim.provenance.model_dump(mode="json"),
                "dataset_snapshot_id": str(claim.dataset_snapshot_id),
                "scenario_id": str(claim.scenario_id),
                "assessment_id": (
                    str(claim.assessment_id) if claim.assessment_id is not None else None
                ),
                "is_synthetic": claim.is_synthetic,
            }
            for claim in claims
        ],
        "citations": [
            {
                "citation_id": str(citation.citation_id),
                "chunk_id": str(citation.chunk_id),
                "document_id": str(citation.document_id),
                "quoted_excerpt": citation.quoted_excerpt,
                "source_chunk_checksum": citation.source_chunk_checksum,
                "retrieval_score": citation.retrieval_score,
                "classification": citation.classification.value,
                "is_synthetic": citation.is_synthetic,
                "provenance": citation.provenance.model_dump(mode="json"),
                "created_at": citation.created_at.isoformat(),
            }
            for citation in citations
        ],
        "links": [
            {
                "link_id": str(link.link_id),
                "claim_id": str(link.claim_id),
                "citation_id": str(link.citation_id),
                "relationship": link.relationship.value,
                "link_version": link.link_version,
                "is_synthetic": link.is_synthetic,
                "provenance": link.provenance.model_dump(mode="json"),
                "created_at": link.created_at.isoformat(),
            }
            for link in links
        ],
    }
    serialized = json.dumps(canonical, sort_keys=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def analysis_claim_to_row(
    claim: AnalysisClaim, *, packet_id: UUID, stable_order: int
) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "packet_id": packet_id,
        "claim_type": claim.claim_type.value,
        "claim_text": claim.claim_text,
        "support_level": claim.support_level.value,
        "supporting_citation_ids": [str(cid) for cid in claim.supporting_citation_ids],
        "contradicting_citation_ids": [str(cid) for cid in claim.contradicting_citation_ids],
        "has_sufficient_support": claim.has_sufficient_support,
        "insufficient_support_reason": claim.insufficient_support_reason,
        "generator_id": claim.generator_id,
        "generator_version": claim.generator_version,
        "provenance": claim.provenance.model_dump(mode="json"),
        "dataset_snapshot_id": claim.dataset_snapshot_id,
        "scenario_id": claim.scenario_id,
        "assessment_id": claim.assessment_id,
        "stable_order": stable_order,
    }


def row_to_analysis_claim(row: RowMapping) -> AnalysisClaim:
    return AnalysisClaim(
        claim_id=row["claim_id"],
        claim_type=ClaimType(row["claim_type"]),
        claim_text=row["claim_text"],
        support_level=EvidenceReliability(row["support_level"]),
        supporting_citation_ids=[UUID(cid) for cid in row["supporting_citation_ids"]],
        contradicting_citation_ids=[UUID(cid) for cid in row["contradicting_citation_ids"]],
        has_sufficient_support=row["has_sufficient_support"],
        insufficient_support_reason=row["insufficient_support_reason"],
        generator_id=row["generator_id"],
        generator_version=row["generator_version"],
        provenance=Provenance.model_validate(row["provenance"]),
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        assessment_id=row["assessment_id"],
    )


def evidence_citation_to_row(
    citation: EvidenceCitation, *, packet_id: UUID, stable_order: int
) -> dict[str, Any]:
    return {
        "citation_id": citation.citation_id,
        "packet_id": packet_id,
        "chunk_id": citation.chunk_id,
        "document_id": citation.document_id,
        "quoted_excerpt": citation.quoted_excerpt,
        "source_chunk_checksum": citation.source_chunk_checksum,
        "retrieval_score": citation.retrieval_score,
        "classification": citation.classification.value,
        "provenance": citation.provenance.model_dump(mode="json"),
        "created_at": citation.created_at,
        "stable_order": stable_order,
    }


def row_to_evidence_citation(row: RowMapping) -> EvidenceCitation:
    return EvidenceCitation(
        citation_id=row["citation_id"],
        chunk_id=row["chunk_id"],
        document_id=row["document_id"],
        quoted_excerpt=row["quoted_excerpt"],
        source_chunk_checksum=row["source_chunk_checksum"],
        retrieval_score=row["retrieval_score"],
        classification=EvidentiaryStance(row["classification"]),
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
    )


def claim_evidence_link_to_row(
    link: ClaimEvidenceLink, *, packet_id: UUID, stable_order: int
) -> dict[str, Any]:
    return {
        "link_id": link.link_id,
        "packet_id": packet_id,
        "claim_id": link.claim_id,
        "citation_id": link.citation_id,
        "relationship": link.relationship.value,
        "link_version": link.link_version,
        "provenance": link.provenance.model_dump(mode="json"),
        "created_at": link.created_at,
        "stable_order": stable_order,
    }


def row_to_claim_evidence_link(row: RowMapping) -> ClaimEvidenceLink:
    return ClaimEvidenceLink(
        link_id=row["link_id"],
        claim_id=row["claim_id"],
        citation_id=row["citation_id"],
        relationship=ClaimEvidenceRelationship(row["relationship"]),
        link_version=row["link_version"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
    )


def human_review_packet_to_row(packet: HumanReviewPacket) -> dict[str, Any]:
    return {
        "packet_id": packet.packet_id,
        "schema_version": packet.schema_version,
        "dataset_snapshot_id": packet.dataset_snapshot_id,
        "scenario_id": packet.scenario_id,
        "assessment_id": packet.assessment_id,
        "explanation_id": packet.explanation_id,
        "evidence_bundle_id": packet.evidence_bundle_id,
        "explanation_kind": packet.explanation_kind.value,
        "raw_probability": packet.raw_probability,
        "calibrated_probability": packet.calibrated_probability,
        "risk_score": packet.risk_score,
        "risk_tier": packet.risk_tier.value if packet.risk_tier is not None else None,
        "threshold": packet.threshold,
        "should_abstain": packet.should_abstain,
        "abstention_reason_codes": list(packet.abstention_reason_codes),
        "uncertainty_lower": packet.uncertainty_lower,
        "uncertainty_upper": packet.uncertainty_upper,
        "supporting_evidence_count": packet.supporting_evidence_count,
        "contradicting_evidence_count": packet.contradicting_evidence_count,
        "missing_evidence_indicators": packet.missing_evidence_indicators,
        "baseline_vs_trained_comparison": packet.baseline_vs_trained_comparison,
        "model_version": packet.model_version,
        "ruleset_version": packet.ruleset_version,
        "provenance": packet.provenance.model_dump(mode="json"),
        "decision": packet.decision.value if packet.decision is not None else None,
        "reviewer_id": packet.reviewer_id,
        "rationale": packet.rationale,
        "decided_at": packet.decided_at,
        "created_at": packet.created_at,
        "disclosure": packet.disclosure,
        "checksum": packet.checksum,
    }


def row_to_human_review_packet(
    row: RowMapping,
    claims: list[AnalysisClaim],
    citations: list[EvidenceCitation],
    links: list[ClaimEvidenceLink],
) -> HumanReviewPacket:
    """Rebuilds a ``HumanReviewPacket`` from a persisted row plus its
    persisted-order claims/citations/links -- verifying the canonical
    checksum before returning. Raises ``ChecksumIntegrityError`` on
    mismatch; a partially trusted ``HumanReviewPacket`` is never returned.
    """
    packet = HumanReviewPacket(
        packet_id=row["packet_id"],
        schema_version=row["schema_version"],
        dataset_snapshot_id=row["dataset_snapshot_id"],
        scenario_id=row["scenario_id"],
        assessment_id=row["assessment_id"],
        explanation_id=row["explanation_id"],
        evidence_bundle_id=row["evidence_bundle_id"],
        explanation_kind=ExplanationKind(row["explanation_kind"]),
        raw_probability=row["raw_probability"],
        calibrated_probability=row["calibrated_probability"],
        risk_score=row["risk_score"],
        risk_tier=RiskTier(row["risk_tier"]) if row["risk_tier"] is not None else None,
        threshold=row["threshold"],
        should_abstain=row["should_abstain"],
        abstention_reason_codes=tuple(row["abstention_reason_codes"]),
        uncertainty_lower=row["uncertainty_lower"],
        uncertainty_upper=row["uncertainty_upper"],
        supporting_evidence_count=row["supporting_evidence_count"],
        contradicting_evidence_count=row["contradicting_evidence_count"],
        missing_evidence_indicators=row["missing_evidence_indicators"],
        baseline_vs_trained_comparison=row["baseline_vs_trained_comparison"],
        model_version=row["model_version"],
        ruleset_version=row["ruleset_version"],
        provenance=Provenance.model_validate(row["provenance"]),
        decision=ReviewStatus(row["decision"]) if row["decision"] is not None else None,
        reviewer_id=row["reviewer_id"],
        rationale=row["rationale"],
        decided_at=row["decided_at"],
        created_at=row["created_at"],
        disclosure=row["disclosure"],
        checksum=row["checksum"],
    )
    recomputed = recompute_human_review_packet_checksum(packet, claims, citations, links)
    if recomputed != packet.checksum:
        raise ChecksumIntegrityError(
            f"HumanReviewPacket {row['packet_id']} stored checksum {packet.checksum!r} does "
            f"not match recomputed checksum {recomputed!r}."
        )
    return packet


# --- Task 5A-5: retrieval-evaluation result / ground-truth-label mapping
# (ADR-0013) ---
#
# Deliberately NO checksum-computation function in this section -- Decision 5
# (plan section L) makes this a deliberate asymmetry from every other Phase
# 5A aggregate. Plain row <-> domain-type conversions only.


def retrieval_evaluation_result_to_row(result: RetrievalEvaluationResult) -> dict[str, Any]:
    return {
        "result_id": result.result_id,
        "run_id": result.run_id,
        "scenario_id": result.scenario_id,
        "metric_name": result.metric_name,
        "metric_value": result.metric_value,
        "undefined_reason": result.undefined_reason,
        "provenance": result.provenance.model_dump(mode="json"),
        "created_at": result.created_at,
        "disclosure": result.disclosure,
    }


def row_to_retrieval_evaluation_result(row: RowMapping) -> RetrievalEvaluationResult:
    metric_value = row["metric_value"]
    if metric_value is not None and (math.isnan(metric_value) or math.isinf(metric_value)):
        raise ChecksumIntegrityError(
            f"RetrievalEvaluationResult {row['result_id']} carries a non-finite "
            f"metric_value ({metric_value!r}) -- corrupted persisted state."
        )
    return RetrievalEvaluationResult(
        result_id=row["result_id"],
        run_id=row["run_id"],
        scenario_id=row["scenario_id"],
        metric_name=row["metric_name"],
        metric_value=metric_value,
        undefined_reason=row["undefined_reason"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
        disclosure=row["disclosure"],
    )


def retrieval_ground_truth_label_to_row(label: RetrievalGroundTruthLabel) -> dict[str, Any]:
    return {
        "label_id": label.label_id,
        "scenario_id": label.scenario_id,
        "evidence_chunk_id": label.evidence_chunk_id,
        "relevance_label": label.relevance_label.value,
        "rationale": label.rationale,
        "provenance": label.provenance.model_dump(mode="json"),
    }


def row_to_retrieval_ground_truth_label(row: RowMapping) -> RetrievalGroundTruthLabel:
    return RetrievalGroundTruthLabel(
        label_id=row["label_id"],
        scenario_id=row["scenario_id"],
        evidence_chunk_id=row["evidence_chunk_id"],
        relevance_label=RetrievalRelevanceLabel(row["relevance_label"]),
        rationale=row["rationale"],
        provenance=Provenance.model_validate(row["provenance"]),
    )
