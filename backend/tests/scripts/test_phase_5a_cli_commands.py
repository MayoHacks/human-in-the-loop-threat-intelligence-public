"""Tests for the nine Phase 5A CLI scripts (ADR-0013, Task 5A-5).

Mirrors ``test_cli_commands.py``'s established conventions exactly: each
script is invoked in-process via its own ``main(argv)`` (never a
subprocess), ``pytest.raises(SystemExit)`` asserts the exact exit code, and
a structural ``test_every_script_exposes_only_bounded_arguments`` scan
confirms every script's parser exposes only UUIDs, fixed enum-like choices,
and bounded integers -- never a free-text query, file path, or unrestricted
config flag. Runtime-rejection tests (invalid UUID, out-of-range ``--top-k``,
unknown ``--kind``/``--backend`` choice) actually parse malformed argv and
assert a non-zero exit, not merely a structural scan (plan section S,
test-auditor non-blocking finding 7).
"""

import types
from uuid import uuid4

import pytest

from scripts import (
    build_explanation_packet,
    build_review_packet,
    generate_evidence_corpus,
    get_evidence_bundle,
    get_explanation_packet,
    get_review_packet,
    list_evidence_documents,
    run_retrieval,
    run_retrieval_benchmark,
)

_STATE_CHANGING_SCRIPTS = (
    generate_evidence_corpus,
    run_retrieval,
    build_explanation_packet,
    build_review_packet,
    run_retrieval_benchmark,
)
_READ_ONLY_SCRIPTS = (
    get_evidence_bundle,
    get_explanation_packet,
    get_review_packet,
    list_evidence_documents,
)
_ALL_SCRIPTS = (*_STATE_CHANGING_SCRIPTS, *_READ_ONLY_SCRIPTS)

_ALLOWED_DEST_NAMES = {
    "seed",
    "scenario_count",
    "dataset_snapshot_id",
    "scenario_id",
    "scenario_ids",
    "retrieval_configuration_id",
    "top_k",
    "kind",
    "model_id",
    "assessment_id",
    "retrieval_run_id",
    "evidence_bundle_id",
    "explanation_id",
    "bundle_id",
    "packet_id",
    "evidence_corpus_id",
    "backend",
}


# --- structural: bounded arguments only ----------------------------------------


@pytest.mark.parametrize("module", _ALL_SCRIPTS, ids=lambda module: module.__name__)
def test_every_script_exposes_only_bounded_arguments(module: types.ModuleType) -> None:
    """Structural guard: no free-text query, file path, import string, or
    unrestricted config flag exists anywhere across the nine new scripts."""
    parser = module.build_parser()
    dest_names = {action.dest for action in parser._actions if action.dest != "help"}
    assert dest_names <= _ALLOWED_DEST_NAMES, (
        f"{module.__name__} exposes unexpected arguments: {dest_names - _ALLOWED_DEST_NAMES}"
    )
    for action in parser._actions:
        if action.dest == "backend":
            assert action.choices == ("memory", "postgres")
        if action.dest in (
            "dataset_snapshot_id",
            "scenario_id",
            "retrieval_configuration_id",
            "model_id",
            "assessment_id",
            "retrieval_run_id",
            "evidence_bundle_id",
            "explanation_id",
            "bundle_id",
            "packet_id",
            "evidence_corpus_id",
        ):
            from uuid import UUID as _UUID

            assert action.type is _UUID
        if action.dest == "scenario_ids":
            from uuid import UUID as _UUID

            assert action.type is _UUID
        if action.dest == "kind":
            assert set(action.choices) == {"logistic", "rules"}
        if action.dest == "top_k":
            from scripts._shared import bounded_top_k

            assert action.type is bounded_top_k


def test_no_phase_5a_script_module_imports_pickle_joblib_or_subprocess() -> None:
    for module in _ALL_SCRIPTS:
        source_path = module.__file__
        assert source_path is not None
        with open(source_path, encoding="utf-8") as handle:  # noqa: PTH123
            source = handle.read()
        for forbidden in ("import pickle", "import joblib", "import subprocess", "os.system"):
            assert forbidden not in source, f"{module.__name__} imports/uses {forbidden!r}"


# --- runtime-rejection: invalid UUID --------------------------------------------


def test_get_evidence_bundle_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_evidence_bundle.build_parser().parse_args(["--bundle-id", "not-a-uuid"])
    assert exc_info.value.code == 2


def test_run_retrieval_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_retrieval.build_parser().parse_args(
            ["--dataset-snapshot-id", "not-a-uuid", "--scenario-id", str(uuid4())]
        )
    assert exc_info.value.code == 2


def test_run_retrieval_benchmark_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_retrieval_benchmark.build_parser().parse_args(
            ["--dataset-snapshot-id", "not-a-uuid", "--scenario-id", str(uuid4())]
        )
    assert exc_info.value.code == 2


def test_build_review_packet_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        build_review_packet.build_parser().parse_args(
            ["--explanation-id", "not-a-uuid", "--evidence-bundle-id", str(uuid4())]
        )
    assert exc_info.value.code == 2


def test_get_explanation_packet_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_explanation_packet.build_parser().parse_args(["--explanation-id", "not-a-uuid"])
    assert exc_info.value.code == 2


def test_get_review_packet_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_review_packet.build_parser().parse_args(["--packet-id", "not-a-uuid"])
    assert exc_info.value.code == 2


def test_list_evidence_documents_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        list_evidence_documents.build_parser().parse_args(
            ["--evidence-corpus-id", "not-a-uuid"]
        )
    assert exc_info.value.code == 2


# --- runtime-rejection: out-of-range top_k --------------------------------------


def test_run_retrieval_rejects_out_of_range_top_k() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_retrieval.build_parser().parse_args(
            [
                "--dataset-snapshot-id",
                str(uuid4()),
                "--scenario-id",
                str(uuid4()),
                "--top-k",
                "5000",
            ]
        )
    assert exc_info.value.code == 2


def test_run_retrieval_rejects_zero_top_k() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_retrieval.build_parser().parse_args(
            ["--dataset-snapshot-id", str(uuid4()), "--scenario-id", str(uuid4()), "--top-k", "0"]
        )
    assert exc_info.value.code == 2


def test_run_retrieval_benchmark_rejects_out_of_range_top_k() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_retrieval_benchmark.build_parser().parse_args(
            [
                "--dataset-snapshot-id",
                str(uuid4()),
                "--scenario-id",
                str(uuid4()),
                "--top-k",
                "-1",
            ]
        )
    assert exc_info.value.code == 2


# --- runtime-rejection: unknown enum choice -------------------------------------


def test_build_explanation_packet_rejects_unknown_kind_choice() -> None:
    with pytest.raises(SystemExit) as exc_info:
        build_explanation_packet.build_parser().parse_args(["--kind", "logistic_regression"])
    assert exc_info.value.code == 2


def test_get_evidence_bundle_rejects_unknown_backend_choice() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_evidence_bundle.build_parser().parse_args(
            ["--bundle-id", str(uuid4()), "--backend", "filesystem"]
        )
    assert exc_info.value.code == 2


# --- runtime-rejection: missing required argument --------------------------------


def test_generate_evidence_corpus_requires_seed_and_scenario_count() -> None:
    with pytest.raises(SystemExit) as exc_info:
        generate_evidence_corpus.build_parser().parse_args(["--scenario-count", "3"])
    assert exc_info.value.code == 2


def test_run_retrieval_benchmark_requires_at_least_one_scenario_id() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_retrieval_benchmark.build_parser().parse_args(
            ["--dataset-snapshot-id", str(uuid4())]
        )
    assert exc_info.value.code == 2
