"""Tests for the Phase 4B training/model-governance CLI scripts (ADR-0012
Section T; Task #6).

Every script is invoked in-process by calling its own ``main(argv)``
function directly (never a subprocess) -- fast, and lets ``pytest.raises
(SystemExit)`` assert on the exact exit code each script produces. Test
functions are deliberately plain ``def``, not ``async def``: each script's
``main`` calls ``asyncio.run(...)`` itself (``scripts._shared.run``), which
raises if called from inside an already-running event loop -- exactly the
loop pytest-asyncio (``asyncio_mode = "auto"``) would open for an ``async
def`` test. Setup that needs to await repository calls goes through
``asyncio.run(...)`` explicitly, once, before any script's ``main`` runs.

``scripts._shared.build_in_memory_training_repository_bundle`` is
monkeypatched to return one pre-seeded bundle per test (built by running the
real ``StartTrainingRun`` service, never a hand-assembled record) --
each script's own ``open_training_bundle("memory")`` call would otherwise
build a brand-new, empty bundle every time, which is correct production
behavior (see ``scripts._shared``'s own docstring) but makes a multi-step
CLI flow untestable without this seam.

``train_model.py``/``evaluate_model.py`` (ADR-0012 Task #7) are tested
separately, below, with ``ARTIFACT_ROOT`` monkeypatched to a real
``tmp_path`` -- these two scripts always use the durable
``FilesystemArtifactStore``, never the in-memory adapter, so their tests
exercise real file I/O rather than patching the store away.
"""

import ast
import asyncio
import importlib
import json
import types
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.adapters.memory_artifact_store import build_in_memory_artifact_store
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_training import (
    InMemoryTrainingRepositoryBundle,
    build_in_memory_training_repository_bundle,
)
from app.clock import FixedClock
from app.repositories.training_records import ModelLifecycleEventRecord, ModelLifecycleState
from app.services.training import StartTrainingRun, TrainingRunResult
from app.services.training_commands import StartTrainingRunCommand
from app.training.registry import DEFAULT_TRAINING_CONFIG
from scripts import (
    approve_model,
    evaluate_model,
    get_model_card,
    get_model_lifecycle_history,
    get_model_manifest,
    get_training_run,
    list_model_manifests,
    list_training_runs,
    mark_model_candidate,
    reject_model,
    retire_model,
    train_model,
)
from tests.unit.evaluation.factories import make_manifest

START_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_LIFECYCLE_MUTATION_SCRIPTS = (mark_model_candidate, approve_model, reject_model, retire_model)
_READ_SCRIPTS = (
    get_training_run,
    list_training_runs,
    get_model_manifest,
    list_model_manifests,
    get_model_lifecycle_history,
    get_model_card,
)

_FORBIDDEN_LEAK_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
    '  File "',
    "sqlalchemy",
    "asyncpg",
)


async def _seed_trained_model_async(
    *, seed: int, scenario_count: int = 300, advance_to_evaluated: bool = False
) -> tuple[InMemoryTrainingRepositoryBundle, TrainingRunResult]:
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    artifact_store = build_in_memory_artifact_store()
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
            dataset_id=manifest.dataset_id,
            training_config_version=DEFAULT_TRAINING_CONFIG.version,
        )
    )

    if advance_to_evaluated:
        # A direct repository write standing in for a full evaluate_model.py
        # run -- these lifecycle-only tests need a model already past
        # TRAINED, not a real benchmark run (see the dedicated
        # train_model.py/evaluate_model.py functional tests below for that).
        projection = await training_bundle.model_manifests.get_lifecycle_projection(
            result.model_manifest.model_id
        )
        await training_bundle.model_manifests.apply_lifecycle_transition(
            result.model_manifest.model_id,
            projection.state_version,
            ModelLifecycleEventRecord(
                event_id=uuid4(),
                model_id=result.model_manifest.model_id,
                previous_state=ModelLifecycleState.TRAINED,
                new_state=ModelLifecycleState.EVALUATED,
                occurred_at=START_TIME,
                actor="test-harness",
                actor_type="service",
                rationale="test-only direct transition standing in for evaluate_model.py",
                state_version=projection.state_version + 1,
                lifecycle_schema_version="lifecycle-v1",
            ),
        )

    return training_bundle, result


def _seed_trained_model(
    *, seed: int, scenario_count: int = 300, advance_to_evaluated: bool = False
) -> tuple[InMemoryTrainingRepositoryBundle, TrainingRunResult]:
    return asyncio.run(
        _seed_trained_model_async(
            seed=seed, scenario_count=scenario_count, advance_to_evaluated=advance_to_evaluated
        )
    )


