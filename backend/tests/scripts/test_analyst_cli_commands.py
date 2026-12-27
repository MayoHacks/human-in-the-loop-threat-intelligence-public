"""Tests for the four Phase 6 Task 6E analyst CLI scripts (ADR-0014).

Mirrors ``test_phase_5a_cli_commands.py``'s established conventions exactly:
each script is invoked in-process via its own ``main(argv)`` (never a
subprocess), ``pytest.raises(SystemExit)`` asserts the exact exit code, and a
structural ``test_every_script_exposes_only_bounded_arguments`` scan confirms
every script's parser exposes only UUIDs and the fixed ``--backend`` choice
-- never a free-text query, file path, or unrestricted config flag (no
injection surface).
"""

import types
from uuid import uuid4

import pytest

from scripts import (
    generate_analyst_narrative,
    get_analyst_output,
    get_review_packet,
    get_verification_result,
    list_generation_attempts,
)

_ALL_SCRIPTS = (
    generate_analyst_narrative,
    get_analyst_output,
    get_verification_result,
    list_generation_attempts,
)

_ALLOWED_DEST_NAMES = {
    "packet_id",
    "output_id",
    "verification_id",
    "backend",
}


# --- structural: bounded arguments only ----------------------------------------


@pytest.mark.parametrize("module", _ALL_SCRIPTS, ids=lambda module: module.__name__)
def test_every_script_exposes_only_bounded_arguments(module: types.ModuleType) -> None:
    """Structural guard: no free-text query, file path, import string, or
    unrestricted config flag exists anywhere across the four new scripts."""
    parser = module.build_parser()
    dest_names = {action.dest for action in parser._actions if action.dest != "help"}
    assert dest_names <= _ALLOWED_DEST_NAMES, (
        f"{module.__name__} exposes unexpected arguments: {dest_names - _ALLOWED_DEST_NAMES}"
    )
    for action in parser._actions:
        if action.dest == "backend":
            assert action.choices == ("memory", "postgres")
        if action.dest in ("packet_id", "output_id", "verification_id"):
            from uuid import UUID as _UUID

            assert action.type is _UUID


def test_no_analyst_script_module_imports_pickle_joblib_or_subprocess() -> None:
    for module in _ALL_SCRIPTS:
        source_path = module.__file__
        assert source_path is not None
        with open(source_path, encoding="utf-8") as handle:  # noqa: PTH123
            source = handle.read()
        for forbidden in ("import pickle", "import joblib", "import subprocess", "os.system"):
            assert forbidden not in source, f"{module.__name__} imports/uses {forbidden!r}"


# --- runtime-rejection: invalid UUID --------------------------------------------


def test_generate_analyst_narrative_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        generate_analyst_narrative.build_parser().parse_args(["--packet-id", "not-a-uuid"])
    assert exc_info.value.code == 2


def test_get_analyst_output_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_analyst_output.build_parser().parse_args(["--output-id", "not-a-uuid"])
    assert exc_info.value.code == 2


def test_get_verification_result_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_verification_result.build_parser().parse_args(["--verification-id", "not-a-uuid"])
    assert exc_info.value.code == 2


def test_list_generation_attempts_rejects_invalid_uuid_string() -> None:
    with pytest.raises(SystemExit) as exc_info:
        list_generation_attempts.build_parser().parse_args(["--packet-id", "not-a-uuid"])
    assert exc_info.value.code == 2


# --- runtime-rejection: unknown backend choice / missing required argument ------


def test_generate_analyst_narrative_rejects_unknown_backend_choice() -> None:
    with pytest.raises(SystemExit) as exc_info:
        generate_analyst_narrative.build_parser().parse_args(
            ["--packet-id", str(uuid4()), "--backend", "filesystem"]
        )
    assert exc_info.value.code == 2


def test_generate_analyst_narrative_requires_packet_id() -> None:
    with pytest.raises(SystemExit) as exc_info:
        generate_analyst_narrative.build_parser().parse_args([])
    assert exc_info.value.code == 2


def test_get_analyst_output_requires_output_id() -> None:
    with pytest.raises(SystemExit) as exc_info:
        get_analyst_output.build_parser().parse_args([])
    assert exc_info.value.code == 2


# --- widened get_review_packet.py: still bounded --------------------------------


def test_get_review_packet_still_exposes_only_bounded_arguments() -> None:
    parser = get_review_packet.build_parser()
    dest_names = {action.dest for action in parser._actions if action.dest != "help"}
    assert dest_names <= {"packet_id", "backend"}
