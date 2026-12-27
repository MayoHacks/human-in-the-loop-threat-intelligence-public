"""Deterministic, pure, no-I/O retrieval-query construction (ADR-0013,
Task 5A-3, plan section F).

**Deliberate Task 5A-3 scope boundary (documented here, not silently
assumed):** an earlier plan draft described ``build_retrieval_query`` as
taking ``explanation_packet | None`` (top-N positive/negative feature
contributions "from section H's explanation"). Section H/``ExplanationPacket``
is Task 5A-4A, not authorized in this task. ``build_retrieval_query`` below
therefore accepts **only already-existing, already-committed fields**: the
resolved ``Scenario`` (its ``observed_events`` timeline and its own
``assessment``) and a ``RetrievalConfiguration``. No ``explanation_packet``
parameter is defined anywhere in this module's signatures -- a future Task
5A-4A extension is an ADDITIVE parameter to this function, not a rewrite of
``RetrievalQuery`` or this module's shape.

``RetrievalQuery`` is this task's own contract (per Blocker 1's resolution,
plan section L/AA): it is NOT part of ``backend/app/schemas/retrieval.py``
(Task 5A-2B's file), is never an ORM model, and is never independently
persisted as a Task 5A-2B aggregate -- it is constructed fresh, in-process,
for every ``RetrieveEvidenceForScenario``/``CreateEvidenceBundleForScenario``
call, from trusted, already-registered inputs only.

**Holdout / evaluation-truth isolation (this task's scope-resolution
note):** ``build_retrieval_query`` reads only ``Scenario``/``Assessment``
fields that already exist and are unconditionally retrievable -- it never
imports, accepts, or reads ``app.schemas.retrieval_evaluation
.RetrievalGroundTruthLabel`` or any evaluation-only field, and it performs
no scenario-split-based (``TRAIN``/``VALIDATION``/``TEST``/``HOLDOUT``)
gating of any kind (BM25 retrieval over evidence text carries no
evaluation-truth leakage risk on its own -- see this task's report for the
full resolution). ``test_query_construction_isolation.py`` proves,
structurally, that neither this module's function signature nor
``RetrievalQuery`` itself can accept a ``RetrievalGroundTruthLabel``-shaped
input.

No caller-supplied, arbitrary free-text query is ever accepted here or
anywhere else in Phase 5A (plan section F/decision W.5) -- every term in
``RetrievalQuery.terms`` is deterministically derived from already-trusted,
already-registered fields, never a raw HTTP/CLI string parameter.
"""

from datetime import datetime
from typing import Self
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, model_validator

from app.schemas.assessment import Assessment
from app.schemas.records import ObservedEvent
from app.schemas.retrieval import RetrievalFilterSpecification
from app.schemas.scenario import Scenario
from app.schemas.validators import UtcDatetime

# Bump whenever the term-extraction rules below change -- mirrors
# ChunkingConfig.version/TOKENIZER_VERSION's "changing constants requires a
# version bump" convention.
QUERY_CONSTRUCTION_VERSION = "query-construction-v1"

# Fixed, arbitrary namespace UUID used only to derive a stable, deterministic
# uuid5 query id from (scenario_id, assessment_id, retrieval_configuration_id,
# query_construction_version) -- never an rng draw or wall-clock-derived
# value, mirroring app.retrieval.chunking's _CHUNK_ID_NAMESPACE convention.
_QUERY_ID_NAMESPACE = UUID("2c1a9d6e-4f7b-4a3e-9c8d-6b1e4f2a7d9c")


