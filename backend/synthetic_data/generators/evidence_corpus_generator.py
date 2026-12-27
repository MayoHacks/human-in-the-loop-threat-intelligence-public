"""Deterministic sibling generator for the Phase 5A synthetic evidence
corpus (ADR-0013, plan section B, resolves architecture-reviewer finding
AR-3).

Mirrors ``scenario_generator.py``'s determinism conventions exactly: every
id and offset is derived from a single seeded ``random.Random`` instance,
never from wall-clock time or bare ``uuid4()``.

**Hard import constraint (AR-3):** this module imports only from
``synthetic_data`` (its own package), ``app.schemas`` (frozen domain
models), and ``app.retrieval.chunking`` (the pure, no-I/O chunker this
same task defines). It never imports ``app.evaluation``, ``app.repositories``,
or ``app.services`` -- doing so would reverse the established
``app -> synthetic_data`` dependency direction and create an import cycle
with ``app.evaluation.dataset``. This function receives already-resolved
``scenarios: list[Scenario]`` as a plain argument; resolving a
``DatasetManifest`` and regenerating the matching ``Scenario`` objects is a
**service-layer** responsibility for a later, separately scoped task, not
this generator's.

Content is deliberately neutral fictional source material: no document's
``content`` ever mentions "supporting evidence", "contradicting evidence",
"ground truth", "expected answer", or any other stance/label wording. The
authored classification lives only in ``EvidentiaryStance`` (retrievable
metadata) and, separately, in ``RetrievalGroundTruthLabel`` (evaluation-only,
never referenced by document/chunk content).
"""

import hashlib
import json
import random
from datetime import datetime, timedelta
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from app.retrieval.chunking import chunk_document
from app.schemas.enums import (
    EntityType,
    EvidenceDocumentType,
    EvidenceReliability,
    EvidentiaryStance,
    FictionalSourceCategory,
    ProvenanceOrigin,
    RetrievalRelevanceLabel,
)
from app.schemas.evidence_corpus import (
    ChunkingConfig,
    EvidenceChunk,
    EvidenceCorpusManifest,
    EvidenceDocument,
)
from app.schemas.provenance import GenerationMetadata, Provenance
from app.schemas.retrieval_evaluation import RetrievalGroundTruthLabel
from app.schemas.scenario import Scenario
from app.schemas.validators import UTC_EPOCH
from synthetic_data.generators.name_pools import NAME_POOLS
from synthetic_data.generators.text_templates import EVIDENCE_DOCUMENT_CONTENT_TEMPLATES

GENERATOR_NAME = "evidence-corpus-generator"
GENERATOR_VERSION = "0.1.0"

EVIDENCE_DOCUMENT_SCHEMA_VERSION = "evidence-document-v1"

_DOCUMENT_TYPES: tuple[EvidenceDocumentType, ...] = tuple(EvidenceDocumentType)
_SOURCE_CATEGORIES: tuple[FictionalSourceCategory, ...] = tuple(FictionalSourceCategory)
_STANCES: tuple[EvidentiaryStance, ...] = tuple(EvidentiaryStance)
_RELIABILITIES: tuple[EvidenceReliability, ...] = tuple(EvidenceReliability)

# An evidence-corpus document's evidentiary_stance is authored corpus
# metadata; this table is a pure, deterministic mapping from that authored
# stance to the separate, evaluation-only RetrievalRelevanceLabel truth
# used only by a future retrieval-evaluation benchmark. NEUTRAL and
# AMBIGUOUS both map to IRRELEVANT: neither asserts the chunk answers a
# retrieval query, only CONTRADICTING and SUPPORTING content does.
_RELEVANCE_LABEL_BY_STANCE: dict[EvidentiaryStance, RetrievalRelevanceLabel] = {
    EvidentiaryStance.SUPPORTING: RetrievalRelevanceLabel.RELEVANT,
    EvidentiaryStance.CONTRADICTING: RetrievalRelevanceLabel.CONTRADICTING,
    EvidentiaryStance.NEUTRAL: RetrievalRelevanceLabel.IRRELEVANT,
    EvidentiaryStance.AMBIGUOUS: RetrievalRelevanceLabel.IRRELEVANT,
}


