"""Tests for Phase 12 Task 12B structured logging wiring in
``scripts._shared.run()`` (ADR-0019): exactly one ``cli.completed`` event on
a successful invocation, and zero on any failure path -- proven by
``try``/``except``/``else`` semantics, not a flag or a conditional.

A new, small, dedicated file rather than an extension of
``test_cli_commands.py``: that file's own conventions/monkeypatches are
specific to the Phase 4B training/model-governance scripts it covers, while
this behavior belongs to ``_shared.run()`` itself and is exercised here
with a minimal, self-contained coroutine -- no training-bundle seeding
required.
"""

import json

import pytest

from app.observability.logging import configure_logging
from app.repositories.errors import RecordNotFoundError
from scripts import list_model_manifests
from scripts._shared import run


def test_successful_invocation_emits_exactly_one_cli_completed_record(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(level="INFO")
    caplog.clear()

    async def _succeeds() -> None:
        return None

    run(_succeeds)

    completed_records = [record for record in caplog.records if record.message == "cli.completed"]
    assert len(completed_records) == 1
    assert completed_records[0].component == "cli"  # type: ignore[attr-defined]

    # Only stdout's contract is pinned here: this coroutine never calls
    # ``print_json``/``print_json_object``, so stdout must stay empty. The
    # "cli.completed" record is deliberately written to stderr by this
    # module's own structured-logging handler (see ``JsonFormatter``); its
    # *content* is asserted above via ``caplog``, not via stdout/stderr
    # byte-equality.
    captured = capsys.readouterr()
    assert captured.out == ""


def test_failing_invocation_emits_zero_cli_completed_records(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(level="INFO")
    caplog.clear()

    async def _fails() -> None:
        raise RecordNotFoundError("no such record")

    with pytest.raises(SystemExit) as exc_info:
        run(_fails)
    assert exc_info.value.code == 1

    assert not any(record.message == "cli.completed" for record in caplog.records)

    captured = capsys.readouterr()
    assert captured.out == ""
    error_body = json.loads(captured.err)
    assert error_body == {"error": "record_not_found", "message": "no such record"}


def test_invalid_log_level_has_fixed_non_leaking_startup_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = "SYNTHETIC_INVALID_LOG_LEVEL_VALUE"
    monkeypatch.setenv("LOG_LEVEL", sentinel)
    monkeypatch.delenv("REPOSITORY_BACKEND", raising=False)
    caplog.clear()

    async def _succeeds() -> None:
        return None

    with pytest.raises(SystemExit) as exc_info:
        run(_succeeds)

    assert exc_info.value.code == 1
    assert not any(record.message == "cli.completed" for record in caplog.records)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert sentinel not in captured.err
    assert sentinel not in caplog.text
    assert json.loads(captured.err) == {
        "error": "configuration_error",
        "message": "Invalid LOG_LEVEL; must be one of CRITICAL, DEBUG, ERROR, INFO, WARNING.",
    }


def test_unexpected_startup_exception_has_fixed_non_leaking_internal_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = "SYNTHETIC_UNEXPECTED_STARTUP_EXCEPTION"
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    caplog.clear()

    def _raises_unexpected_exception() -> None:
        raise ValueError(sentinel)

    monkeypatch.setattr("scripts._shared.configure_logging", _raises_unexpected_exception)

    async def _succeeds() -> None:
        return None

    with pytest.raises(SystemExit) as exc_info:
        run(_succeeds)

    assert exc_info.value.code == 1
    assert sentinel not in str(exc_info.value)
    assert not any(record.message == "cli.completed" for record in caplog.records)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Traceback" not in captured.err
    assert sentinel not in captured.err
    assert sentinel not in caplog.text
    assert json.loads(captured.err) == {
        "error": "internal_error",
        "message": "An internal error occurred while running this command.",
    }


def test_explicit_memory_cli_ignores_unrelated_invalid_repository_backend(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = "SYNTHETIC_INVALID_REPOSITORY_BACKEND_VALUE"
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.setenv("REPOSITORY_BACKEND", sentinel)
    caplog.clear()

    list_model_manifests.main(["--backend", "memory"])

    completed_records = [record for record in caplog.records if record.message == "cli.completed"]
    assert len(completed_records) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == []
    assert sentinel not in captured.err
    assert sentinel not in caplog.text
