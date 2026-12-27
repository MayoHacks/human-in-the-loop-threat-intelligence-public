"""Shared fixtures for the repository-contract suite (ADR-0009).

Every test in this package is written against the ``bundle`` fixture
below, never against a concrete adapter class directly. ``bundle`` is
parametrized over ``_ADAPTER_FACTORIES`` -- a bundle-factory per adapter
under test -- so Phase 3B adds exactly one new entry (a PostgreSQL bundle
factory) to that list and every test in this file runs against both
adapters without being rewritten.

Pool-based isolation design (the ``postgres`` parametrization only):
``test_bundle_isolation.py`` calls ``bundle_factory()`` twice, synchronously
and un-awaited, within one test, and requires each call to return a bundle
backed by fully independent storage -- but ``bundle_factory``'s external
type must stay a plain synchronous zero-argument callable (that file is not
allowed to change). Real PostgreSQL isolation, however, needs a real
database to exist and be migrated first, which is inherently async work.
The ``bundle_factory`` *fixture* itself is ``async def`` for the
``postgres`` parametrization, so it can ``await`` freely before it ever
yields anything: it pre-provisions a small pool (four -- generous headroom
over the two calls any one test in this suite actually makes) of already
created, already migrated, empty per-test databases, each wired to its own
dedicated engine/session/``PostgresRepositoryBundle``. It then yields a
plain synchronous closure that pops one pre-built bundle off that pool per
call. A pool member is deliberately *not* routed through
``PostgresUnitOfWork``'s commit-once/rollback-once semantics: contract
tests read their own writes back within the same test via the same open
session, and must never explicitly commit or roll back mid-test -- exactly
mirroring how the in-memory adapter has no transaction concept at all.
Every pooled session/engine is closed and every provisioned database is
dropped in teardown, regardless of test outcome.
"""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.adapters.postgres.analyst_repositories import (
    PostgresAnalystOutputRepository,
    PostgresGenerationAttemptRepository,
    PostgresVerificationResultRepository,
)
from app.adapters.postgres.analyst_unit_of_work import AnalystPostgresRepositoryBundle
from app.adapters.postgres.evaluation_mappers import (
    benchmark_run_record_to_row,
    dataset_manifest_to_row,
)
from app.adapters.postgres.evaluation_repositories import (
    PostgresBenchmarkRunRepository,
    PostgresDatasetManifestRepository,
    PostgresMetricResultRepository,
    PostgresPredictionRepository,
)
from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresRepositoryBundle
from app.adapters.postgres.mappers import assessment_to_row, human_review_to_row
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
from app.adapters.postgres.training_unit_of_work import TrainingPostgresRepositoryBundle
from app.adapters.postgres.unit_of_work import PostgresRepositoryBundle
from app.db.engine import build_async_engine, build_session_factory
from app.db.evaluation_models import benchmark_runs, dataset_manifests
from app.db.models import assessments, human_reviews
from app.repositories.analyst_bundle import AnalystRepositoryBundle
from app.repositories.bundle import RepositoryBundle
from app.repositories.evaluation_bundle import EvaluationRepositoryBundle
from app.repositories.evaluation_records import BenchmarkRunRecord
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.repositories.training_bundle import TrainingRepositoryBundle
from app.repositories.training_records import (
    ModelCard,
    ModelLifecycleEventRecord,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)
from app.schemas.enums import ReviewStatus
from app.schemas.review import HumanReview
from tests.conftest import ProvisionedDatabase, drop_test_database, provision_test_database
from tests.fixtures.analyst.db_seed import seed_human_review_packet
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import make_assessment

# Fixed dataset_manifest_id every pooled `training_bundle` postgres database
# is pre-seeded with a real `dataset_manifests` row for (see
# `_seed_dataset_manifest_for_training_tests` below) -- `training_runs
# .dataset_manifest_id` and `model_manifests.dataset_manifest_id` are real,
# NOT NULL foreign keys (app.db.training_models), so a Postgres contract
# test cannot insert either table's row without a real parent exactly like
# `test_evaluation_repositories.py`'s `_seed_manifest` helper. Using the
# same fixed id for both parametrizations (in_memory does not enforce this
# FK at all) keeps test code identical across backends.
TRAINING_TEST_DATASET_MANIFEST_ID = UUID("11111111-1111-1111-1111-111111111111")