def _patch_memory_bundle(
    monkeypatch: pytest.MonkeyPatch, bundle: InMemoryTrainingRepositoryBundle
) -> None:
    """Makes every script's ``--backend memory`` (the default) resolve to
    this one pre-seeded bundle for the duration of one test."""
    monkeypatch.setattr(
        "scripts._shared.build_in_memory_training_repository_bundle", lambda: bundle
    )


def test_get_training_run_success_prints_deterministic_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=101)
    _patch_memory_bundle(monkeypatch, bundle)

    get_training_run.main(["--training-run-id", str(result.training_run.training_run_id)])

    body = json.loads(capsys.readouterr().out)
    assert body["training_run_id"] == str(result.training_run.training_run_id)
    assert isinstance(body["disclosure"], str) and body["disclosure"]


def test_list_training_runs_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=102)
    _patch_memory_bundle(monkeypatch, bundle)

    list_training_runs.main([])

    body = json.loads(capsys.readouterr().out)
    assert isinstance(body, list)
    assert len(body) == 1
    assert body[0]["training_run_id"] == str(result.training_run.training_run_id)


def test_get_model_manifest_reports_trained_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=103)
    _patch_memory_bundle(monkeypatch, bundle)

    get_model_manifest.main(["--model-id", str(result.model_manifest.model_id)])

    body = json.loads(capsys.readouterr().out)
    assert body["manifest"]["model_id"] == str(result.model_manifest.model_id)
    assert body["lifecycle"]["current_status"] == ModelLifecycleState.TRAINED.value
    assert body["lifecycle"]["state_version"] == 0


def test_list_model_manifests_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=104)
    _patch_memory_bundle(monkeypatch, bundle)

    list_model_manifests.main([])

    body = json.loads(capsys.readouterr().out)
    assert isinstance(body, list)
    assert body[0]["model_id"] == str(result.model_manifest.model_id)


def test_get_model_card_returns_narrative_fields(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=105)
    _patch_memory_bundle(monkeypatch, bundle)

    get_model_card.main(["--model-id", str(result.model_manifest.model_id)])

    body = json.loads(capsys.readouterr().out)
    card = result.model_manifest.model_card
    assert body["model_card"]["intended_use"] == card.intended_use
    assert body["model_card"]["no_real_world_validity_statement"] == (
        card.no_real_world_validity_statement
    )
    assert isinstance(body["disclosure"], str) and body["disclosure"]