class EvidenceCorpusGeneratorConfig(BaseModel):
    """Plain, frozen generation configuration -- no wall-clock or global
    state tied to its defaults."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    documents_per_scenario_range: tuple[int, int]
    config_version: str
    chunking: ChunkingConfig

    @model_validator(mode="after")
    def _check_range(self) -> Self:
        low, high = self.documents_per_scenario_range
        if low <= 0:
            raise ValueError("documents_per_scenario_range lower bound must be positive")
        if high < low:
            raise ValueError("documents_per_scenario_range upper bound must be >= lower bound")
        return self


class EvidenceCorpusGenerationResult(BaseModel):
    """Bundled output of one ``generate_evidence_corpus`` run.
    ``ground_truth_labels`` is kept in its own, distinctly typed list --
    never merged into ``documents``/``chunks`` or a generic dict -- so the
    evaluation-only content stays structurally separable from retrievable
    content even before persistence exists."""

    model_config = ConfigDict(frozen=True)

    manifest: EvidenceCorpusManifest
    documents: list[EvidenceDocument]
    chunks: list[EvidenceChunk]
    ground_truth_labels: list[RetrievalGroundTruthLabel]


def _new_id(rng: random.Random) -> UUID:
    return UUID(int=rng.getrandbits(128), version=4)


def _offset_datetime(rng: random.Random, base: datetime, max_seconds: int) -> datetime:
    return base + timedelta(seconds=rng.randint(0, max_seconds))


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_generation_provenance(
    rng: random.Random, seed: int, generated_at: datetime
) -> Provenance:
    return Provenance(
        source_system=GENERATOR_NAME,
        source_id=str(_new_id(rng)),
        retrieved_or_ingested_at=generated_at,
        transformation_chain=["generated"],
        origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
        generation_metadata=GenerationMetadata(
            generator_name=GENERATOR_NAME,
            generator_version=GENERATOR_VERSION,
            seed=seed,
            generated_at=generated_at,
        ),
    )


def _compute_manifest_checksum(documents: list[EvidenceDocument]) -> str:
    """Sha256 hex digest over canonical (sorted-key) JSON of every
    document's ``(evidence_document_id, content_checksum)`` pair, sorted
    by ``evidence_document_id`` -- same pattern as
    ``app.evaluation.dataset.compute_dataset_checksum``."""
    entries = sorted((str(d.evidence_document_id), d.content_checksum) for d in documents)
    canonical = json.dumps(entries, sort_keys=True, separators=(",", ":"))
    return _sha256_hex(canonical)


def generate_evidence_corpus(
    scenarios: list[Scenario],
    dataset_snapshot_id: UUID,
    config: EvidenceCorpusGeneratorConfig,
    seed: int,
) -> EvidenceCorpusGenerationResult:
    """Generate a deterministic, fictional evidence corpus for
    ``scenarios``.

    Identical ``(scenarios, dataset_snapshot_id, config, seed)`` always
    produces byte-identical ``model_dump_json()`` output for every
    document, chunk, manifest, and ground-truth label, in stable order.
    Chunking is invoked internally via ``app.retrieval.chunking.chunk_document``.
    """
    rng = random.Random(seed)
    manifest_id = _new_id(rng)
    evidence_corpus_id = manifest_id
    corpus_base_time = UTC_EPOCH + timedelta(days=rng.randint(0, 364))

    min_docs, max_docs = config.documents_per_scenario_range

    documents: list[EvidenceDocument] = []
    chunks: list[EvidenceChunk] = []
    ground_truth_labels: list[RetrievalGroundTruthLabel] = []

    for scenario in scenarios:
        doc_count = rng.randint(min_docs, max_docs)
        entity_name = scenario.entities[0].display_name if scenario.entities else scenario.title
        category = scenario.observed_events[0].category if scenario.observed_events else None
        category_label = (
            category.value.replace("_", " ") if category is not None else "general reporting"
        )

        for _ in range(doc_count):
            location_name = rng.choice(NAME_POOLS[EntityType.OPERATIONAL_AREA])
            doc_type = rng.choice(_DOCUMENT_TYPES)
            source_category = rng.choice(_SOURCE_CATEGORIES)
            stance = rng.choice(_STANCES)
            reliability = rng.choice(_RELIABILITIES)
            doc_time = _offset_datetime(rng, corpus_base_time, 15_552_000)

            template = rng.choice(EVIDENCE_DOCUMENT_CONTENT_TEMPLATES[doc_type])
            content = template.format(
                entity=entity_name,
                location=location_name,
                category_label=category_label,
                scenario_title=scenario.title,
            )

            document = EvidenceDocument(
                evidence_document_id=_new_id(rng),
                evidence_corpus_id=evidence_corpus_id,
                dataset_snapshot_id=dataset_snapshot_id,
                scenario_id=scenario.scenario_id,
                document_type=doc_type,
                source_category=source_category,
                document_timestamp=doc_time,
                content=content,
                evidentiary_stance=stance,
                reliability=reliability,
                content_checksum=_sha256_hex(content),
                schema_version=EVIDENCE_DOCUMENT_SCHEMA_VERSION,
                related_entity_ids=[e.entity_id for e in scenario.entities],
                related_evidence_item_ids=[],
                provenance=_make_generation_provenance(rng, seed, doc_time),
            )
            documents.append(document)

            document_chunks = chunk_document(document, config.chunking)
            chunks.extend(document_chunks)

            relevance_label = _RELEVANCE_LABEL_BY_STANCE[stance]
            for chunk in document_chunks:
                ground_truth_labels.append(
                    RetrievalGroundTruthLabel(
                        label_id=_new_id(rng),
                        scenario_id=scenario.scenario_id,
                        evidence_chunk_id=chunk.evidence_chunk_id,
                        relevance_label=relevance_label,
                        rationale=(
                            f"Derived from authored evidentiary_stance={stance.value} on the "
                            "source document at corpus generation time."
                        ),
                        provenance=_make_generation_provenance(rng, seed, doc_time),
                    )
                )

    manifest = EvidenceCorpusManifest(
        manifest_id=manifest_id,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_ids=[s.scenario_id for s in scenarios],
        generator_id=GENERATOR_NAME,
        generator_version=GENERATOR_VERSION,
        generator_config_version=config.config_version,
        seed=seed,
        document_count=len(documents),
        chunk_count=len(chunks),
        content_checksum=_compute_manifest_checksum(documents),
        provenance=_make_generation_provenance(rng, seed, corpus_base_time),
        created_at=corpus_base_time,
    )

    return EvidenceCorpusGenerationResult(
        manifest=manifest,
        documents=documents,
        chunks=chunks,
        ground_truth_labels=ground_truth_labels,
    )