# Fixed benchmark_run_id every pooled `training_bundle` postgres database is
# pre-seeded with a real `benchmark_runs` row for (see
# `_seed_benchmark_run_for_training_tests` below) --
# `model_manifests.evaluation_linkage` is a real, nullable foreign key to
# `benchmark_runs.benchmark_run_id`; tests exercising
# `ModelManifestRepository.record_evaluation` need a real parent row to
# link against. Same rationale as `TRAINING_TEST_DATASET_MANIFEST_ID` above.
TRAINING_TEST_BENCHMARK_RUN_ID = UUID("22222222-2222-2222-2222-222222222222")

_POOL_SIZE = 4


def build_postgres_repository_bundle() -> PostgresRepositoryBundle:
    """Parametrization marker for the ``postgres`` entry in
    ``_ADAPTER_FACTORIES`` -- never called directly.

    ``bundle_factory`` below dispatches on ``request.param``'s identity: the
    ``in_memory`` entry's value *is* the real, directly-callable bundle
    factory, but the ``postgres`` entry's real factory can only be built
    after async pool-provisioning work the fixture itself performs, so this
    function exists purely so ``_ADAPTER_FACTORIES`` keeps a uniform shape
    (one bundle-factory reference per adapter) -- see the module docstring
    for the full pool design.
    """
    raise NotImplementedError(
        "build_postgres_repository_bundle is a parametrization marker, not a "
        "real bundle factory -- see bundle_factory's postgres branch."
    )


_ADAPTER_FACTORIES = [
    pytest.param(build_in_memory_repository_bundle, id="in_memory"),
    pytest.param(build_postgres_repository_bundle, id="postgres"),
]


def _build_pooled_postgres_bundle(session: AsyncSession) -> PostgresRepositoryBundle:
    """One ``PostgresRepositoryBundle`` wired directly to ``session`` --
    deliberately not routed through ``PostgresUnitOfWork``'s
    commit-once/rollback-once semantics (see module docstring)."""
    return PostgresRepositoryBundle(
        observed_events=PostgresObservedEventRepository(session),
        evidence=PostgresEvidenceRepository(session),
        entities=PostgresEntityRepository(session),
        assessments=PostgresAssessmentRepository(session),
        reviews=PostgresReviewRepository(session),
        audit=PostgresAuditRepository(session),
    )


@pytest.fixture(params=_ADAPTER_FACTORIES)
async def bundle_factory(
    request: pytest.FixtureRequest,
) -> AsyncIterator[Callable[[], RepositoryBundle]]:
    """One adapter's bundle-construction callable, per parametrization.

    For ``in_memory`` this is exactly the Phase 3A callable, unchanged. For
    ``postgres`` this pre-provisions a small pool of independent, migrated
    databases (see the module docstring) *before* yielding a synchronous
    closure, so the external, synchronous, zero-argument contract
    ``test_bundle_isolation.py`` depends on never changes.
    """
    if request.param is build_in_memory_repository_bundle:
        yield request.param
        return

    # postgres branch -- request the shared Testcontainers admin URL lazily
    # so in-memory-only test runs never touch Docker at all.
    admin_url: str = request.getfixturevalue("postgres_admin_url")

    resources: list[tuple[AsyncEngine, AsyncSession, ProvisionedDatabase]] = []
    try:
        for _ in range(_POOL_SIZE):
            database = await provision_test_database(admin_url)
            engine = build_async_engine(database.url)
            session = build_session_factory(engine)()
            resources.append((engine, session, database))

        pool: list[PostgresRepositoryBundle] = [
            _build_pooled_postgres_bundle(session) for _, session, _ in resources
        ]

        def factory() -> PostgresRepositoryBundle:
            if not pool:
                raise RuntimeError(
                    f"postgres bundle_factory pool exhausted (max {_POOL_SIZE} calls per "
                    "test); bump _POOL_SIZE in backend/tests/contract/conftest.py if a "
                    "test needs more independently-isolated bundles."
                )
            return pool.pop(0)

        yield factory
    finally:
        for engine, session, database in resources:
            await session.close()
            await engine.dispose()
            await drop_test_database(admin_url, database.name)


@pytest.fixture
def bundle(
    bundle_factory: Callable[[], RepositoryBundle],
) -> RepositoryBundle:
    """A freshly constructed, isolated repository bundle for one test."""
    return bundle_factory()


# --- Phase 4A evaluation-record bundle (ADR-0011) -------------------------
#
# Additive, parallel fixture pair for the four evaluation repositories
# (``app.repositories.evaluation_bundle.EvaluationRepositoryBundle``),
# mirroring ``bundle``/``bundle_factory`` above exactly (same pooled
# Postgres-provisioning design, same parametrization-marker pattern) --
# nothing above this point is touched by this addition.

