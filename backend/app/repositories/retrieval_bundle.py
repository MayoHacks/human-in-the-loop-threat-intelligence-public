"""A structural seam between concrete evidence-corpus repository bundles
(ADR-0013, Task 5A-2A).

Deliberately a **sibling** to ``app.repositories.bundle.RepositoryBundle``
and to ``app.repositories.evaluation_bundle.EvaluationRepositoryBundle``, not
merged into either. This bundle is populated by CLI/internal-service calls
(``RegisterEvidenceCorpus``), not per-HTTP-request, unlike the existing six
repositories -- extending ``RepositoryBundle`` in place would break its
existing construction call sites and add unused repository objects to every
unrelated per-request Postgres unit of work opened by the existing API. See
``app.repositories.evaluation_bundle``'s module docstring for the identical
rationale one phase earlier.

Per ADR-0013's persistence design (plan section L), this bundle is scoped in
Task 5A-2A to only the three repositories that task needs, then widened --
never replaced -- in each later Phase 5A persistence task as new repository
Protocols are added to ``app.repositories.retrieval_interfaces``. Task 5A-2B
was the first such widening: it added ``retrieval_configurations``,
``retrieval_runs``, ``retrieval_results``, and ``evidence_bundles``
alongside the three Task 5A-2A corpus properties. Task 5A-4A widens it a
second time, adding ``explanations``.
"""

from typing import Protocol

from app.repositories.retrieval_interfaces import (
    CitationRepository,
    ClaimRepository,
    EvidenceBundleRepository,
    EvidenceChunkRepository,
    EvidenceCorpusManifestRepository,
    EvidenceDocumentRepository,
    ExplanationRepository,
    HumanReviewPacketRepository,
    RetrievalConfigurationRepository,
    RetrievalEvaluationRepository,
    RetrievalGroundTruthRepository,
    RetrievalResultRepository,
    RetrievalRunRepository,
)


class RetrievalRepositoryBundle(Protocol):
    """One instance of each Task 5A-2A/5A-2B/5A-4A/5A-4B/5A-5 evidence-corpus,
    retrieval-run/evidence-bundle, explanation, claim/citation/
    human-review-packet, and retrieval-evaluation repository Protocol.

    Read-only by convention (callers read ``.evidence_corpus_manifests``,
    ``.evidence_documents``, ``.evidence_chunks``, ``.retrieval_configurations``,
    ``.retrieval_runs``, ``.retrieval_results``, ``.evidence_bundles``,
    ``.explanations``, ``.claims``, ``.citations``, ``.human_review_packets``,
    ``.retrieval_evaluation_results``, ``.retrieval_ground_truth_labels``
    and never reassign them); a frozen dataclass is the expected concrete
    shape, but this Protocol only requires attribute presence and type, not
    the enforcement mechanism a given implementation uses -- the same
    structural-typing seam ``app.repositories.bundle.RepositoryBundle``
    establishes for the existing six repositories.
    """

    @property
    def evidence_corpus_manifests(self) -> EvidenceCorpusManifestRepository: ...

    @property
    def evidence_documents(self) -> EvidenceDocumentRepository: ...

    @property
    def evidence_chunks(self) -> EvidenceChunkRepository: ...

    @property
    def retrieval_configurations(self) -> RetrievalConfigurationRepository: ...

    @property
    def retrieval_runs(self) -> RetrievalRunRepository: ...

    @property
    def retrieval_results(self) -> RetrievalResultRepository: ...

    @property
    def evidence_bundles(self) -> EvidenceBundleRepository: ...

    @property
    def explanations(self) -> ExplanationRepository: ...

    @property
    def claims(self) -> ClaimRepository: ...

    @property
    def citations(self) -> CitationRepository: ...

    @property
    def human_review_packets(self) -> HumanReviewPacketRepository: ...

    @property
    def retrieval_evaluation_results(self) -> RetrievalEvaluationRepository: ...

    @property
    def retrieval_ground_truth_labels(self) -> RetrievalGroundTruthRepository: ...
