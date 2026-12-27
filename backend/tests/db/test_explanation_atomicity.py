"""Transaction-boundary atomicity for ``RetrievalPostgresUnitOfWork``'s
``PostgresExplanationRepository`` (Phase 5A, Task 5A-4A; ADR-0013).

Mirrors ``tests/db/test_evidence_corpus_atomicity.py``'s exact pattern,
applied to ``PostgresExplanationRepository.add``'s two-table write sequence
(``explanation_runs`` then the one present child family). The in-memory
adapter has no transaction concept to test this against; this is
Postgres-only.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_artifact_store import build_in_memory_artifact_store
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresUnitOfWork
from app.adapters.postgres.retrieval_mappers import recompute_explanation_checksum
from app.adapters.postgres.retrieval_unit_of_work import RetrievalPostgresUnitOfWork
from app.adapters.postgres.training_unit_of_work import TrainingPostgresUnitOfWork
from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.clock import FixedClock
from app.db.explanation_models import explanation_runs, feature_contribution_records
from app.evaluation.splitting import SplitName, split_dataset
from app.explanation.rules_explainer import UnrecognizedRuleFactorError
from app.labeling.registry import resolve_label_definition
from app.repositories.errors import (
    ChecksumIntegrityError,
    ExplanationAggregateError,
    RecordNotFoundError,
)
from app.repositories.training_records import (
    ModelCard,
    ModelLifecycleEventRecord,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)
from app.schemas.assessment import RiskFactor
from app.schemas.enums import ExplanationKind
from app.schemas.explanation import ExplanationPacket, FeatureContribution
from app.schemas.provenance import Provenance
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.commands import ExplainDeterministicAssessmentCommand
from app.services.explanation import ExplainDeterministicAssessment, ExplainTrustedPrediction
from app.services.training import (
    EvaluateTrainedModel,
    MarkModelCandidate,
    RequestModelApproval,
    StartTrainingRun,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    ExplainTrustedPredictionCommand,
    MarkModelCandidateCommand,
    RequestModelApprovalCommand,
    StartTrainingRunCommand,
)
from app.training.registry import DEFAULT_TRAINING_CONFIG
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.db.conftest import MigratedDatabase
from tests.unit.evaluation.factories import make_manifest
from tests.unit.schemas.factories import make_assessment

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class _DeliberateFailure(Exception):
    """Raised mid-use-case to simulate a failure between two sequential
    repository writes that must share one transaction."""


def _provenance() -> Provenance:
    return Provenance(source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME)


def _rules_aggregate(**overrides: Any) -> tuple[ExplanationPacket, list[FeatureContribution]]:
    """Deliberately builds a DETERMINISTIC_RULES packet with no rule
    components at all -- used only to exercise pre-write validation
    failures where a real, full aggregate is not required."""
    explanation_id = overrides.pop("explanation_id", uuid4())
    defaults: dict[str, Any] = {
        "explanation_id": explanation_id,
        "schema_version": "explanation-packet-v1",
        "explanation_kind": ExplanationKind.DETERMINISTIC_RULES,
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "assessment_id": uuid4(),
        "ruleset_id": "deterministic-rules-baseline",
        "ruleset_version": "v1",
        "should_abstain": False,
        "provenance": _provenance(),
        "created_at": FIXED_TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    packet = ExplanationPacket(**defaults)
    return packet, []


async def test_explanation_write_rolls_back_both_tables_on_mid_sequence_failure(
    migrated_database: MigratedDatabase,
) -> None:
    """Simulates a failure between the ``explanation_runs`` insert and the
    caller's next intended step -- proves a partial write (root only, no
    children) never survives a rollback.

    ``explanation_runs.model_id``/``.training_run_id`` are real foreign
    keys (``app.db.explanation_models``), so the packet built below must
    reference a real, already-committed ``dataset_manifests`` ->
    ``training_runs`` -> ``model_manifests`` (+ initial lifecycle event)
    parent chain -- seeded here via the real Postgres unit-of-work classes
    that own each table, each in its own committed transaction, before the
    deliberate mid-sequence failure under test. This mirrors
    ``test_explain_deterministic_assessment_service_rolls_back_via_real_postgres_unit_of_work``'s
    own seed-then-fail-then-assert structure further down this file."""
    dataset_manifest_id = uuid4()
    training_run_id = uuid4()
    model_id = uuid4()

    manifest = make_manifest(dataset_id=dataset_manifest_id, scenario_count=20)
    async with EvaluationPostgresUnitOfWork(migrated_database.session_factory) as eval_bundle:
        await eval_bundle.dataset_manifests.add(manifest)

    training_run = TrainingRunRecord(
        training_run_id=training_run_id,
        dataset_manifest_id=dataset_manifest_id,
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
        created_at=FIXED_TIME,
    )
    model_manifest = ModelManifestRecord(
        model_id=model_id,
        training_run_id=training_run_id,
        dataset_manifest_id=dataset_manifest_id,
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
        created_at=FIXED_TIME,
        created_by="test-fixture",
        disclosure="Synthetic benchmark environment only; see ADR-0012.",
    )
    initial_event = ModelLifecycleEventRecord(
        event_id=uuid4(),
        model_id=model_id,
        previous_state=None,
        new_state=ModelLifecycleState.TRAINED,
        occurred_at=FIXED_TIME,
        actor="test-fixture",
        actor_type="service",
        rationale="initial training run",
        state_version=0,
        lifecycle_schema_version="lifecycle-v1",
    )
    async with TrainingPostgresUnitOfWork(migrated_database.session_factory) as train_bundle:
        await train_bundle.training_runs.add(training_run)
        await train_bundle.model_manifests.add(model_manifest, initial_event=initial_event)

    explanation_id = uuid4()
    feature_contributions = [
        FeatureContribution(
            feature_contribution_id=uuid4(),
            explanation_id=explanation_id,
            feature_position=0,
            feature_name="feature_a",
            feature_set_version="v1",
            raw_value=1.0,
            preprocessed_value=1.0,
            coefficient=0.5,
            contribution=0.5,
        )
    ]
    packet = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version="explanation-packet-v1",
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        explanation_generator_id="test-generator",
        explanation_generator_version="1.0.0",
        dataset_snapshot_id=uuid4(),
        scenario_id=uuid4(),
        model_id=model_id,
        model_version="v1",
        training_run_id=training_run_id,
        raw_probability=0.5,
        calibrated_probability=0.5,
        threshold=0.5,
        calibration_present=True,
        should_abstain=False,
        provenance=_provenance(),
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="0" * 64,
    )
    checksum = recompute_explanation_checksum(packet, feature_contributions, [])
    packet = packet.model_copy(update={"checksum": checksum})

    with pytest.raises(_DeliberateFailure):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.explanations.add(packet, feature_contributions, [])
            raise _DeliberateFailure("simulated failure after the aggregate write completed")

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.explanations.get(explanation_id)


async def test_checksum_failure_rolls_back_before_any_row_is_written(
    migrated_database: MigratedDatabase,
) -> None:
    explanation_id = uuid4()
    feature_contributions = [
        FeatureContribution(
            feature_contribution_id=uuid4(),
            explanation_id=explanation_id,
            feature_position=0,
            feature_name="feature_a",
            feature_set_version="v1",
            raw_value=1.0,
            preprocessed_value=1.0,
            coefficient=0.5,
            contribution=0.5,
        )
    ]
    packet = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version="explanation-packet-v1",
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        explanation_generator_id="test-generator",
        explanation_generator_version="1.0.0",
        dataset_snapshot_id=uuid4(),
        scenario_id=uuid4(),
        model_id=uuid4(),
        model_version="v1",
        training_run_id=uuid4(),
        raw_probability=0.5,
        calibrated_probability=0.5,
        threshold=0.5,
        calibration_present=True,
        should_abstain=False,
        provenance=_provenance(),
        created_at=FIXED_TIME,
        disclosure="Fixture disclosure.",
        checksum="f" * 64,  # deliberately wrong -- never matches
    )

    with pytest.raises(ChecksumIntegrityError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            await bundle.explanations.add(packet, feature_contributions, [])

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.explanations.get(explanation_id)


async def test_aggregate_invariant_failure_rolls_back_before_any_row_is_written(
    migrated_database: MigratedDatabase,
) -> None:
    packet, _empty = _rules_aggregate()
    checksum = recompute_explanation_checksum(packet, [], [])
    packet = packet.model_copy(update={"checksum": checksum})

    with pytest.raises(ExplanationAggregateError):
        async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
            # Zero rule_components for a DETERMINISTIC_RULES packet -- a
            # partial packet, rejected before any row is written.
            await bundle.explanations.add(packet, [], [])

    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.explanations.get(packet.explanation_id)


# --- Combined real-service + real-Postgres + induced-failure + audit-table
# assertion (plan section AD's Blocking finding #2 -- no prior test
# combined a real ExplainTrustedPrediction/ExplainDeterministicAssessment
# call, a real RetrievalPostgresUnitOfWork, an induced failure, and a
# direct assertion on live Postgres explanation/audit table state; the
# tests above prove rollback at the repository layer only, with no
# service call and no audit; test_explanation_services.py proves the
# service+audit combination only against the in-memory adapter). Mirrors
# tests/db/test_evidence_corpus_atomicity.py::
# test_register_evidence_corpus_service_rolls_back_via_real_postgres_unit_of_work
# structurally: seed real state in its own committed transaction, attempt
# the real service call inside a fresh pair of real Postgres unit-of-work
# contexts expecting the typed error, then assert live Postgres table
# state in fresh contexts afterward. ---


async def test_explain_deterministic_assessment_service_rolls_back_via_real_postgres_unit_of_work(
    migrated_database: MigratedDatabase,
) -> None:
    """Uses ``ExplainDeterministicAssessment`` (dependency set: assessments/
    explanations/audit/clock -- no artifact loader needed, the smallest of
    the two Task 5A-4A services). Seeds a real ``Assessment`` via the real
    Postgres-backed ``AssessmentRepository`` whose ``risk_factors`` include
    a ``description`` that matches none of the five ``RuleComponentKind``
    templates -- a real, already-implemented, already-in-scope failure
    point (``app.explanation.rules_explainer.UnrecognizedRuleFactorError``,
    plan section H's "Rule-component identity"/fail-closed design), reached
    only AFTER a real database read of the seeded assessment
    (``AssessmentRepository.get``), but before any ``explanation_runs``/
    child/audit row is ever written.
    """
    clock = FixedClock(start=FIXED_TIME)

    bad_factor = RiskFactor(
        description="This risk factor matches none of the five known rule-explanation templates.",
        weight=0.5,
    )
    assessment = make_assessment(risk_factors=[bad_factor])

    # Seed the assessment in its own committed transaction -- the trusted
    # input the failing call below will read for real.
    async with PostgresUnitOfWork(migrated_database.session_factory) as seed_bundle:
        await seed_bundle.assessments.add(assessment)

    with pytest.raises(UnrecognizedRuleFactorError):
        async with (
            RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle,
            PostgresUnitOfWork(migrated_database.session_factory) as audit_bundle,
        ):
            explain = ExplainDeterministicAssessment(
                audit_bundle.assessments, bundle.explanations, audit_bundle.audit, clock
            )
            await explain.execute(
                ExplainDeterministicAssessmentCommand(assessment_id=assessment.assessment_id)
            )

    # No explanation row exists for the attempted explanation...
    async with RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle:
        with pytest.raises(RecordNotFoundError):
            await bundle.explanations.get_for_assessment(assessment.assessment_id)

    # ...and no audit event was appended either -- the failed
    # compute_rule_explanation call never reached the (separate)
    # audit-append call at all.
    async with PostgresUnitOfWork(migrated_database.session_factory) as audit_bundle:
        assert await audit_bundle.audit.list_all() == []


# --- Combined real-service + real-Postgres + induced-failure + audit-table
# assertion for ExplainTrustedPrediction specifically (Task 5A-4A test-only
# correction pass, closing a pre-commit-audit blocking finding: no prior
# test combined a real ExplainTrustedPrediction call, a real
# RetrievalPostgresUnitOfWork, an induced failure, and a direct assertion on
# live Postgres explanation/audit table state -- the test above already
# covers this combination for ExplainDeterministicAssessment;
# tests/integration/test_explanation_services.py proves
# ExplainTrustedPrediction+audit only against the in-memory adapter, with
# no induced failure). This is specifically the flow that resolves and uses
# trusted dataset_snapshot_id/scenario_id values, so this test proves
# rollback/audit behave correctly for that flow, not just the rules path.
# ---


async def test_explain_trusted_prediction_service_rolls_back_via_real_postgres_unit_of_work(
    migrated_database: MigratedDatabase,
) -> None:
    """Trains and approves a real model via the in-memory training/
    evaluation repositories (mirrors
    tests/integration/test_explanation_services.py's own
    _seed_approved_model convention, reimplemented locally per this
    codebase's established "reimplement, don't cross-import a private test
    helper" style). ``ExplainTrustedPrediction`` accepts any Protocol-
    conforming ``DatasetManifestRepository``/``ModelManifestRepository``
    (``app.repositories.evaluation_interfaces``/
    ``app.repositories.training_interfaces``), so wiring those to the
    in-memory adapter while wiring ``explanations``/``audit`` to a REAL
    ``RetrievalPostgresUnitOfWork``/``PostgresUnitOfWork`` pair is a
    legitimate dependency-injection combination, not a shortcut around the
    real service or a real database.

    ``dataset_snapshot_id``/``scenario_id`` are genuinely resolved --
    ``_resolve_verified_predictor_input`` succeeds against the real,
    already-seeded ``DatasetManifest``/split assignment, and the resulting
    ``ExplanationPacket`` carries the real, non-None values for both --
    strictly BEFORE the induced failure below is reached: this model/
    training_run were never independently seeded into the REAL Postgres
    ``model_manifests``/``training_runs`` tables the migrated
    ``explanation_runs`` table's foreign keys reference (a genuine
    deployment would persist both to the same durable store; this test
    intentionally does not, to force a real ``IntegrityError``
    foreign-key violation strictly after dataset_snapshot_id/scenario_id
    have already been used to construct the packet, but strictly before
    the aggregate write completes -- proving no partial
    ExplanationPacket/FeatureContribution row and no audit event survive
    that failure)."""
    clock = FixedClock(start=make_manifest(seed=601, scenario_count=1).created_at)
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()

    manifest = make_manifest(seed=601, scenario_count=300)
    await eval_bundle.dataset_manifests.add(manifest)

    start_training_run = StartTrainingRun(
        eval_bundle.dataset_manifests,
        training_bundle.training_runs,
        training_bundle.hyperparameter_trials,
        training_bundle.calibration_results,
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        artifact_store,
        clock,
    )
    result = await start_training_run.execute(
        StartTrainingRunCommand(
            dataset_id=manifest.dataset_id,
            training_config_version=DEFAULT_TRAINING_CONFIG.version,
        )
    )

    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    loaded = await loader.load(result.model_manifest.model_id)

    evaluate = EvaluateTrainedModel(
        training_bundle.model_manifests,
        eval_bundle.dataset_manifests,
        eval_bundle.benchmark_runs,
        eval_bundle.metric_results,
        eval_bundle.predictions,
        loaded.predictor,
        clock,
    )
    await evaluate.execute(EvaluateTrainedModelCommand(model_id=result.model_manifest.model_id))

    mark_candidate = MarkModelCandidate(
        training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
    )
    await mark_candidate.execute(
        MarkModelCandidateCommand(
            model_id=result.model_manifest.model_id, actor="analyst-1", rationale="looks solid"
        )
    )

    approve = RequestModelApproval(
        training_bundle.model_manifests, build_in_memory_repository_bundle().audit, clock
    )
    await approve.execute(
        RequestModelApprovalCommand(
            model_id=result.model_manifest.model_id, actor="approver-1", rationale="approved"
        )
    )

    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
    label_definition = resolve_label_definition(manifest.label_definition_version)
    split_assignments, _warnings = split_dataset(scenarios, label_definition, manifest.split_config)
    scenario_id = next(sid for sid, split in split_assignments.items() if split == SplitName.TRAIN)

    with pytest.raises(IntegrityError):
        async with (
            RetrievalPostgresUnitOfWork(migrated_database.session_factory) as bundle,
            PostgresUnitOfWork(migrated_database.session_factory) as audit_bundle,
        ):
            explain = ExplainTrustedPrediction(
                eval_bundle.dataset_manifests,
                training_bundle.model_manifests,
                loader,
                bundle.explanations,
                audit_bundle.audit,
                clock,
            )
            await explain.execute(
                ExplainTrustedPredictionCommand(
                    model_id=result.model_manifest.model_id,
                    dataset_snapshot_id=manifest.dataset_id,
                    scenario_id=scenario_id,
                )
            )

    # No ExplanationPacket row (nor any FeatureContribution child row) for
    # this model persisted on real Postgres -- the whole aggregate write
    # rolled back.
    async with migrated_database.engine.connect() as connection:
        explanation_rows = (
            await connection.execute(
                select(explanation_runs).where(
                    explanation_runs.c.model_id == result.model_manifest.model_id
                )
            )
        ).all()
        assert explanation_rows == []

        feature_rows = (await connection.execute(select(feature_contribution_records))).all()
        assert feature_rows == []

    # ...and no audit event was appended either -- the failed persistence
    # attempt never reached the (separate) audit-append call at all.
    async with PostgresUnitOfWork(migrated_database.session_factory) as audit_bundle:
        assert await audit_bundle.audit.list_all() == []