_EVALUATION_POOL_SIZE = 4


def build_postgres_evaluation_repository_bundle() -> EvaluationPostgresRepositoryBundle:
    """Parametrization marker for the ``postgres`` entry in
    ``_EVALUATION_ADAPTER_FACTORIES`` -- never called directly.

    See ``build_postgres_repository_bundle``'s docstring above for why this
    marker-function pattern exists; ``evaluation_bundle_factory``'s
    ``postgres`` branch is the real factory.
    """
    raise NotImplementedError(
        "build_postgres_evaluation_repository_bundle is a parametrization marker, not a "
        "real bundle factory -- see evaluation_bundle_factory's postgres branch."
    )


_EVALUATION_ADAPTER_FACTORIES = [
    pytest.param(build_in_memory_evaluation_repository_bundle, id="in_memory"),
    pytest.param(build_postgres_evaluation_repository_bundle, id="postgres"),
]


def _build_pooled_postgres_evaluation_bundle(
    session: AsyncSession,
) -> EvaluationPostgresRepositoryBundle:
    """One ``EvaluationPostgresRepositoryBundle`` wired directly to
    ``session`` -- deliberately not routed through
    ``EvaluationPostgresUnitOfWork``'s commit-once/rollback-once semantics
    (see module docstring)."""
    return EvaluationPostgresRepositoryBundle(
        dataset_manifests=PostgresDatasetManifestRepository(session),
        benchmark_runs=PostgresBenchmarkRunRepository(session),
        metric_results=PostgresMetricResultRepository(session),
        predictions=PostgresPredictionRepository(session),
    )


@pytest.fixture(params=_EVALUATION_ADAPTER_FACTORIES)
async def evaluation_bundle_factory(
    request: pytest.FixtureRequest,
) -> AsyncIterator[Callable[[], EvaluationRepositoryBundle]]:
    """One adapter's evaluation-bundle-construction callable, per
    parametrization -- same structure/pool logic as ``bundle_factory``
    above, applied to the four Phase 4A evaluation repositories instead of
    the six existing ones."""
    if request.param is build_in_memory_evaluation_repository_bundle:
        yield request.param
        return

    # postgres branch -- request the shared Testcontainers admin URL lazily
    # so in-memory-only test runs never touch Docker at all.
    admin_url: str = request.getfixturevalue("postgres_admin_url")

    resources: list[tuple[AsyncEngine, AsyncSession, ProvisionedDatabase]] = []
    try:
        for _ in range(_EVALUATION_POOL_SIZE):
            database = await provision_test_database(admin_url)
            engine = build_async_engine(database.url)
            session = build_session_factory(engine)()
            resources.append((engine, session, database))

        pool: list[EvaluationPostgresRepositoryBundle] = [
            _build_pooled_postgres_evaluation_bundle(session) for _, session, _ in resources
        ]

        def factory() -> EvaluationPostgresRepositoryBundle:
            if not pool:
                raise RuntimeError(
                    "postgres evaluation_bundle_factory pool exhausted (max "
                    f"{_EVALUATION_POOL_SIZE} calls per test); bump _EVALUATION_POOL_SIZE in "
                    "backend/tests/contract/conftest.py if a test needs more "
                    "independently-isolated bundles."
                )
            return pool.pop(0)

        yield factory
    finally:
        for engine, session, database in resources:
            await session.close()
            await engine.dispose()
            await drop_test_database(admin_url, database.name)


@pytest.fixture
def evaluation_bundle(
    evaluation_bundle_factory: Callable[[], EvaluationRepositoryBundle],
) -> EvaluationRepositoryBundle:
    """A freshly constructed, isolated evaluation repository bundle for one
    test."""
    return evaluation_bundle_factory()


# --- Phase 4B training/model-governance bundle (ADR-0012) -----------------
#
# Additive, parallel fixture pair for the six training repositories
# (``app.repositories.training_bundle.TrainingRepositoryBundle``), mirroring
# ``evaluation_bundle``/``evaluation_bundle_factory`` above exactly (same
# pooled Postgres-provisioning design, same parametrization-marker pattern)
# -- nothing above this point is touched by this addition.

_TRAINING_POOL_SIZE = 4


def build_postgres_training_repository_bundle() -> TrainingPostgresRepositoryBundle:
    """Parametrization marker for the ``postgres`` entry in
    ``_TRAINING_ADAPTER_FACTORIES`` -- never called directly.

    See ``build_postgres_repository_bundle``'s docstring above for why this
    marker-function pattern exists; ``training_bundle_factory``'s
    ``postgres`` branch is the real factory.
    """
    raise NotImplementedError(
        "build_postgres_training_repository_bundle is a parametrization marker, not a "
        "real bundle factory -- see training_bundle_factory's postgres branch."
    )