class RetrievalQuery(BaseModel):
    """A deterministic, versioned, trusted-inputs-only retrieval query.

    Frozen, ``extra="forbid"``. Never accepts (by construction -- no such
    field exists on this model): arbitrary caller-supplied free-text query,
    evaluation truth, expected citations, relevance labels, ideal rankings,
    hidden holdout truth, SQL, URLs, filesystem paths, callables, import
    paths, or an unrestricted dictionary. ``terms`` is a plain
    ``list[str]`` of deterministically extracted words/phrases -- pre-
    tokenization (see ``app.retrieval.normalization``, applied uniformly to
    both ``terms`` and evidence-chunk content at scoring time, never here).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    query_id: UUID
    scenario_id: UUID
    dataset_snapshot_id: UUID
    assessment_id: UUID
    terms: list[str]
    filter_specification: RetrievalFilterSpecification
    top_k: int
    query_construction_version: str
    generated_at: UtcDatetime

    @model_validator(mode="after")
    def _check_top_k(self) -> Self:
        if self.top_k <= 0:
            raise ValueError("top_k must be a positive integer")
        return self


def _words(text: str) -> list[str]:
    """Plain whitespace split, preserving order -- NOT the final tokenizer
    (see ``app.retrieval.normalization.normalize_and_tokenize``, applied
    uniformly to both query terms and document content at scoring time).
    This function only breaks already-trusted sentence/phrase text into
    raw, pre-normalization word-ish fragments for ``RetrievalQuery.terms``."""
    return [word for word in text.split() if word]


def _timeline_terms(timeline_events: list[ObservedEvent]) -> list[str]:
    """Deterministically ordered terms drawn from a scenario's observed-
    event timeline: ``(occurred_at, event_id)`` ascending -- an explicit
    total order, never insertion or generator-native order -- each
    contributing its category label and summary words."""
    ordered = sorted(timeline_events, key=lambda event: (event.occurred_at, event.event_id))
    terms: list[str] = []
    for event in ordered:
        terms.append(event.category.value)
        terms.extend(_words(event.summary))
    return terms


def _assessment_terms(assessment: Assessment) -> list[str]:
    """Deterministically ordered terms drawn from already-computed,
    already-persisted ``Assessment`` fields only -- risk_tier, narrative,
    each risk factor's description (in list order), confidence basis,
    uncertainty rationale, and information gaps (in list order). Never
    reads ``evidence_ids`` content itself (those are opaque ids, not text)
    nor any evaluation-only field (no such field exists on ``Assessment``)."""
    terms: list[str] = [assessment.risk_tier.value]
    terms.extend(_words(assessment.narrative))
    for factor in assessment.risk_factors:
        terms.extend(_words(factor.description))
    terms.extend(_words(assessment.confidence.basis))
    terms.extend(_words(assessment.uncertainty.rationale))
    for gap in assessment.information_gaps:
        terms.extend(_words(gap))
    return terms


def build_retrieval_query(
    *,
    scenario: Scenario,
    dataset_snapshot_id: UUID,
    filter_specification: RetrievalFilterSpecification,
    top_k: int,
    generated_at: datetime,
    query_construction_version: str = QUERY_CONSTRUCTION_VERSION,
) -> RetrievalQuery:
    """Deterministically construct a ``RetrievalQuery`` from an
    already-resolved, trusted ``Scenario`` (and, by extension, its own
    ``assessment``) -- see this module's docstring for the exact,
    deliberately bounded set of fields read.

    Pure and deterministic: identical inputs always produce a
    byte-identical ``RetrievalQuery`` except for ``generated_at`` (a plain,
    caller-supplied timestamp, mirroring ``build_dataset_snapshot``'s
    ``created_at`` parameter convention -- this module never reads the wall
    clock itself). ``query_id`` is derived via ``uuid5`` over
    ``(scenario_id, assessment_id, retrieval_configuration_id-independent
    fields, query_construction_version)`` -- a content/config hash, not an
    rng draw, so identical inputs always produce an identical id.
    """
    assessment = scenario.assessment
    terms = [
        *_assessment_terms(assessment),
        *_timeline_terms(scenario.observed_events),
    ]
    query_id = uuid5(
        _QUERY_ID_NAMESPACE,
        f"{scenario.scenario_id}|{assessment.assessment_id}|{query_construction_version}",
    )
    return RetrievalQuery(
        query_id=query_id,
        scenario_id=scenario.scenario_id,
        dataset_snapshot_id=dataset_snapshot_id,
        assessment_id=assessment.assessment_id,
        terms=terms,
        filter_specification=filter_specification,
        top_k=top_k,
        query_construction_version=query_construction_version,
        generated_at=generated_at,
    )
