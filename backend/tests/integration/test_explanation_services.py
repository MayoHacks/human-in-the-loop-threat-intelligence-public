"""Integration tests for ``ExplainTrustedPrediction``/
``ExplainDeterministicAssessment`` (ADR-0013, Task 5A-4A) against real
in-memory repository I/O, including the audit-event side effect (the
three-part audit test's Part 1/Part 2 -- Part 3 reuses the existing
generic append-only trigger test, ``tests/db/test_audit_immutability.py``,
which is action-agnostic and needs no per-action reimplementation).

Seeds a real, fully trained and approved model via the actual training/
evaluation/lifecycle services (mirrors
``tests/integration/test_inference_service.py``'s own
``_seed_approved_model`` convention, reimplemented locally here per this
codebase's established "reimplement, don't cross-import a private test
helper" style) so ``ExplainTrustedPrediction`` is exercised against a real
artifact end-to-end, not a hand-built substitute predictor.
"""

import math
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_artifact_store import build_in_memory_artifact_store
from app.adapters.memory_evaluation import (
    InMemoryEvaluationRepositoryBundle,
    build_in_memory_evaluation_repository_bundle,
)
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.adapters.memory_training import (
    InMemoryTrainingRepositoryBundle,
    build_in_memory_training_repository_bundle,
)
from app.clock import FixedClock
from app.evaluation.dataset import DatasetManifest
from app.evaluation.predictor import PredictorInput
from app.evaluation.splitting import SplitName, split_dataset
from app.explanation.logistic_explainer import compute_explanation
from app.explanation.packet import assemble_logistic_packet
from app.features.extraction import extract_features
from app.features.registry import resolve_feature_set
from app.labeling.registry import resolve_label_definition
from app.repositories.errors import RecordNotFoundError
from app.schemas.assessment import Assessment
from app.schemas.enums import AuditAction, ExplanationKind
from app.schemas.provenance import Provenance
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.commands import ExplainDeterministicAssessmentCommand
from app.services.explanation import ExplainDeterministicAssessment, ExplainTrustedPrediction
from app.services.inference import RunTrustedModelInference
from app.services.training import (
    EvaluateTrainedModel,
    MarkModelCandidate,
    RequestModelApproval,
    StartTrainingRun,
    TrainingRunResult,
)
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    ExplainTrustedPredictionCommand,
    MarkModelCandidateCommand,
    RequestModelApprovalCommand,
    RunTrustedModelInferenceCommand,
    StartTrainingRunCommand,
)
from app.services.training_errors import HoldoutAccessNotAuthorizedError, ModelNotApprovedError
from app.training.registry import DEFAULT_TRAINING_CONFIG
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)
from tests.unit.evaluation.factories import make_manifest, resolve_entities

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)


async def _seed_approved_model(
    *, seed: int, scenario_count: int = 300
) -> tuple[
    InMemoryEvaluationRepositoryBundle,
    InMemoryTrainingRepositoryBundle,
    DatasetManifest,
    TrainingRunResult,
    ExplainTrustedPrediction,
    InMemoryRetrievalRepositoryBundle,
    FixedClock,
    InMemoryRepositoryBundle,
]:
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=make_manifest(seed=seed, scenario_count=1).created_at)

    manifest = make_manifest(seed=seed, scenario_count=scenario_count)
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
            dataset_id=manifest.dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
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

    explain = ExplainTrustedPrediction(
        eval_bundle.dataset_manifests,
        training_bundle.model_manifests,
        loader,
        retrieval_bundle.explanations,
        main_bundle.audit,
        clock,
    )
    return (
        eval_bundle,
        training_bundle,
        manifest,
        result,
        explain,
        retrieval_bundle,
        clock,
        main_bundle,
    )


def _scenario_id_in_split(manifest: DatasetManifest, split: SplitName) -> UUID:
    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
    label_definition = resolve_label_definition(manifest.label_definition_version)
    split_assignments, _warnings = split_dataset(scenarios, label_definition, manifest.split_config)
    for scenario_id, assigned_split in split_assignments.items():
        if assigned_split == split:
            return scenario_id
    raise AssertionError(f"no scenario assigned to split {split} for this manifest/seed")


