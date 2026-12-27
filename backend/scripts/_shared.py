"""Shared CLI plumbing for the Phase 4B training/model-governance scripts
(ADR-0012 Section T; Task #6).

Every script built on this module accepts only UUIDs, the fixed
``--backend {memory,postgres}`` choice, and short human-authored
``--actor``/``--rationale`` strings -- there is no ``--module``, ``--command``,
or free-form config flag anywhere in this package. The one narrow exception
(Task 8D, ADR-0016) is ``complete_review.py``'s ``--revised-assessment-file``:
an explicit ``pathlib.Path`` to a local JSON file, never a free-form config
path, that is loaded via ``json.loads`` (never YAML/pickle/eval) and then
fully Pydantic-validated against the domain ``Assessment`` type before it is
trusted for anything. Output is one deterministic JSON object/array on
stdout (``sort_keys=True``); on any raised error, a single-line, non-leaking
JSON error object goes to stderr and the process exits with status ``1``
(argparse itself exits ``2`` for a malformed invocation, before any of this
module runs).

Only exception types listed in ``_KNOWN_ERROR_CODES`` ever have their own
message (``str(exc)``) printed -- every one of those types is this
codebase's own typed error, whose message conventions are already reviewed
to contain no SQL, filesystem path, or credential. Anything else prints only
a fixed generic message, never ``str(exc)`` or the exception's class name --
the same "never derive anything from an unrecognized exception" rule
``app.api.v1.errors``'s unhandled-exception handler applies at the HTTP
boundary, applied here at the CLI boundary instead.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any, NoReturn

from pydantic import BaseModel, ValidationError

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.adapters.postgres.analyst_unit_of_work import (
    AnalystPostgresRepositoryBundle,
    AnalystPostgresUnitOfWork,
)
from app.adapters.postgres.evaluation_repositories import (
    PostgresBenchmarkRunRepository,
    PostgresDatasetManifestRepository,
    PostgresMetricResultRepository,
    PostgresPredictionRepository,
)
from app.adapters.postgres.evaluation_unit_of_work import (
    EvaluationPostgresRepositoryBundle,
    EvaluationPostgresUnitOfWork,
)
from app.adapters.postgres.repositories import (
    PostgresAssessmentRepository,
    PostgresAuditRepository,
    PostgresEntityRepository,
    PostgresEvidenceRepository,
    PostgresObservedEventRepository,
    PostgresReviewRepository,
)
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
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresRepositoryBundle
from app.adapters.postgres.training_repositories import (
    PostgresCalibrationResultRepository,
    PostgresHyperparameterTrialRepository,
    PostgresModelArtifactRepository,
    PostgresModelLifecycleEventRepository,
    PostgresModelManifestRepository,
    PostgresTrainingRunRepository,
)
from app.adapters.postgres.training_unit_of_work import (
    TrainingPostgresRepositoryBundle,
    TrainingPostgresUnitOfWork,
)
from app.adapters.postgres.unit_of_work import PostgresRepositoryBundle
from app.clock import Clock, SystemClock
from app.config import get_database_url
from app.db.engine import build_async_engine, build_session_factory
from app.observability import configure_logging, get_logger, log_event
from app.repositories.analyst_bundle import AnalystRepositoryBundle
from app.repositories.bundle import RepositoryBundle
from app.repositories.errors import (
    ApprovedModelConflictError,
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ArtifactPathConfinementError,
    ArtifactTooLargeError,
    ChecksumIntegrityError,
    ConcurrentLifecycleModificationError,
    DuplicateIdentifierError,
    EvaluationLinkageConflictError,
    ExplanationAggregateError,
    InvalidLifecycleEventError,
    OwnershipIntegrityError,
    RecordNotFoundError,
    ReviewedPacketOwnershipError,
    ReviewedPacketRepositoryUnavailableError,
    TerminalReviewConflictError,
)
from app.repositories.evaluation_bundle import EvaluationRepositoryBundle
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.repositories.training_bundle import TrainingRepositoryBundle
from app.review.errors import (
    AssessmentAlreadyFinalizedError,
    InvalidAssessmentRevisionError,
    NonMonotonicReviewTimestampError,
)
from app.services.analyst import in_memory_analyst_repository_session_factory
from app.services.retrieval_errors import (
    NoGroundTruthLabelsForScenarioError,
    ScenarioNotInDatasetSnapshotError,
)
from app.services.training_errors import (
    ArtifactChecksumMismatchError,
    ArtifactManifestMismatchError,
    IllegalLifecycleTransitionError,
    MissingActorOrRationaleError,
)
from app.training.artifact import ArtifactDecodeError, ArtifactSchemaValidationError
from app.training.hyperparameters import UnsupportedAlgorithmError

_KNOWN_ERROR_CODES: dict[type[Exception], str] = {
    RecordNotFoundError: "record_not_found",
    DuplicateIdentifierError: "duplicate_identifier",
    ConcurrentLifecycleModificationError: "concurrent_lifecycle_modification",
    InvalidLifecycleEventError: "invalid_lifecycle_event",
    ApprovedModelConflictError: "approved_model_conflict",
    EvaluationLinkageConflictError: "evaluation_linkage_conflict",
    IllegalLifecycleTransitionError: "illegal_lifecycle_transition",
    MissingActorOrRationaleError: "missing_actor_or_rationale",
    UnsupportedAlgorithmError: "unsupported_algorithm",
    ArtifactNotFoundError: "artifact_not_found",
    ArtifactPathConfinementError: "artifact_path_confinement",
    ArtifactTooLargeError: "artifact_too_large",
    ArtifactIntegrityError: "artifact_integrity_error",
    ArtifactDecodeError: "artifact_decode_error",
    ArtifactSchemaValidationError: "artifact_schema_validation_error",
    ArtifactChecksumMismatchError: "artifact_checksum_mismatch",
    ArtifactManifestMismatchError: "artifact_manifest_mismatch",
    # Phase 5A (ADR-0013, Task 5A-5): the CLI scripts wired in this task are
    # the first CLI entry points for these already-committed error types.
    ChecksumIntegrityError: "checksum_integrity_error",
    OwnershipIntegrityError: "ownership_integrity_error",
    ExplanationAggregateError: "explanation_aggregate_error",
    ScenarioNotInDatasetSnapshotError: "scenario_not_in_dataset_snapshot",
    NoGroundTruthLabelsForScenarioError: "no_ground_truth_labels_for_scenario",
    # Phase 8 (ADR-0016, Task 8D): complete_review.py is the first CLI entry
    # point for these already-committed (Task 8B) review-provenance error
    # types.
    ReviewedPacketOwnershipError: "reviewed_packet_ownership_error",
    ReviewedPacketRepositoryUnavailableError: "reviewed_packet_repository_unavailable",
    AssessmentAlreadyFinalizedError: "assessment_already_finalized",
    NonMonotonicReviewTimestampError: "non_monotonic_review_timestamp",
    InvalidAssessmentRevisionError: "invalid_assessment_revision",
    # Phase 9 (ADR-0017, Task 9C): the database-layer race-loser conflict on
    # a concurrent CompleteAssessmentReview completion.
    TerminalReviewConflictError: "terminal_review_conflict",
}

_GENERIC_ERROR_MESSAGE = "An internal error occurred while running this command."
_INVALID_LOG_LEVEL_MESSAGE = (
    "Invalid LOG_LEVEL; must be one of CRITICAL, DEBUG, ERROR, INFO, WARNING."
)


def add_backend_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--backend",
        choices=("memory", "postgres"),
        default="memory",
        help=(
            "Repository backend. 'memory' is isolated to this one process "
            "invocation (it cannot see data written by any other invocation, "
            "including an earlier 'memory' run of this same script) and is "
            "for local smoke-testing only. 'postgres' reads DATABASE_URL."
        ),
    )


_MAX_TOP_K = 50


def bounded_top_k(raw: str) -> int:
    """``argparse`` ``type=`` callable for a bounded ``--top-k``-style
    integer (Phase 5A CLI scripts, ADR-0013, Task 5A-5): must parse as an
    integer between ``1`` and ``_MAX_TOP_K`` inclusive. Raising
    ``argparse.ArgumentTypeError`` here makes argparse itself reject a
    malformed/out-of-range value with exit code ``2``, before any of this
    module's own error-translation machinery runs -- no unbounded/free-form
    integer is ever accepted."""
    try:
        value = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer value: {raw!r}") from None
    if value <= 0 or value > _MAX_TOP_K:
        raise argparse.ArgumentTypeError(f"--top-k must be between 1 and {_MAX_TOP_K}, got {value}")
    return value


def add_actor_and_rationale_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--actor", required=True, help="Human identifier performing this action."
    )
    parser.add_argument("--rationale", required=True, help="Rationale for this action.")


@asynccontextmanager
async def open_training_bundle(backend: str) -> AsyncIterator[TrainingRepositoryBundle]:
    """Opens the requested backend's training repository bundle for the
    lifetime of one CLI command.

    ``backend == "postgres"`` builds its own engine from ``DATABASE_URL``
    and disposes it on exit, committing on a clean exit and rolling back if
    the command's body raised (``TrainingPostgresUnitOfWork``'s own
    contract). ``backend == "memory"`` yields a freshly built, empty
    ``InMemoryTrainingRepositoryBundle`` -- never a durable store, and never
    shared with any other invocation of this or any other script.
    """
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            async with TrainingPostgresUnitOfWork(session_factory) as bundle:
                yield bundle
        finally:
            await engine.dispose()
    else:
        yield build_in_memory_training_repository_bundle()


@asynccontextmanager
async def open_evaluation_bundle(backend: str) -> AsyncIterator[EvaluationRepositoryBundle]:
    """Opens the requested backend's Phase 4A evaluation repository bundle
    (``dataset_manifests``/``benchmark_runs``/``metric_results``/
    ``predictions``) for the lifetime of one CLI command -- ``train_model.py``
    needs only ``dataset_manifests`` (a read), mirroring
    ``open_training_bundle``'s own contract otherwise."""
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            async with EvaluationPostgresUnitOfWork(session_factory) as bundle:
                yield bundle
        finally:
            await engine.dispose()
    else:
        yield build_in_memory_evaluation_repository_bundle()


