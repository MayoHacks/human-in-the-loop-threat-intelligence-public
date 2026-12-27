"""Phase 5A synthetic evidence-corpus domain contracts (ADR-0013, Task 5A-1).

``EvidenceDocument``/``EvidenceChunk`` are a **new, separate concept** from
the existing Phase 2 ``EvidenceItem`` (``backend/app/schemas/evidence.py``,
used as deterministic-scoring input via ``Assessment.evidence_ids``). This
module's records represent a retrievable, chunked, fictional text corpus
generated against an immutable Phase 4A dataset snapshot; they never
replace or rename ``EvidenceItem``, and cross-referencing it
(``related_evidence_item_ids``) is always optional.

Retrieval-evaluation ground truth (``RetrievalGroundTruthLabel``,
``backend/app/schemas/retrieval_evaluation.py``) is a wholly separate
schema, never imported here and never a field on any schema in this
module -- see ``backend/app/schemas/metadata_visibility.py`` for the
enforced classification and the structural isolation test in
``backend/tests/unit/schemas/test_retrieval_evaluation_isolation.py``.

Everything here is pure, frozen, and reuses this codebase's existing
provenance/checksum/``is_synthetic`` vocabulary (``app.schemas.provenance``,
``app.schemas.validators``) rather than inventing parallel wrapper types.
"""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.content_safety import reject_operational_language
from app.schemas.enums import (
    EvidenceDocumentType,
    EvidenceReliability,
    EvidentiaryStance,
    FictionalSourceCategory,
)
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText, UtcDatetime

# EvidenceDocument.content must pass both SafeText's existing real-data-
# indicator check and the new operational-language check -- one combined
# annotated type rather than two differently-shaped validators.
EvidenceDocumentContent = Annotated[SafeText, AfterValidator(reject_operational_language)]


class EvidenceDocument(BaseModel):
    """One retrievable, fictional evidence document belonging to a single
    ``EvidenceCorpusManifest`` generation run, scoped to one scenario
    within one immutable dataset snapshot.

    Content is deliberately neutral fictional source material: the
    stance/classification a human analyst would care about lives only in
    ``evidentiary_stance`` (an authored corpus property, retrievable) and,
    separately, in ``RetrievalGroundTruthLabel`` (evaluation-only, never
    referenced from this module) -- never embedded as wording inside
    ``content`` itself.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_document_id: UUID
    evidence_corpus_id: UUID
    dataset_snapshot_id: UUID
    scenario_id: UUID
    document_type: EvidenceDocumentType
    source_category: FictionalSourceCategory
    document_timestamp: UtcDatetime
    content: EvidenceDocumentContent
    evidentiary_stance: EvidentiaryStance
    reliability: EvidenceReliability | None = None
    content_checksum: str
    schema_version: str
    related_entity_ids: list[UUID] = Field(default_factory=list)
    related_evidence_item_ids: list[UUID] = Field(default_factory=list)
    is_synthetic: Literal[True] = True
    provenance: Provenance


class EvidenceChunk(BaseModel):
    """One deterministically produced, character-offset-addressed chunk
    of an ``EvidenceDocument``'s content. Produced only by
    ``backend/app/retrieval/chunking.py``'s pure ``chunk_document``
    function -- never constructed by hand outside tests/fixtures."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_chunk_id: UUID
    evidence_document_id: UUID
    evidence_corpus_id: UUID
    dataset_snapshot_id: UUID
    scenario_id: UUID
    chunk_index: int
    start_char: int
    end_char: int
    content: SafeText
    document_timestamp: UtcDatetime
    source_category: FictionalSourceCategory
    content_checksum: str
    schema_version: str
    is_synthetic: Literal[True] = True
    provenance: Provenance

    @model_validator(mode="after")
    def _check_char_offsets(self) -> Self:
        if self.start_char < 0:
            raise ValueError("start_char must be non-negative")
        if self.end_char <= self.start_char:
            raise ValueError("end_char must be greater than start_char")
        return self


class EvidenceCorpusManifest(BaseModel):
    """Full lineage and integrity record for one
    ``generate_evidence_corpus`` run, mirroring ``DatasetManifest``'s role
    in Phase 4A. Append-only: regenerating a corpus for the same dataset
    snapshot always inserts a new manifest, never overwrites one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest_id: UUID
    dataset_snapshot_id: UUID
    scenario_ids: list[UUID]
    generator_id: str
    generator_version: str
    generator_config_version: str
    seed: int
    document_count: int
    chunk_count: int
    content_checksum: str
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime


class ChunkingConfig(BaseModel):
    """Versioned chunking constants. Changing any bound requires bumping
    ``version``, which changes every derived chunk id deterministically
    (see ``backend/app/retrieval/chunking.py``'s ``uuid5`` scheme) --
    no silent drift."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_chars: int
    min_chars: int
    overlap_chars: int
    version: str

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.min_chars <= 0:
            raise ValueError("min_chars must be a positive integer")
        if self.max_chars <= self.min_chars:
            raise ValueError("max_chars must be greater than min_chars")
        if self.overlap_chars < 0:
            raise ValueError("overlap_chars must be non-negative")
        if self.overlap_chars >= self.max_chars:
            raise ValueError("overlap_chars must be less than max_chars")
        return self
