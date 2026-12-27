"""Request-scoped-equivalent transaction boundary for the Task 5A-2A
evidence-corpus Postgres adapters, widened in Task 5A-2B to also cover the
four retrieval-run/evidence-bundle Postgres adapters (ADR-0013).

Deliberately a **sibling** to
``app.adapters.postgres.unit_of_work.PostgresUnitOfWork``/
``PostgresRepositoryBundle`` and to ``app.adapters.postgres
.evaluation_unit_of_work.EvaluationPostgresUnitOfWork``, not a merge into
either. Extending either existing bundle in place would break its one direct
construction call site and add unused repository objects to every unrelated
unit of work -- corpus registration is triggered out-of-band (CLI/internal
service), not per-HTTP-request, unlike the existing six repositories (see
``app.repositories.retrieval_bundle``'s module docstring for the same
rationale one layer up, at the Protocol level). Keeping this a separate
module means the existing repository contracts' blast radius from this
addition stays at zero: nothing in ``app.adapters.postgres.unit_of_work`` or
``app.adapters.postgres.evaluation_unit_of_work`` is imported from or
modified by this module.

Same structure as ``PostgresUnitOfWork``/``EvaluationPostgresUnitOfWork``
otherwise: one ``RetrievalPostgresUnitOfWork`` context = one ``AsyncSession``
= one caller's worth of work. ``__aenter__`` opens a session, begins a
transaction, and returns a ``RetrievalPostgresRepositoryBundle`` of
repositories sharing that session; ``__aexit__`` commits on a clean exit,
rolls back if the ``with`` block raised, and always closes the session. No
``Postgres*Repository`` method in ``app.adapters.postgres
.retrieval_repositories`` ever calls ``session.commit()``/``session
.rollback()`` itself -- only this class does.
"""

from dataclasses import dataclass
from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.postgres.retrieval_repositories import (
    PostgresCitationRepository,
    PostgresClaimRepository,
    PostgresEvidenceBundleRepository,
    PostgresEvidenceChunkRepository,
    PostgresEvidenceCorpusManifestRepository,
    PostgresEvidenceDocumentRepository,
    PostgresExplanationRepository,
    PostgresHumanReviewPacketRepository,
    PostgresRetrievalConfigurationRepository,
    PostgresRetrievalEvaluationRepository,
    PostgresRetrievalGroundTruthRepository,
    PostgresRetrievalResultRepository,
    PostgresRetrievalRunRepository,
)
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


@dataclass(frozen=True)
class RetrievalPostgresRepositoryBundle:
    """One instance of each Postgres evidence-corpus, retrieval-run/
    evidence-bundle, explanation, claim/citation/human-review-packet, and
    retrieval-evaluation repository, all sharing the same ``AsyncSession``
    for the lifetime of one ``RetrievalPostgresUnitOfWork`` context.

    Same thirteen attribute names as ``app.adapters.memory_retrieval
    .InMemoryRetrievalRepositoryBundle`` so both satisfy ``app.repositories
    .retrieval_bundle.RetrievalRepositoryBundle`` structurally.
    """

    evidence_corpus_manifests: EvidenceCorpusManifestRepository
    evidence_documents: EvidenceDocumentRepository
    evidence_chunks: EvidenceChunkRepository
    retrieval_configurations: RetrievalConfigurationRepository
    retrieval_runs: RetrievalRunRepository
    retrieval_results: RetrievalResultRepository
    evidence_bundles: EvidenceBundleRepository
    explanations: ExplanationRepository
    claims: ClaimRepository
    citations: CitationRepository
    human_review_packets: HumanReviewPacketRepository
    retrieval_evaluation_results: RetrievalEvaluationRepository
    retrieval_ground_truth_labels: RetrievalGroundTruthRepository


class RetrievalPostgresUnitOfWork:
    """Async context manager owning one ``AsyncSession``'s transaction for
    the three Task 5A-2A evidence-corpus repositories, the four Task 5A-2B
    retrieval-run/evidence-bundle repositories, the Task 5A-4A explanation
    repository, the Task 5A-4B claim/citation/human-review-packet
    repositories, and the Task 5A-5 retrieval-evaluation repositories.

    ``__aenter__`` opens a session, begins a transaction, and returns a
    ``RetrievalPostgresRepositoryBundle`` of repositories sharing that
    session. ``__aexit__`` commits on a clean exit, rolls back if the
    ``with`` block raised, and always closes the session.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> RetrievalPostgresRepositoryBundle:
        session = self._session_factory()
        try:
            await session.begin()
        except BaseException as begin_error:
            # __aexit__ is never called when __aenter__ raises, so the
            # session opened above must be closed here. The begin() failure
            # stays the primary error; a close() failure is attached to it.
            try:
                await session.close()
            except Exception as close_error:
                begin_error.add_note(f"session.close() also failed: {type(close_error).__name__}")
            raise
        self._session = session
        return RetrievalPostgresRepositoryBundle(
            evidence_corpus_manifests=PostgresEvidenceCorpusManifestRepository(session),
            evidence_documents=PostgresEvidenceDocumentRepository(session),
            evidence_chunks=PostgresEvidenceChunkRepository(session),
            retrieval_configurations=PostgresRetrievalConfigurationRepository(session),
            retrieval_runs=PostgresRetrievalRunRepository(session),
            retrieval_results=PostgresRetrievalResultRepository(session),
            evidence_bundles=PostgresEvidenceBundleRepository(session),
            explanations=PostgresExplanationRepository(session),
            claims=PostgresClaimRepository(session),
            citations=PostgresCitationRepository(session),
            human_review_packets=PostgresHumanReviewPacketRepository(session),
            retrieval_evaluation_results=PostgresRetrievalEvaluationRepository(session),
            retrieval_ground_truth_labels=PostgresRetrievalGroundTruthRepository(session),
        )

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        session = self._session
        assert session is not None, "__aexit__ called without a matching __aenter__"
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()
            self._session = None