async def test_explain_trusted_prediction_persists_a_logistic_packet_with_feature_contributions() -> None:  # noqa: E501
    (
        _eval,
        _training,
        manifest,
        result,
        explain,
        retrieval_bundle,
        _clock,
        _main,
    ) = await _seed_approved_model(seed=501)
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    packet = await explain.execute(
        ExplainTrustedPredictionCommand(
            model_id=result.model_manifest.model_id,
            dataset_snapshot_id=manifest.dataset_id,
            scenario_id=scenario_id,
        )
    )

    assert packet.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION
    assert packet.model_id == result.model_manifest.model_id
    assert packet.dataset_snapshot_id == manifest.dataset_id
    assert packet.scenario_id == scenario_id

    stored_packet, stored_features, stored_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert stored_packet == packet
    assert len(stored_features) > 0
    assert stored_rules == []


async def test_explain_trusted_prediction_records_exactly_one_audit_event_with_expected_shape() -> (
    None
):
    (
        _eval,
        _training,
        manifest,
        result,
        explain,
        _retrieval_bundle,
        clock,
        main_bundle,
    ) = await _seed_approved_model(seed=502)
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    packet = await explain.execute(
        ExplainTrustedPredictionCommand(
            model_id=result.model_manifest.model_id,
            dataset_snapshot_id=manifest.dataset_id,
            scenario_id=scenario_id,
        )
    )

    events = await main_bundle.audit.list_all()
    assert len(events) == 1
    event = events[0]
    assert event.action == AuditAction.EXPLANATION_GENERATED
    assert event.subject_type == "ExplanationPacket"
    assert event.subject_id == packet.explanation_id
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.details["explanation_kind"] == ExplanationKind.LOGISTIC_REGRESSION.value
    assert event.details["model_id"] == str(result.model_manifest.model_id)
    assert event.details["dataset_snapshot_id"] == str(manifest.dataset_id)
    assert event.details["scenario_id"] == str(scenario_id)
    assert event.provenance is not None


async def test_explain_trusted_prediction_refuses_unapproved_model_like_inference_does() -> None:
    """Shared-gate parity test: ``ExplainTrustedPrediction`` refuses an
    unapproved model with the identical ``ModelNotApprovedError``
    ``RunTrustedModelInference`` raises."""
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    clock = FixedClock(start=make_manifest(seed=503, scenario_count=1).created_at)
    manifest = make_manifest(seed=503, scenario_count=300)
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
            dataset_id=manifest.dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
        )
    )
    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    inference = RunTrustedModelInference(
        eval_bundle.dataset_manifests, training_bundle.model_manifests, loader, clock
    )
    explain = ExplainTrustedPrediction(
        eval_bundle.dataset_manifests,
        training_bundle.model_manifests,
        loader,
        retrieval_bundle.explanations,
        main_bundle.audit,
        clock,
    )

    with pytest.raises(ModelNotApprovedError):
        await inference.execute(
            RunTrustedModelInferenceCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=manifest.dataset_id,
                scenario_id=scenario_id,
            )
        )
    with pytest.raises(ModelNotApprovedError):
        await explain.execute(
            ExplainTrustedPredictionCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=manifest.dataset_id,
                scenario_id=scenario_id,
            )
        )
    assert await main_bundle.audit.list_all() == []


async def test_explain_trusted_prediction_refuses_holdout_scenario_like_inference_does() -> None:
    (
        _eval,
        _training,
        manifest,
        result,
        explain,
        _retrieval_bundle,
        _clock,
        _main,
    ) = await _seed_approved_model(seed=504)
    scenario_id = _scenario_id_in_split(manifest, SplitName.HOLDOUT)

    with pytest.raises(HoldoutAccessNotAuthorizedError):
        await explain.execute(
            ExplainTrustedPredictionCommand(
                model_id=result.model_manifest.model_id,
                dataset_snapshot_id=manifest.dataset_id,
                scenario_id=scenario_id,
            )
        )


# --- ExplainDeterministicAssessment ---


async def test_explain_deterministic_assessment_persists_a_rules_packet_with_components() -> None:
    main_bundle = build_in_memory_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    clock = FixedClock(start=START_TIME)

    assessment: Assessment = build_adversarial_affiliation_assessment()
    await main_bundle.assessments.add(assessment)

    explain = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    packet = await explain.execute(
        ExplainDeterministicAssessmentCommand(assessment_id=assessment.assessment_id)
    )

    assert packet.explanation_kind == ExplanationKind.DETERMINISTIC_RULES
    assert packet.assessment_id == assessment.assessment_id

    stored_packet, stored_features, stored_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert stored_packet == packet
    assert stored_features == []
    assert len(stored_rules) == 5