def test_mark_candidate_then_approve_then_retire_full_flow_and_no_automatic_approval(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Confirms the full lifecycle-mutation flow works end to end, that a
    model is never automatically approved (it sits at CANDIDATE until an
    explicit ``approve_model`` call), and that the lifecycle-history route
    reflects the full ordered history afterward."""
    bundle, result = _seed_trained_model(seed=106, advance_to_evaluated=True)
    _patch_memory_bundle(monkeypatch, bundle)
    model_id = str(result.model_manifest.model_id)

    mark_model_candidate.main(
        ["--model-id", model_id, "--actor", "analyst-1", "--rationale", "looks solid"]
    )
    capsys.readouterr()

    # No automatic approval: still CANDIDATE, never
    # APPROVED_FOR_SYNTHETIC_EVALUATION, until an explicit approve call.
    get_model_manifest.main(["--model-id", model_id])
    body = json.loads(capsys.readouterr().out)
    assert body["lifecycle"]["current_status"] == ModelLifecycleState.CANDIDATE.value

    approve_model.main(
        ["--model-id", model_id, "--actor", "approver-1", "--rationale", "approved"]
    )
    approve_body = json.loads(capsys.readouterr().out)
    assert (
        approve_body["current_status"]
        == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION.value
    )

    retire_model.main(
        ["--model-id", model_id, "--actor", "approver-1", "--rationale", "superseded"]
    )
    retire_body = json.loads(capsys.readouterr().out)
    assert retire_body["current_status"] == ModelLifecycleState.RETIRED.value

    get_model_lifecycle_history.main(["--model-id", model_id])
    history_body = json.loads(capsys.readouterr().out)
    assert [event["state_version"] for event in history_body["events"]] == [0, 1, 2, 3, 4]
    assert [event["new_state"] for event in history_body["events"]] == [
        ModelLifecycleState.TRAINED.value,
        ModelLifecycleState.EVALUATED.value,
        ModelLifecycleState.CANDIDATE.value,
        ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION.value,
        ModelLifecycleState.RETIRED.value,
    ]


def test_reject_model_requires_candidate_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=107)
    _patch_memory_bundle(monkeypatch, bundle)
    model_id = str(result.model_manifest.model_id)

    with pytest.raises(SystemExit) as exc_info:
        reject_model.main(["--model-id", model_id, "--actor", "a", "--rationale", "r"])

    assert exc_info.value.code == 1
    stderr = capsys.readouterr().err
    body = json.loads(stderr)
    assert body["error"] == "illegal_lifecycle_transition"


def test_second_candidate_transition_fails_nonzero_without_partial_write(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=108, advance_to_evaluated=True)
    _patch_memory_bundle(monkeypatch, bundle)
    model_id = str(result.model_manifest.model_id)

    mark_model_candidate.main(
        ["--model-id", model_id, "--actor", "analyst-1", "--rationale", "first"]
    )
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc_info:
        mark_model_candidate.main(
            ["--model-id", model_id, "--actor", "analyst-1", "--rationale", "second"]
        )

    assert exc_info.value.code == 1
    stderr = capsys.readouterr().err
    body = json.loads(stderr)
    assert body["error"] == "illegal_lifecycle_transition"
    for forbidden in _FORBIDDEN_LEAK_SUBSTRINGS:
        assert forbidden not in stderr


def test_get_model_manifest_missing_exits_nonzero_without_leaking_internals(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No monkeypatch here: the default fresh, empty in-memory bundle each
    script builds on its own is exactly what a genuinely unknown model_id
    should hit."""
    with pytest.raises(SystemExit) as exc_info:
        get_model_manifest.main(["--model-id", str(uuid4())])

    assert exc_info.value.code == 1
    stderr = capsys.readouterr().err
    body = json.loads(stderr)
    assert body["error"] == "record_not_found"
    assert isinstance(body["message"], str) and body["message"]
    for forbidden in _FORBIDDEN_LEAK_SUBSTRINGS:
        assert forbidden not in stderr


def test_blank_actor_is_rejected_even_though_argparse_accepts_the_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bundle, result = _seed_trained_model(seed=109, advance_to_evaluated=True)
    _patch_memory_bundle(monkeypatch, bundle)
    model_id = str(result.model_manifest.model_id)

    with pytest.raises(SystemExit) as exc_info:
        mark_model_candidate.main(
            ["--model-id", model_id, "--actor", "   ", "--rationale", "reason"]
        )

    assert exc_info.value.code == 1
    body = json.loads(capsys.readouterr().err)
    assert body["error"] == "missing_actor_or_rationale"


def test_actor_argument_is_required_by_argparse() -> None:
    """``--actor``/``--rationale`` are argparse ``required=True`` -- an
    entirely missing flag is a usage error (exit code 2, before any service
    or repository code runs at all), never a silent default."""
    with pytest.raises(SystemExit) as exc_info:
        mark_model_candidate.build_parser().parse_args(
            ["--model-id", str(uuid4()), "--rationale", "reason"]
        )
    assert exc_info.value.code == 2


def test_approve_model_rejects_unknown_backend_choice() -> None:
    with pytest.raises(SystemExit) as exc_info:
        approve_model.build_parser().parse_args(
            [
                "--model-id",
                str(uuid4()),
                "--actor",
                "a",
                "--rationale",
                "r",
                "--backend",
                "filesystem",
            ]
        )
    assert exc_info.value.code == 2


_DURABLE_SCRIPTS = (train_model, evaluate_model)
_ALL_SCRIPTS = (*_READ_SCRIPTS, *_LIFECYCLE_MUTATION_SCRIPTS, *_DURABLE_SCRIPTS)


@pytest.mark.parametrize("module", _ALL_SCRIPTS, ids=lambda module: module.__name__)
def test_every_script_exposes_only_bounded_arguments(module: types.ModuleType) -> None:
    """Structural guard: every script's parser exposes only UUIDs, fixed
    enum-like choices (``--backend``/``--algorithm-id``), and short
    human-authored strings -- never a file path, import string, shell
    command, or free-form config/hyperparameter flag."""
    parser = module.build_parser()
    dest_names = {action.dest for action in parser._actions if action.dest != "help"}
    allowed = {
        "model_id",
        "training_run_id",
        "actor",
        "rationale",
        "backend",
        "dataset_id",
        "algorithm_id",
        "config_version",
    }
    assert dest_names <= allowed, f"{module.__name__} exposes unexpected arguments: {dest_names}"

    for action in parser._actions:
        if action.dest == "backend":
            assert action.choices == ("memory", "postgres")
        if action.dest in ("model_id", "training_run_id", "dataset_id"):
            assert action.type is UUID
        if action.dest == "algorithm_id":
            assert action.choices == ["logistic_regression"]


def test_no_script_module_imports_pickle_joblib_or_subprocess() -> None:
    """Every script only ever talks to the application services layer --
    never spawns a process, imports a code-execution-risk module, or reads
    an arbitrary path directly (module-level ``os``/``pathlib`` use is
    confined to ``app.config``/``app.adapters``, imported and called, never
    inlined into a script itself)."""
    for module in _ALL_SCRIPTS:
        source_path = module.__file__
        assert source_path is not None
        with open(source_path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        imported_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported_names.add(node.module.split(".")[0])
        assert "pickle" not in imported_names
        assert "joblib" not in imported_names
        assert "subprocess" not in imported_names
        assert "os" not in imported_names


def test_scripts_package_is_importable() -> None:
    importlib.import_module("scripts")


# --- train_model.py / evaluate_model.py: durable, filesystem-backed flow ----


def _seed_shared_bundles_for_cli(
    monkeypatch: pytest.MonkeyPatch, *, seed: int
) -> tuple[object, object, UUID]:
    """Builds one shared in-memory evaluation bundle (seeded with one
    dataset manifest) and one shared in-memory training bundle, and
    monkeypatches both ``scripts._shared`` and ``scripts.evaluate_model``'s
    own directly-imported factory functions to return them -- so a
    ``train_model.main(...)`` call followed by an ``evaluate_model.main(...)``
    call in the same test observe each other's writes, exactly as two
    ``--backend postgres`` invocations against the same database would."""
    eval_bundle = build_in_memory_evaluation_repository_bundle()
    training_bundle = build_in_memory_training_repository_bundle()
    manifest = make_manifest(seed=seed, scenario_count=300)
    asyncio.run(eval_bundle.dataset_manifests.add(manifest))

    monkeypatch.setattr(
        "scripts._shared.build_in_memory_evaluation_repository_bundle", lambda: eval_bundle
    )
    monkeypatch.setattr(
        "scripts._shared.build_in_memory_training_repository_bundle", lambda: training_bundle
    )
    monkeypatch.setattr(
        "scripts.evaluate_model.build_in_memory_evaluation_repository_bundle", lambda: eval_bundle
    )
    monkeypatch.setattr(
        "scripts.evaluate_model.build_in_memory_training_repository_bundle", lambda: training_bundle
    )
    return eval_bundle, training_bundle, manifest.dataset_id


def test_train_model_creates_a_registered_durable_artifact(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    _eval_bundle, _training_bundle, dataset_id = _seed_shared_bundles_for_cli(monkeypatch, seed=301)

    train_model.main(
        [
            "--dataset-id",
            str(dataset_id),
            "--algorithm-id",
            "logistic_regression",
            "--config-version",
            DEFAULT_TRAINING_CONFIG.version,
        ]
    )

    body = json.loads(capsys.readouterr().out)
    assert body["algorithm_id"] == "logistic_regression"
    artifact_path = tmp_path / body["training_run_id"] / "model.json"
    assert artifact_path.is_file()
    assert artifact_path.read_bytes()  # non-empty, real bytes on disk


def test_train_then_evaluate_full_durable_flow(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """``train_model.py`` writes a durable artifact; a SEPARATE
    ``evaluate_model.py`` invocation reloads it through
    ``TrustedArtifactLoader`` and completes a real benchmark run --
    proving the durable artifact survives being read back by an
    independently-constructed store instance."""
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    _eval_bundle, _training_bundle, dataset_id = _seed_shared_bundles_for_cli(monkeypatch, seed=302)

    train_model.main(
        [
            "--dataset-id",
            str(dataset_id),
            "--algorithm-id",
            "logistic_regression",
            "--config-version",
            DEFAULT_TRAINING_CONFIG.version,
        ]
    )
    train_body = json.loads(capsys.readouterr().out)
    model_id = train_body["model_id"]

    evaluate_model.main(["--model-id", model_id])
    evaluate_body = json.loads(capsys.readouterr().out)

    assert evaluate_body["status"] == "completed"
    assert evaluate_body["model_id"] == model_id

    get_model_manifest.main(["--model-id", model_id])
    manifest_body = json.loads(capsys.readouterr().out)
    assert manifest_body["lifecycle"]["current_status"] == ModelLifecycleState.EVALUATED.value


def test_train_model_rejects_algorithm_id_config_version_mismatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Only one algorithm/config pairing is registered today, so this
    proves the cross-check mechanism itself works by monkeypatching
    ``resolve_training_config`` to return a config claiming a different
    ``algorithm_id`` than the (argparse-``choices``-valid) CLI flag."""
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    _seed_shared_bundles_for_cli(monkeypatch, seed=303)

    class _FakeAlgorithmId:
        value = "not_logistic_regression"

    class _FakeConfig:
        algorithm_id = _FakeAlgorithmId()

    monkeypatch.setattr(train_model, "resolve_training_config", lambda _version: _FakeConfig())

    with pytest.raises(SystemExit) as exc_info:
        train_model.main(
            [
                "--dataset-id",
                str(uuid4()),
                "--algorithm-id",
                "logistic_regression",
                "--config-version",
                "irrelevant",
            ]
        )

    assert exc_info.value.code == 1
    body = json.loads(capsys.readouterr().err)
    assert body["error"] == "unsupported_algorithm"
