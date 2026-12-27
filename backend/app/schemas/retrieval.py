"""Phase 5A retrieval-run and evidence-bundle domain contracts (ADR-0013,
Task 5A-2B).

These four frozen, ``extra="forbid"`` types are the domain contracts backed
by this same task's ORM tables (``backend/app/db/retrieval_run_models.py``)
and Alembic migration -- **Blocker 1 resolution** (plan section L): they are
defined here, in Task 5A-2B, not deferred to Task 5A-3, since a mapper
cannot be written against an undefined type.

``RankedEvidenceItem`` is reused as **both** the shape of one persisted
``retrieval_results`` row **and** the shape of one entry in
``EvidenceBundle.items`` -- there is no separate ``RankedRetrievalResult``
type (plan section G's field-list reconciliation).

Task 5A-2B never executes retrieval -- it only ever receives and persists a
complete, already-finished run aggregate. No checksum-computation or
ownership-validation logic lives in this module; those are this task's
persistence layer's responsibility (Part 2 of this task), not this pure
schema layer's.

``RetrievalConfiguration.retriever_version`` is as far as this task's
knowledge of the retriever goes -- no BM25 ``k1``/``b`` parameters or any
tokenization/normalization/corpus-statistics field belongs here; those are
Task 5A-3's ``ranking_config_version``-style concerns.
"""

import math
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import (
    EvidenceDocumentType,
    EvidentiaryStance,
    FictionalSourceCategory,
    RetrievalRunStatus,
    RetrievalWarning,
)
from app.schemas.provenance import Provenance
from app.schemas.validators import UtcDatetime

# Fixed disclosure constant, mirroring DatasetManifest.disclosure's role
# (app.evaluation.dataset.DISCLOSURE_TEXT / services.inference.
# _INFERENCE_DISCLOSURE_TEXT): identical across every bundle, so it carries
# no independent tamper-detection value and is explicitly outside the
# checksum envelope (plan section G's field-list reconciliation). Callers
# (this task's future persistence/service layer) pass this constant in
# explicitly -- it is not a field default, matching DatasetManifest's own
# ``disclosure: str = Field(min_length=1)`` convention.
EVIDENCE_BUNDLE_DISCLOSURE_TEXT = (
    "Synthetic benchmark environment only. This evidence bundle was retrieved from a "
    "fictional, generator-produced evidence corpus against an immutable dataset "
    "snapshot; it does not establish real-world or military predictive validity and "
    "authorizes no operational or autonomous action. See ADR-0013."
)


class RetrievalFilterSpecification(BaseModel):
    """Bounded, typed retrieval filter predicate -- deliberately not an
    arbitrary caller-defined dictionary (plan section L's constraint)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed_source_categories: list[FictionalSourceCategory] = Field(default_factory=list)
    document_type_filter: list[EvidenceDocumentType] = Field(default_factory=list)
    timestamp_range_start: UtcDatetime | None = None
    timestamp_range_end: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_timestamp_range(self) -> Self:
        if (
            self.timestamp_range_start is not None
            and self.timestamp_range_end is not None
            and self.timestamp_range_end <= self.timestamp_range_start
        ):
            raise ValueError(
                "timestamp_range_end must be greater than timestamp_range_start"
            )
        return self


class RetrievalConfiguration(BaseModel):
    """An independently registered, immutable retrieval-configuration
    record (plan section L's "Aggregate and transaction boundaries"): a
    config is written once, or reused by id across many runs, and is never
    part of any single run's transaction.

    ``tie_break_strategy`` is a named/versioned strategy identifier only
    (e.g. ``"chunk_id_ascending"``) -- never actual tie-break logic, which
    is Task 5A-3's responsibility.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    retrieval_configuration_id: UUID
    schema_version: str
    retriever_name: str
    retriever_version: str
    query_construction_version: str
    top_k: int
    filter_specification: RetrievalFilterSpecification
    tie_break_strategy: str
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime

    @model_validator(mode="after")
    def _check_top_k(self) -> Self:
        if self.top_k <= 0:
            raise ValueError("top_k must be a positive integer")
        return self


class RetrievalRun(BaseModel):
    """A complete, already-finished retrieval-execution aggregate root
    (plan section L's "Aggregate and transaction boundaries").

    ``query_manifest`` is a small, bounded, flat string-to-string mapping --
    a trusted, already-validated denormalized reference/summary of the
    query that produced this run. It is deliberately not modeled as
    ``RetrievalQuery`` itself, which belongs to Task 5A-3's actual
    query-construction work.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    retrieval_run_id: UUID
    retrieval_configuration_id: UUID
    dataset_snapshot_id: UUID
    scenario_id: UUID
    schema_version: str
    status: RetrievalRunStatus
    query_manifest: dict[str, str]
    warnings: list[RetrievalWarning]
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime


class RankedEvidenceItem(BaseModel):
    """One ranked retrieval result. Reused, unchanged, as both a persisted
    ``retrieval_results`` row shape and an ``EvidenceBundle.items`` entry
    shape (plan section G's field-list reconciliation) -- there is no
    separate ``RankedRetrievalResult`` type."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_chunk_id: UUID
    evidence_document_id: UUID
    rank: int
    score: float
    classification: EvidentiaryStance

    @model_validator(mode="after")
    def _check_rank_and_score(self) -> Self:
        if self.rank < 0:
            raise ValueError("rank must be a non-negative integer")
        if not math.isfinite(self.score):
            raise ValueError("score must be finite (not inf/-inf/nan)")
        return self


class EvidenceBundle(BaseModel):
    """The denormalized, checksum-protected snapshot of one completed
    ``RetrievalRun`` (plan section G, as reconciled 2026-07-29).

    An ``EvidenceBundle`` cannot exist without a completed ``RetrievalRun``
    (plan section L's "Aggregate and transaction boundaries") -- that
    invariant is enforced by this task's persistence layer (Part 2), not by
    this schema.

    ``created_at`` and ``disclosure`` are explicitly **outside** the
    checksum envelope (plan section G's field-list reconciliation); the
    checksum algorithm itself is Part 2's responsibility, not defined here.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    bundle_id: UUID
    schema_version: str
    dataset_snapshot_id: UUID
    scenario_id: UUID
    retrieval_configuration_id: UUID
    retrieval_run_id: UUID
    items: list[RankedEvidenceItem]
    warnings: list[RetrievalWarning]
    missing_evidence_indicators: bool
    provenance: Provenance
    checksum: str
    is_synthetic: Literal[True] = True
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check_items(self) -> Self:
        ranks = [item.rank for item in self.items]
        if len(ranks) != len(set(ranks)):
            raise ValueError("items must have unique ranks")
        return self