async def test_explain_deterministic_assessment_records_exactly_one_audit_event() -> None:
    main_bundle = build_in_memory_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    clock = FixedClock(start=START_TIME)

    assessment = build_adversarial_affiliation_assessment()
    await main_bundle.assessments.add(assessment)

    explain = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    packet = await explain.execute(
        ExplainDeterministicAssessmentCommand(assessment_id=assessment.assessment_id)
    )

    events = await main_bundle.audit.list_all()
    assert len(events) == 1
    event = events[0]
    assert event.action == AuditAction.EXPLANATION_GENERATED
    assert event.subject_id == packet.explanation_id
    assert event.occurred_at == clock.now()
    assert event.is_synthetic is True
    assert event.details["explanation_kind"] == ExplanationKind.DETERMINISTIC_RULES.value
    assert event.details["assessment_id"] == str(assessment.assessment_id)


async def test_explain_deterministic_assessment_raises_not_found_and_appends_no_audit_event() -> (
    None
):
    main_bundle = build_in_memory_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    clock = FixedClock(start=START_TIME)

    explain = ExplainDeterministicAssessment(
        main_bundle.assessments, retrieval_bundle.explanations, main_bundle.audit, clock
    )
    with pytest.raises(RecordNotFoundError):
        await explain.execute(ExplainDeterministicAssessmentCommand(assessment_id=uuid4()))

    assert await main_bundle.audit.list_all() == []


# --- Durable-artifact reload explanation equivalence (plan section H/S,
# item D -- required, independently named test; CORRECTED 2026-08-03, see
# plan section H's "CORRECTION" and section AD's implementation/
# post-implementation correction ledger for the full history) ---