@asynccontextmanager
async def open_analyst_bundle(
    backend: str,
) -> AsyncIterator[InMemoryAnalystRepositoryBundle | AnalystPostgresRepositoryBundle]:
    """Opens the requested backend's Task 6D analyst repository bundle
    (``generation_attempts``/``analyst_outputs``/``verification_results``)
    for the lifetime of one CLI command -- the read-only scripts
    (``get_analyst_output.py``/``get_verification_result.py``/
    ``list_generation_attempts.py``) use this directly, mirroring
    ``open_evaluation_bundle``/``open_training_bundle``'s own contract."""
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            async with AnalystPostgresUnitOfWork(session_factory) as bundle:
                yield bundle
        finally:
            await engine.dispose()
    else:
        yield build_in_memory_analyst_repository_bundle()


@asynccontextmanager
async def open_analyst_repository_session_factory(
    backend: str,
) -> AsyncIterator[Callable[[], AbstractAsyncContextManager[AnalystRepositoryBundle]]]:
    """Yields a ``repository_session_factory`` suitable for
    ``app.services.analyst.GenerateAnalystNarrative``'s own parameter of the
    same name -- the one CLI script that writes analyst records
    (``generate_analyst_narrative.py``) uses this.

    For ``'postgres'``: builds its own isolated engine (disposed on exit --
    never shared with ``open_phase5a_bundles``'s own session, since
    ``AnalystPostgresUnitOfWork`` always opens a fresh session/transaction
    per call, matching ``AnalystAgent``'s "one transaction per generation"
    contract) and yields ``lambda: AnalystPostgresUnitOfWork(session_factory)``.

    For ``'memory'``: builds one fresh ``InMemoryAnalystRepositoryBundle``
    and yields ``app.services.analyst
    .in_memory_analyst_repository_session_factory`` wrapping it, so every
    write within this one CLI command accumulates in the same in-memory
    bundle.
    """
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            yield lambda: AnalystPostgresUnitOfWork(session_factory)
        finally:
            await engine.dispose()
    else:
        bundle = build_in_memory_analyst_repository_bundle()
        yield in_memory_analyst_repository_session_factory(bundle)