_TRAINING_ADAPTER_FACTORIES = [
    pytest.param(build_in_memory_training_repository_bundle, id="in_memory"),
    pytest.param(build_postgres_training_repository_bundle, id="postgres"),
]


async def _seed_dataset_manifest_for_training_tests(session: AsyncSession) -> None:
    """Inserts one real ``dataset_manifests`` row (id
    ``TRAINING_TEST_DATASET_MANIFEST_ID``) via ``session`` -- never
    committed here (contract-test sessions read their own uncommitted
    writes back within the same test, matching the pool's existing
    convention), just visible for the rest of this session's lifetime."""
    manifest = make_manifest(dataset_id=TRAINING_TEST_DATASET_MANIFEST_ID, scenario_count=20)
    await session.execute(insert(dataset_manifests).values(**dataset_manifest_to_row(manifest)))


async def _seed_benchmark_run_for_training_tests(session: AsyncSession) -> None:
    """Inserts one real ``benchmark_runs`` row (id
    ``TRAINING_TEST_BENCHMARK_RUN_ID``, referencing
    ``TRAINING_TEST_DATASET_MANIFEST_ID``) via ``session`` -- same
    never-committed-here convention as
    ``_seed_dataset_manifest_for_training_tests``."""
    record = BenchmarkRunRecord(
        benchmark_run_id=TRAINING_TEST_BENCHMARK_RUN_ID,
        dataset_id=TRAINING_TEST_DATASET_MANIFEST_ID,
        predictor_name="test-predictor",
        predictor_version="test-1",
        status="completed",
        config_manifest={},
        environment={},
        warnings=[],
        disclosure="Synthetic benchmark environment only; see ADR-0012.",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    await session.execute(insert(benchmark_runs).values(**benchmark_run_record_to_row(record)))


def _build_pooled_postgres_training_bundle(
    session: AsyncSession,
) -> TrainingPostgresRepositoryBundle:
    """One ``TrainingPostgresRepositoryBundle`` wired directly to
    ``session`` -- deliberately not routed through
    ``TrainingPostgresUnitOfWork``'s commit-once/rollback-once semantics
    (see module docstring)."""
    return TrainingPostgresRepositoryBundle(
        training_runs=PostgresTrainingRunRepository(session),
        hyperparameter_trials=PostgresHyperparameterTrialRepository(session),
        calibration_results=PostgresCalibrationResultRepository(session),
        model_manifests=PostgresModelManifestRepository(session),
        model_lifecycle_events=PostgresModelLifecycleEventRepository(session),
        model_artifacts=PostgresModelArtifactRepository(session),
    )


@pytest.fixture(params=_TRAINING_ADAPTER_FACTORIES)
async def training_bundle_factory(
    request: pytest.FixtureRequest,
) -> AsyncIterator[Callable[[], TrainingRepositoryBundle]]:
    """One adapter's training-bundle-construction callable, per
    parametrization -- same structure/pool logic as ``bundle_factory``
    above, applied to the six Phase 4B training repositories instead of
    the four Phase 4A evaluation repositories."""
    if request.param is build_in_memory_training_repository_bundle:
        yield request.param
        return

    # postgres branch -- request the shared Testcontainers admin URL lazily
    # so in-memory-only test runs never touch Docker at all.
    admin_url: str = request.getfixturevalue("postgres_admin_url")

    resources: list[tuple[AsyncEngine, AsyncSession, ProvisionedDatabase]] = []
    try:
        for _ in range(_TRAINING_POOL_SIZE):
            database = await provision_test_database(admin_url)
            engine = build_async_engine(database.url)
            session = build_session_factory(engine)()
            await _seed_dataset_manifest_for_training_tests(session)
            await _seed_benchmark_run_for_training_tests(session)
            resources.append((engine, session, database))

        pool: list[TrainingPostgresRepositoryBundle] = [
            _build_pooled_postgres_training_bundle(session) for _, session, _ in resources
        ]

        def factory() -> TrainingPostgresRepositoryBundle:
            if not pool:
                raise RuntimeError(
                    "postgres training_bundle_factory pool exhausted (max "
                    f"{_TRAINING_POOL_SIZE} calls per test); bump _TRAINING_POOL_SIZE in "
                    "backend/tests/contract/conftest.py if a test needs more "
                    "independently-isolated bundles."
                )
            return pool.pop(0)

        yield factory
    finally:
        for engine, session, database in resources:
            await session.close()
            await engine.dispose()
            await drop_test_database(admin_url, database.name)


@pytest.fixture
def training_bundle(
    training_bundle_factory: Callable[[], TrainingRepositoryBundle],
) -> TrainingRepositoryBundle:
    """A freshly constructed, isolated training repository bundle for one
    test."""
    return training_bundle_factory()


# --- Phase 5A evidence-corpus / retrieval bundle (ADR-0013, Task 5A-2A) ----
#
# Additive, parallel fixture pair for the three evidence-corpus repositories
# (``app.repositories.retrieval_bundle.RetrievalRepositoryBundle``), mirroring
# ``evaluation_bundle``/``evaluation_bundle_factory`` above exactly (same
# pooled Postgres-provisioning design, same parametrization-marker pattern)
# -- nothing above this point is touched by this addition.

_RETRIEVAL_POOL_SIZE = 4


def build_postgres_retrieval_repository_bundle() -> RetrievalPostgresRepositoryBundle:
    """Parametrization marker for the ``postgres`` entry in
    ``_RETRIEVAL_ADAPTER_FACTORIES`` -- never called directly.

    See ``build_postgres_repository_bundle``'s docstring above for why this
    marker-function pattern exists; ``retrieval_bundle_factory``'s
    ``postgres`` branch is the real factory.
    """
    raise NotImplementedError(
        "build_postgres_retrieval_repository_bundle is a parametrization marker, not a "
        "real bundle factory -- see retrieval_bundle_factory's postgres branch."
    )


_RETRIEVAL_ADAPTER_FACTORIES = [
    pytest.param(build_in_memory_retrieval_repository_bundle, id="in_memory"),
    pytest.param(build_postgres_retrieval_repository_bundle, id="postgres"),
]


# Fixed ids every pooled `retrieval_bundle` postgres database is pre-seeded
# with real parent rows for (see the three seed helpers below) --
# `explanation_runs.model_id`/`.training_run_id` (FK -> `model_manifests`/
# `training_runs`) and `.assessment_id` (FK -> `assessments`) are real
# foreign keys (app.db.explanation_models), so a Postgres contract test
# cannot insert an `ExplanationPacket` referencing either family without a
# real parent row, exactly mirroring `TRAINING_TEST_DATASET_MANIFEST_ID`'s
# rationale above -- a separate, fixed set of ids/seed helpers because
# `retrieval_bundle_factory` provisions its own independent pool of
# databases, never shared with `training_bundle_factory`'s pool. Using
# fixed ids across all pooled databases (in_memory does not enforce these
# FKs at all) keeps test code identical across backends.
EXPLANATION_TEST_DATASET_MANIFEST_ID = UUID("33333333-3333-3333-3333-333333333333")
EXPLANATION_TEST_TRAINING_RUN_ID = UUID("44444444-4444-4444-4444-444444444444")
EXPLANATION_TEST_MODEL_ID = UUID("55555555-5555-5555-5555-555555555555")
EXPLANATION_TEST_ASSESSMENT_ID = UUID("66666666-6666-6666-6666-666666666666")


async def _seed_dataset_manifest_for_explanation_tests(session: AsyncSession) -> None:
    """Inserts one real ``dataset_manifests`` row (id
    ``EXPLANATION_TEST_DATASET_MANIFEST_ID``) via ``session`` -- unblocks
    seeding the ``training_runs``/``model_manifests`` rows below, both of
    which require a real ``dataset_manifest_id`` foreign-key parent. Never
    committed here, same convention as
    ``_seed_dataset_manifest_for_training_tests``."""
    manifest = make_manifest(dataset_id=EXPLANATION_TEST_DATASET_MANIFEST_ID, scenario_count=20)
    await session.execute(insert(dataset_manifests).values(**dataset_manifest_to_row(manifest)))


async def _seed_model_for_explanation_tests(session: AsyncSession) -> None:
    """Inserts one real ``training_runs`` row (id
    ``EXPLANATION_TEST_TRAINING_RUN_ID``) via the real
    ``PostgresTrainingRunRepository``, then one real ``model_manifests`` row
    (id ``EXPLANATION_TEST_MODEL_ID``, referencing it) plus its required
    initial ``model_lifecycle_events`` row via the real
    ``PostgresModelManifestRepository.add`` -- unblocks ``explanation_runs``'
    ``model_id``/``training_run_id`` foreign keys for any
    ``ExplanationPacket`` built against ``EXPLANATION_TEST_MODEL_ID``/
    ``EXPLANATION_TEST_TRAINING_RUN_ID``. Goes through the real repository
    ``.add`` methods (not a raw insert) because
    ``PostgresModelManifestRepository.add`` derives ``current_status``/
    ``state_version``/``updated_at`` from ``initial_event`` itself -- a
    business rule the row mapper alone does not encode, so a raw insert
    using only ``model_manifest_record_to_row`` would violate
    ``model_manifests.current_status``'s NOT NULL constraint. Requires
    ``_seed_dataset_manifest_for_explanation_tests`` to have already run
    against the same ``session``. Neither repository call commits --
    same never-committed-here convention as
    ``_seed_benchmark_run_for_training_tests``."""
    training_run = TrainingRunRecord(
        training_run_id=EXPLANATION_TEST_TRAINING_RUN_ID,
        dataset_manifest_id=EXPLANATION_TEST_DATASET_MANIFEST_ID,
        feature_set_version="featureset-2026.1",
        label_definition_version="labeldef-2026.1",
        algorithm_id="logistic_regression",
        algorithm_version="logreg-2026.1",
        training_config_version="trainconfig-2026.1",
        training_config={"seed": 0},
        seed=0,
        validation_subsplit_counts={
            "validation_tune": 10,
            "validation_calibration": 6,
            "validation_policy": 4,
        },
        preprocessing_spec={"feature_set_version": "featureset-2026.1"},
        selected_hyperparameters={"C": 1.0, "class_weight": None},
        coef=[0.1, -0.2],
        intercept=0.05,
        warnings=[],
        environment={},
        disclosure="Synthetic benchmark environment only; see ADR-0012.",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    await PostgresTrainingRunRepository(session).add(training_run)

    model_manifest = ModelManifestRecord(
        model_id=EXPLANATION_TEST_MODEL_ID,
        training_run_id=EXPLANATION_TEST_TRAINING_RUN_ID,
        dataset_manifest_id=EXPLANATION_TEST_DATASET_MANIFEST_ID,
        dataset_checksum="deadbeef",
        feature_set_version="featureset-2026.1",
        label_definition_version="labeldef-2026.1",
        algorithm_id="logistic_regression",
        algorithm_version="logreg-2026.1",
        decision_policy_version="logreg-2026.1+threshold-v1",
        hyperparameters={"C": 1.0, "class_weight": None},
        calibration_method="none",
        threshold=0.62,
        threshold_objective="max_f1",
        threshold_candidate_sweep=[],
        abstention_config={"margin_epsilon": 0.05},
        artifact_id=uuid4(),
        artifact_format="logreg_json_v1",
        artifact_checksum="cafebabe",
        evaluation_linkage=None,
        model_card=ModelCard(
            intended_use="Synthetic decision-support demonstration only.",
            limitations="Trained on synthetic data; not validated against real-world outcomes.",
            synthetic_only_statement="This model is trained and evaluated on synthetic data only.",
            no_real_world_validity_statement=(
                "Performance here does not establish real-world or military effectiveness."
            ),
        ),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        created_by="test-fixture",
        disclosure="Synthetic benchmark environment only; see ADR-0012.",
    )
    initial_event = ModelLifecycleEventRecord(
        event_id=uuid4(),
        model_id=EXPLANATION_TEST_MODEL_ID,
        previous_state=None,
        new_state=ModelLifecycleState.TRAINED,
        occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
        actor="test-fixture",
        actor_type="service",
        rationale="initial training run",
        state_version=0,
        lifecycle_schema_version="lifecycle-v1",
    )
    await PostgresModelManifestRepository(session).add(model_manifest, initial_event=initial_event)


async def _seed_assessment_for_explanation_tests(session: AsyncSession) -> None:
    """Inserts one real ``assessments`` row (id
    ``EXPLANATION_TEST_ASSESSMENT_ID``) via ``session`` -- unblocks
    ``explanation_runs.assessment_id``'s foreign key for any
    ``ExplanationPacket`` built against ``EXPLANATION_TEST_ASSESSMENT_ID``.
    Never committed here, same convention as the other explanation-test
    seed helpers above."""
    assessment = make_assessment(assessment_id=EXPLANATION_TEST_ASSESSMENT_ID)
    await session.execute(insert(assessments).values(**assessment_to_row(assessment)))


# The one persisted HumanReview every pooled `retrieval_bundle` postgres
# database is seeded with: `PostgresHumanReviewPacketRepository.add` (Phase 14
# task C6) refuses a packet whose human-decision fields match no persisted
# review, so contract tests that persist a decided packet use exactly these
# values. Not enforced by the in_memory adapter, whose retrieval bundle is
# isolated from the main bundle.
EXPLANATION_TEST_REVIEWER_ID = "analyst-1"
EXPLANATION_TEST_REVIEW_RATIONALE = "Looks correct on review."
EXPLANATION_TEST_REVIEWED_AT = datetime(2026, 1, 1, tzinfo=UTC)


async def _seed_review_for_explanation_tests(session: AsyncSession) -> None:
    """Inserts one real, terminal ``human_reviews`` row for
    ``EXPLANATION_TEST_ASSESSMENT_ID`` via ``session`` (requires
    ``_seed_assessment_for_explanation_tests`` to have run first). Never
    committed here, same convention as the other explanation-test seed helpers."""
    review = HumanReview(
        assessment_id=EXPLANATION_TEST_ASSESSMENT_ID,
        reviewer_id=EXPLANATION_TEST_REVIEWER_ID,
        decision=ReviewStatus.APPROVED,
        rationale=EXPLANATION_TEST_REVIEW_RATIONALE,
        reviewed_at=EXPLANATION_TEST_REVIEWED_AT,
    )
    await session.execute(insert(human_reviews).values(**human_review_to_row(review)))

def _build_pooled_postgres_retrieval_bundle(
    session: AsyncSession,
) -> RetrievalPostgresRepositoryBundle:
    """One ``RetrievalPostgresRepositoryBundle`` wired directly to
    ``session`` -- deliberately not routed through
    ``RetrievalPostgresUnitOfWork``'s commit-once/rollback-once semantics
    (see module docstring)."""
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


@pytest.fixture(params=_RETRIEVAL_ADAPTER_FACTORIES)
async def retrieval_bundle_factory(
    request: pytest.FixtureRequest,
) -> AsyncIterator[Callable[[], RetrievalRepositoryBundle]]:
    """One adapter's evidence-corpus-bundle-construction callable, per
    parametrization -- same structure/pool logic as ``bundle_factory``
    above, applied to the three Task 5A-2A evidence-corpus repositories
    instead of the six existing ones."""
    if request.param is build_in_memory_retrieval_repository_bundle:
        yield request.param
        return

    # postgres branch -- request the shared Testcontainers admin URL lazily
    # so in-memory-only test runs never touch Docker at all.
    admin_url: str = request.getfixturevalue("postgres_admin_url")

    resources: list[tuple[AsyncEngine, AsyncSession, ProvisionedDatabase]] = []
    try:
        for _ in range(_RETRIEVAL_POOL_SIZE):
            database = await provision_test_database(admin_url)
            engine = build_async_engine(database.url)
            session = build_session_factory(engine)()
            await _seed_dataset_manifest_for_explanation_tests(session)
            await _seed_model_for_explanation_tests(session)
            await _seed_assessment_for_explanation_tests(session)
            await _seed_review_for_explanation_tests(session)
            resources.append((engine, session, database))

        pool: list[RetrievalPostgresRepositoryBundle] = [
            _build_pooled_postgres_retrieval_bundle(session) for _, session, _ in resources
        ]

        def factory() -> RetrievalPostgresRepositoryBundle:
            if not pool:
                raise RuntimeError(
                    "postgres retrieval_bundle_factory pool exhausted (max "
                    f"{_RETRIEVAL_POOL_SIZE} calls per test); bump _RETRIEVAL_POOL_SIZE in "
                    "backend/tests/contract/conftest.py if a test needs more "
                    "independently-isolated bundles."
                )
            return pool.pop(0)

        yield factory
    finally:
        for engine, session, database in resources:
            await session.close()
            await engine.dispose()
            await drop_test_database(admin_url, database.name)


@pytest.fixture
def retrieval_bundle(
    retrieval_bundle_factory: Callable[[], RetrievalRepositoryBundle],
) -> RetrievalRepositoryBundle:
    """A freshly constructed, isolated evidence-corpus repository bundle for
    one test."""
    return retrieval_bundle_factory()


# --- Phase 6 Task 6D analyst bundle (ADR-0014) -----------------------------
#
# Additive, parallel fixture pair for the three Task 6D repositories
# (``app.repositories.analyst_bundle.AnalystRepositoryBundle``), mirroring
# ``retrieval_bundle``/``retrieval_bundle_factory`` above exactly (same
# pooled Postgres-provisioning design, same parametrization-marker pattern)
# -- nothing above this point is touched by this addition.

_ANALYST_POOL_SIZE = 4

# Fixed packet_id every pooled `analyst_bundle` postgres database is
# pre-seeded with a real `human_review_packets` row for (via
# `tests.fixtures.analyst.db_seed.seed_human_review_packet`, which in turn
# seeds every Phase 5A parent that row itself requires) --
# `generation_attempts.human_review_packet_id` is a real, NOT NULL foreign
# key (app.db.analyst_models), so a Postgres contract test cannot insert a
# `GenerationAttempt` without a real parent row, exactly mirroring
# `EXPLANATION_TEST_ASSESSMENT_ID`'s rationale above. Using the same fixed id
# across all pooled databases (in_memory does not enforce this FK at all)
# keeps test code identical across backends.
ANALYST_TEST_PACKET_ID = UUID("77777777-7777-7777-7777-777777777777")


def build_postgres_analyst_repository_bundle() -> AnalystPostgresRepositoryBundle:
    """Parametrization marker for the ``postgres`` entry in
    ``_ANALYST_ADAPTER_FACTORIES`` -- never called directly.

    See ``build_postgres_repository_bundle``'s docstring above for why this
    marker-function pattern exists; ``analyst_bundle_factory``'s ``postgres``
    branch is the real factory.
    """
    raise NotImplementedError(
        "build_postgres_analyst_repository_bundle is a parametrization marker, not a real "
        "bundle factory -- see analyst_bundle_factory's postgres branch."
    )


_ANALYST_ADAPTER_FACTORIES = [
    pytest.param(build_in_memory_analyst_repository_bundle, id="in_memory"),
    pytest.param(build_postgres_analyst_repository_bundle, id="postgres"),
]


def _build_pooled_postgres_analyst_bundle(
    session: AsyncSession,
) -> AnalystPostgresRepositoryBundle:
    """One ``AnalystPostgresRepositoryBundle`` wired directly to ``session``
    -- deliberately not routed through ``AnalystPostgresUnitOfWork``'s
    commit-once/rollback-once semantics (see module docstring)."""
    return AnalystPostgresRepositoryBundle(
        generation_attempts=PostgresGenerationAttemptRepository(session),
        analyst_outputs=PostgresAnalystOutputRepository(session),
        verification_results=PostgresVerificationResultRepository(session),
    )


@pytest.fixture(params=_ANALYST_ADAPTER_FACTORIES)
async def analyst_bundle_factory(
    request: pytest.FixtureRequest,
) -> AsyncIterator[Callable[[], AnalystRepositoryBundle]]:
    """One adapter's analyst-bundle-construction callable, per
    parametrization -- same structure/pool logic as ``retrieval_bundle_factory``
    above, applied to the three Task 6D repositories instead of the
    thirteen Task 5A ones."""
    if request.param is build_in_memory_analyst_repository_bundle:
        yield request.param
        return

    # postgres branch -- request the shared Testcontainers admin URL lazily
    # so in-memory-only test runs never touch Docker at all.
    admin_url: str = request.getfixturevalue("postgres_admin_url")

    resources: list[tuple[AsyncEngine, AsyncSession, ProvisionedDatabase]] = []
    try:
        for _ in range(_ANALYST_POOL_SIZE):
            database = await provision_test_database(admin_url)
            engine = build_async_engine(database.url)
            session = build_session_factory(engine)()
            await seed_human_review_packet(session, packet_id=ANALYST_TEST_PACKET_ID)
            resources.append((engine, session, database))

        pool: list[AnalystPostgresRepositoryBundle] = [
            _build_pooled_postgres_analyst_bundle(session) for _, session, _ in resources
        ]

        def factory() -> AnalystPostgresRepositoryBundle:
            if not pool:
                raise RuntimeError(
                    "postgres analyst_bundle_factory pool exhausted (max "
                    f"{_ANALYST_POOL_SIZE} calls per test); bump _ANALYST_POOL_SIZE in "
                    "backend/tests/contract/conftest.py if a test needs more "
                    "independently-isolated bundles."
                )
            return pool.pop(0)

        yield factory
    finally:
        for engine, session, database in resources:
            await session.close()
            await engine.dispose()
            await drop_test_database(admin_url, database.name)


@pytest.fixture
def analyst_bundle(
    analyst_bundle_factory: Callable[[], AnalystRepositoryBundle],
) -> AnalystRepositoryBundle:
    """A freshly constructed, isolated analyst repository bundle for one
    test."""
    return analyst_bundle_factory()