async def test_durable_artifact_reload_produces_an_equivalent_explanation() -> None:
    """Trains and persists the approved canonical Phase 4B artifact once,
    keeping the resulting ``TrainingRunResult`` as the trusted, pre-round-
    trip ground-truth reference, then reloads the artifact through the
    REAL, production ``TrustedArtifactLoader.load()`` path and asserts the
    reloaded explanation matches that ground truth -- proving no silent
    refit anywhere in the load path.

    **Corrected design (2026-08-03, resolves a blocking finding
    independently confirmed by architecture-reviewer, security-governance-
    reviewer, and test-auditor; see plan section H's "CORRECTION" and
    section AD's ledger):** the original version of this test compared two
    independent ``TrustedArtifactLoader.load()`` calls against the same
    persisted artifact to each other. That comparison cannot prove "no
    silent refit": a deterministic refit performed identically on every
    load would also make the two loads agree, since both would still
    produce byte-identical output. Verified directly against the live
    code: no committed Phase 4B service exposes the transient,
    pre-serialization in-memory predictor a caller could use as a true
    "before any artifact round trip" reference -- ``StartTrainingRun
    .execute()`` fits ``coef``/``intercept``/``preprocessing_spec``/
    calibration as local values and persists them directly, and its
    return value, ``TrainingRunResult``, is "deliberately a plain class,
    not a Pydantic model or an ORM object" (its own docstring) carrying
    only plain record types, never a predictor. Per the correction's
    explicit instruction not to widen Phase 4B merely to make that literal
    wording possible, this test instead uses ``TrainingRunResult``'s own
    plain data records -- ``training_run.coef``/``.intercept``/
    ``.preprocessing_spec``, ``calibration_result.calibration_bins_after``,
    ``model_manifest.threshold``/``.abstention_config`` -- as the trusted,
    already-public, separately-persisted-and-already-committed ground
    truth (the exact records
    ``backend/tests/integration/test_artifact_reload_reproducibility.py::
    test_reload_of_a_genuinely_calibrated_model_preserves_bins_and_predictions``
    already treats as authoritative for reload fidelity). The reload
    itself still goes through the real, unmodified
    ``TrustedArtifactLoader.load()`` path -- no hand-built substitute
    predictor, no shortcut.

    This test proves the reloaded predictor exactly matches the
    *separately persisted* training-run/calibration/manifest records
    (i.e. no silent refit or misparse anywhere in the load path, and no
    drift between ``StartTrainingRun``'s own independent database writes)
    -- it does not re-prove that ``StartTrainingRun``'s own write path
    faithfully transcribed the original in-process fit into those records
    in the first place; that write-path fidelity is Phase 4B's own
    pre-existing, already-reviewed responsibility, out of scope here.

    The original two-independent-``load()``-calls comparison is
    **retained** below as a secondary, non-load-bearing check -- it
    remains valid evidence that the load path is deterministic across
    repeated calls, it is simply no longer treated as the *sole* proof of
    reload fidelity.

    **Honest scope note (verified directly against the live schema):**
    ``training_run.label_definition_version`` has no corresponding field
    anywhere on ``ExplanationPacket``/``FeatureContribution``/
    ``LogisticExplanation`` -- the explanation-construction contract never
    carries a label-definition-version field at all (only
    ``feature_set_version`` is carried, on each ``FeatureContribution``
    row). No production field is added here merely to make that one
    comparison possible (adding one would be a Task 5A-4A production-
    schema change, out of scope for this test-only correction pass) --
    mirroring the plan's own "Fields unavailable through the supported
    artifact interface" pattern already established for this same test.
    """
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()
    # seed/scenario_count reused from
    # test_artifact_reload_reproducibility.py's own
    # test_reload_of_a_genuinely_calibrated_model_preserves_bins_and_predictions
    # -- empirically confirmed there to pass the calibration gate, so
    # calibration_bins_after is genuinely populated below and the
    # calibration-bin ground-truth comparison is not vacuously None == None.
    clock = FixedClock(start=make_manifest(seed=901, scenario_count=1).created_at)
    manifest = make_manifest(seed=901, scenario_count=3000)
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
            dataset_id=manifest.dataset_id, training_config_version=DEFAULT_TRAINING_CONFIG.version
        )
    )
    # Confirm this fixture genuinely exercises the calibrated path -- a
    # test claiming to prove calibration-bin ground-truth fidelity is
    # meaningless if the gate never actually passed (mirrors
    # test_artifact_reload_reproducibility.py's own guard).
    assert result.calibration_result.gate_passed is True
    assert result.calibration_result.calibration_bins_after is not None

    loader = TrustedArtifactLoader(
        training_bundle.model_manifests,
        training_bundle.model_artifacts,
        training_bundle.training_runs,
        artifact_store,
    )
    scenario_id = _scenario_id_in_split(manifest, SplitName.TRAIN)

    scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
    feature_set = resolve_feature_set(manifest.feature_set_version)
    features_by_id = {s.scenario_id: extract_features(s, feature_set) for s in scenarios}
    scenario_by_id = {s.scenario_id: s for s in scenarios}
    scenario = scenario_by_id[scenario_id]
    event = scenario.observed_events[0]
    resolved_entities = resolve_entities(event, scenario.entities)
    predictor_input = PredictorInput(
        scenario_id=scenario.scenario_id,
        generated_at=scenario.generated_at,
        event=event,
        evidence=scenario.evidence_items,
        entities=resolved_entities,
        features=features_by_id[scenario_id],
    )

    # Two independent, real, production loads of the same persisted
    # artifact -- RETAINED as a secondary, non-load-bearing determinism
    # check (see docstring): still valid evidence the load path is
    # deterministic across repeated calls, no longer the sole proof of
    # fidelity.
    first_loaded = await loader.load(result.model_manifest.model_id)
    second_loaded = await loader.load(result.model_manifest.model_id)

    first_detail = first_loaded.predictor.explain(predictor_input)
    second_detail = second_loaded.predictor.explain(predictor_input)
    first_explanation = compute_explanation(first_detail)
    second_explanation = compute_explanation(second_detail)

    assert first_explanation.feature_contributions == second_explanation.feature_contributions
    assert first_explanation.intercept == second_explanation.intercept
    assert first_explanation.logit == second_explanation.logit
    assert first_explanation.raw_probability == second_explanation.raw_probability
    assert first_explanation.calibrated_probability == second_explanation.calibrated_probability
    assert first_explanation.threshold == second_explanation.threshold
    assert first_explanation.uncertainty_lower == second_explanation.uncertainty_lower
    assert first_explanation.uncertainty_upper == second_explanation.uncertainty_upper
    assert first_explanation.should_abstain == second_explanation.should_abstain
    assert first_explanation.abstention_reason_codes == second_explanation.abstention_reason_codes
    assert first_explanation.calibration_present == second_explanation.calibration_present
    assert first_explanation.model_version == second_explanation.model_version
    assert first_explanation.feature_set_version == second_explanation.feature_set_version
    assert first_loaded.manifest.model_id == second_loaded.manifest.model_id
    assert first_loaded.manifest.training_run_id == second_loaded.manifest.training_run_id

    # --- Ground-truth comparison against TrainingRunResult (the strongest
    # equivalence actually supported by the existing, committed Phase 4B
    # contract -- see docstring and plan section H's "CORRECTION"). Every
    # value below is drawn from `result` (persisted directly by
    # StartTrainingRun.execute() from the true in-memory fit, in a
    # different table from the artifact JSON file) or independently
    # recomputed -- never from a second reload or a second call to
    # compute_explanation.
    preprocessing_spec = result.training_run.preprocessing_spec
    expected_feature_order = tuple(preprocessing_spec["feature_order"])
    expected_stats = preprocessing_spec["stats"]

    # Ordered feature names/order.
    assert first_detail.ordered_feature_names == expected_feature_order

    # Coefficients / intercept.
    assert list(first_detail.coefficients) == pytest.approx(result.training_run.coef)
    assert first_detail.intercept == pytest.approx(result.training_run.intercept)

    # Preprocessed feature values, recomputed independently from
    # preprocessing_spec's own center/scale (never from the reloaded
    # predictor's internals) and compared against the reloaded predictor's
    # own ordered_preprocessed_feature_values.
    raw_feature_values = predictor_input.features.values
    missingness = predictor_input.features.missingness
    expected_preprocessed: list[float] = []
    for name in expected_feature_order:
        stat = expected_stats[name]
        is_missing = missingness.get(name, False)
        raw = stat["missing_fill_value"] if is_missing else raw_feature_values[name]
        expected_preprocessed.append((raw - stat["center"]) / stat["scale"])
    assert list(first_detail.ordered_preprocessed_feature_values) == pytest.approx(
        expected_preprocessed
    )

    # Reconstructed logit / uncalibrated probability, recomputed via the
    # identical independently-pinned formula
    # logistic_explanation_fixtures.py's own module docstring hand-computes
    # (`1 / (1 + e^-logit)`, via math.exp) -- never a second call to
    # compute_explanation to produce this "expected" value.
    expected_logit = result.training_run.intercept + sum(
        coef * preprocessed
        for coef, preprocessed in zip(result.training_run.coef, expected_preprocessed, strict=True)
    )
    expected_raw_probability = 1.0 / (1.0 + math.exp(-expected_logit))
    assert first_explanation.logit == pytest.approx(expected_logit)
    assert first_explanation.raw_probability == pytest.approx(expected_raw_probability)

    # Calibration bins -- ground truth is the separately persisted
    # calibration_results row, mirroring
    # test_artifact_reload_reproducibility.py's own comparison exactly.
    assert (
        first_loaded.predictor._model.calibration_bins
        == result.calibration_result.calibration_bins_after
    )

    # Decision threshold / abstention policy -- ground truth is the
    # separately persisted model_manifests row, already returned by
    # TrustedArtifactLoader.load() itself as LoadedTrainedModel.manifest
    # (zero extra repository calls needed).
    assert first_loaded.manifest.threshold == result.model_manifest.threshold
    assert first_loaded.manifest.abstention_config == result.model_manifest.abstention_config
    assert first_explanation.threshold == pytest.approx(result.model_manifest.threshold)

    # Feature-set version -- ground truth is the separately persisted
    # training_runs row, cross-checked against the real, production
    # FeatureContribution rows a full packet assembly produces
    # (app.explanation.packet.assemble_logistic_packet, unchanged; see
    # docstring's "Honest scope note" on label_definition_version, which
    # has no corresponding field to compare against anywhere in this
    # contract).
    packet, feature_contributions = assemble_logistic_packet(
        first_explanation,
        explanation_id=uuid4(),
        dataset_snapshot_id=manifest.dataset_id,
        scenario_id=scenario_id,
        model_id=result.model_manifest.model_id,
        training_run_id=result.model_manifest.training_run_id,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        provenance=Provenance(
            source_system="test-durable-artifact-reload",
            source_id=str(result.model_manifest.model_id),
            retrieved_or_ingested_at=clock.now(),
        ),
        created_at=clock.now(),
    )
    assert packet.training_run_id == result.model_manifest.training_run_id
    assert all(
        fc.feature_set_version == result.training_run.feature_set_version
        for fc in feature_contributions
    )