@dataclass(frozen=True)
class Phase5ABundles:
    """One instance of each repository bundle a Phase 5A CLI script may
    need (ADR-0013, Task 5A-5) -- the main bundle (``audit``/``assessments``/
    ``reviews``), the Phase 4A evaluation bundle (``dataset_manifests``), the
    Phase 4B training bundle (``model_manifests``/``model_artifacts``/
    ``training_runs``), and the Phase 5A retrieval bundle (evidence corpus/
    retrieval-run/explanation/claims/retrieval-evaluation repositories).

    For ``backend == "postgres"``, every repository in every bundle shares
    ONE session/transaction, mirroring ``evaluate_model.py``'s own
    ``_open_shared_bundles`` precedent -- necessary because several Task
    5A-2A-5A-4B services accept a real, enforced foreign key against a row
    written earlier in the same call (e.g. ``human_review_packets
    .explanation_id`` -> ``explanation_runs.explanation_id``), which two
    independent sessions cannot satisfy until one commits.
    """

    main: RepositoryBundle
    evaluation: EvaluationRepositoryBundle
    training: TrainingRepositoryBundle
    retrieval: RetrievalRepositoryBundle


@asynccontextmanager
async def open_phase5a_bundles(backend: str) -> AsyncIterator[Phase5ABundles]:
    """Opens every Phase 5A CLI script's repository bundle for the lifetime
    of one command -- see ``Phase5ABundles`` for the sharing rationale."""
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            session = session_factory()
            try:
                await session.begin()
            except BaseException as begin_error:
                # The failure stays primary; a close() failure is attached.
                try:
                    await session.close()
                except Exception as close_error:
                    begin_error.add_note(
                        f"session.close() also failed: {type(close_error).__name__}"
                    )
                raise
            try:
                main_bundle = PostgresRepositoryBundle(
                    observed_events=PostgresObservedEventRepository(session),
                    evidence=PostgresEvidenceRepository(session),
                    entities=PostgresEntityRepository(session),
                    assessments=PostgresAssessmentRepository(session),
                    reviews=PostgresReviewRepository(session),
                    audit=PostgresAuditRepository(session),
                )
                evaluation_bundle = EvaluationPostgresRepositoryBundle(
                    dataset_manifests=PostgresDatasetManifestRepository(session),
                    benchmark_runs=PostgresBenchmarkRunRepository(session),
                    metric_results=PostgresMetricResultRepository(session),
                    predictions=PostgresPredictionRepository(session),
                )
                training_bundle = TrainingPostgresRepositoryBundle(
                    training_runs=PostgresTrainingRunRepository(session),
                    hyperparameter_trials=PostgresHyperparameterTrialRepository(session),
                    calibration_results=PostgresCalibrationResultRepository(session),
                    model_manifests=PostgresModelManifestRepository(session),
                    model_lifecycle_events=PostgresModelLifecycleEventRepository(session),
                    model_artifacts=PostgresModelArtifactRepository(session),
                )
                retrieval_bundle = RetrievalPostgresRepositoryBundle(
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
                yield Phase5ABundles(
                    main=main_bundle,
                    evaluation=evaluation_bundle,
                    training=training_bundle,
                    retrieval=retrieval_bundle,
                )
            except BaseException:
                await session.rollback()
                raise
            else:
                await session.commit()
            finally:
                await session.close()
        finally:
            await engine.dispose()
    else:
        memory_main = build_in_memory_repository_bundle()
        yield Phase5ABundles(
            main=memory_main,
            evaluation=build_in_memory_evaluation_repository_bundle(),
            training=build_in_memory_training_repository_bundle(),
            retrieval=build_in_memory_retrieval_repository_bundle(reviews=memory_main.reviews),
        )


def build_clock() -> Clock:
    return SystemClock()


def _to_json_safe(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_to_json_safe(item) for item in value]
    return value


def print_json(value: BaseModel | Sequence[BaseModel]) -> None:
    """Prints one deterministic, script-friendly JSON value to stdout --
    sorted keys, plain UUID/datetime-safe serialization via
    ``model_dump(mode="json")``. Never used to print an error; see
    ``fail`` for that path."""
    print(json.dumps(_to_json_safe(value), sort_keys=True, indent=2))


def print_json_object(**fields: object) -> None:
    """Prints one deterministic JSON object built from named fields, each
    of which may be a ``BaseModel``, a list of ``BaseModel``s, or a plain
    JSON-safe value -- for commands whose output combines more than one
    service-returned value (e.g. a manifest plus its lifecycle
    projection)."""
    payload = {name: _to_json_safe(value) for name, value in fields.items()}
    print(json.dumps(payload, sort_keys=True, indent=2))


def fail(code: str, message: str) -> NoReturn:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)
    sys.exit(1)


def sanitize_validation_error(exc: ValidationError) -> str:
    """Reduces a pydantic ``ValidationError`` to ``loc``/``msg``/``type``
    only, dropping ``input``/``ctx``/``url`` -- mirrors the masking outcome
    of ``app.api.v1.errors._sanitize_pydantic_errors`` without importing it
    (that module is API-layer; this is the CLI-layer sibling, never sharing
    an import to preserve the CLI/API dependency-direction boundary).
    Pydantic's default ``ValidationError.__str__()`` includes an
    ``input_value=`` fragment per failing field, verbatim -- for a
    pervasively ``SafeText``-validated model that can reproduce a
    credential/PII-shaped string a caller typed, defeating
    ``SafeText.reject_real_data_indicators``'s own deliberate choice not to
    echo the matched substring. This helper must be used everywhere a
    ``ValidationError`` raised from caller-supplied content is reported."""
    return json.dumps(
        [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()],
        sort_keys=True,
    )


def run(coro_factory: Callable[[], Coroutine[Any, Any, None]]) -> None:
    """Runs one CLI command's async body under a single, bounded
    error-translation boundary: exit ``0`` on success, exit ``1`` with a
    non-leaking stderr message on any typed application/repository error or
    a ``app.config`` configuration error (e.g. missing ``DATABASE_URL``),
    exit ``1`` with a fixed generic message on anything else -- never a
    stack trace, SQL text, or filesystem path.

    ``pydantic.ValidationError`` (e.g. from ``HumanReview``'s own
    construction deep inside ``submit_review()`` when a caller-supplied
    ``--rationale``/``--escalation-reason`` fails ``SafeText`` validation)
    is deliberately handled in its own arm, ahead of the generic
    ``_KNOWN_ERROR_CODES`` dispatch, and reported via
    ``sanitize_validation_error`` rather than raw ``str(exc)`` -- see that
    function's docstring for why.

    Phase 12 Task 12B (ADR-0019): calls ``configure_logging()`` once at the
    top (idempotent, so calling it on every invocation is fine). Startup
    validation reports invalid ``LOG_LEVEL`` with a fixed message before
    constructing the command coroutine. The ``try``/``except``/``else``
    construct below logs exactly one
    ``cli.completed`` event -- and only that event -- when ``coro_factory()``
    raises nothing. Python's own ``else`` semantics (it only runs when the
    ``try`` block raised no exception) make it impossible for
    ``cli.completed`` to be emitted on any failure path; no ``cli.started``/
    ``cli.failed`` event exists anywhere in this module."""
    try:
        configure_logging()
    except RuntimeError:
        fail("configuration_error", _INVALID_LOG_LEVEL_MESSAGE)
    except Exception:
        fail("internal_error", _GENERIC_ERROR_MESSAGE)
    try:
        asyncio.run(coro_factory())
    except ValidationError as exc:
        fail("validation_error", sanitize_validation_error(exc))
    except tuple(_KNOWN_ERROR_CODES) as exc:
        code = next(
            value for klass, value in _KNOWN_ERROR_CODES.items() if isinstance(exc, klass)
        )
        fail(code, str(exc))
    except RuntimeError as exc:
        fail("configuration_error", str(exc))
    except Exception:
        fail("internal_error", _GENERIC_ERROR_MESSAGE)
    else:
        log_event(get_logger("cli"), "cli.completed", component="cli")
