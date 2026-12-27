"""Behavioral tests for Phase 12 Task 12B structured logging (ADR-0019).

Every test that needs a record observed by ``caplog`` first calls
``configure_logging(level=...)`` with an explicit level -- this project's
``pyproject.toml`` sets no ``log_level`` ini option, so pytest's ``caplog``
handler itself imposes no level floor of its own; whether a record is
captured is governed entirely by the ``"app"`` logger's own effective
level, which only ``configure_logging()`` (this module's own subject under
test) controls.
"""

import json
import logging
import uuid
from datetime import datetime, timedelta

import pytest

from app.config import get_log_level
from app.observability.context import (
    _reset_correlation_id,
    _set_correlation_id,
    get_correlation_id,
)
from app.observability.logging import (
    DynamicStreamHandler,
    JsonFormatter,
    configure_logging,
    get_logger,
    log_event,
)


def test_configure_logging_is_idempotent_and_does_not_duplicate_handlers_or_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(level="INFO")
    configure_logging(level="INFO")
    configure_logging(level="INFO")

    handlers = [
        handler
        for handler in logging.getLogger("app").handlers
        if isinstance(handler, DynamicStreamHandler)
    ]
    assert len(handlers) == 1

    logger = get_logger("idempotency-check")
    log_event(logger, "idempotency.check", component="test")

    captured = capsys.readouterr()
    matching_lines = [line for line in captured.err.splitlines() if "idempotency.check" in line]
    assert len(matching_lines) == 1


def test_log_event_record_formats_as_json_with_exactly_five_allowed_keys(
    caplog: pytest.LogCaptureFixture,
) -> None:
    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("format-test")

    log_event(logger, "format.check", component="test-component")

    assert len(caplog.records) == 1
    record = caplog.records[0]
    formatted = JsonFormatter().format(record)
    payload = json.loads(formatted)

    assert set(payload) == {"timestamp", "level", "logger", "event", "component"}
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.format-test"
    assert payload["event"] == "format.check"
    assert payload["component"] == "test-component"
    assert "correlation_id" not in payload


def test_timestamp_is_iso8601_and_utc(caplog: pytest.LogCaptureFixture) -> None:
    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("timestamp-test")

    log_event(logger, "timestamp.check", component="test")

    record = caplog.records[-1]
    payload = json.loads(JsonFormatter().format(record))
    parsed = datetime.fromisoformat(payload["timestamp"])
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() == timedelta(0)


def test_log_level_warning_suppresses_info_and_allows_warning_through(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    configure_logging()
    caplog.clear()
    logger = get_logger("level-test")

    # Proven directly at the source, independent of any capture-fixture
    # threshold: the "app" logger's own effective level suppresses INFO.
    assert not logger.isEnabledFor(logging.INFO)
    assert logger.isEnabledFor(logging.WARNING)

    log_event(logger, "level.info.should.be.suppressed", component="test", level=logging.INFO)
    log_event(logger, "level.warning.should.pass", component="test", level=logging.WARNING)

    messages = [record.message for record in caplog.records if record.name == "app.level-test"]
    assert "level.info.should.be.suppressed" not in messages
    assert "level.warning.should.pass" in messages

    # Restore a known-good level so later tests in this process are not
    # affected by this test's process-wide logger-level mutation.
    configure_logging(level="INFO")


def test_invalid_log_level_raises_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "NOT_A_REAL_LEVEL")

    with pytest.raises(RuntimeError):
        get_log_level()

    with pytest.raises(RuntimeError):
        configure_logging()


def test_unexpected_extra_attribute_never_appears_in_formatted_output(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Proves the formatter uses a fixed allowlist, not a ``vars(record)``
    dump: an arbitrary, unexpected ``extra`` attribute must never surface."""
    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("allowlist-test")

    logger.info(
        "allowlist.check",
        extra={"component": "test", "unexpected_field": "SHOULD_NOT_APPEAR"},
    )

    record = caplog.records[-1]
    payload = json.loads(JsonFormatter().format(record))
    assert set(payload) == {"timestamp", "level", "logger", "event", "component"}
    assert "unexpected_field" not in payload
    assert "SHOULD_NOT_APPEAR" not in json.dumps(payload)


def test_log_event_with_explicit_tool_call_id_none_omits_the_field(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Phase 13 Task 13B (ADR-0020 D14): an explicit ``tool_call_id=None``
    (not merely omitting the keyword) must still produce the original
    five-key shape -- proving the field's absence is governed by the value,
    not merely by whether the caller typed the keyword at all."""
    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("tool-call-id-none-test")

    log_event(logger, "tool_call_id.none.check", component="test", tool_call_id=None)

    record = caplog.records[-1]
    payload = json.loads(JsonFormatter().format(record))
    assert set(payload) == {"timestamp", "level", "logger", "event", "component"}
    assert "tool_call_id" not in payload


def test_log_event_with_explicit_uuid_tool_call_id_appears_as_top_level_string_field(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Phase 13 Task 13B (ADR-0020 D14): a supplied ``tool_call_id`` becomes
    exactly one additional top-level structured key, as its canonical UUID
    string form -- the event/component/timestamp/level/logger keys are
    unaffected, and no ``correlation_id`` key appears absent an active HTTP
    request context."""
    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("tool-call-id-test")
    generated = uuid.uuid4()

    log_event(logger, "mcp.tool.completed", component="mcp", tool_call_id=generated)

    record = caplog.records[-1]
    payload = json.loads(JsonFormatter().format(record))
    assert set(payload) == {"timestamp", "level", "logger", "event", "component", "tool_call_id"}
    assert payload["tool_call_id"] == str(generated)
    assert payload["event"] == "mcp.tool.completed"
    assert payload["component"] == "mcp"


def test_tool_call_id_and_correlation_id_are_independent_and_can_coexist(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Proves the two conditional fields are genuinely independent, not
    merely documented as such: an active HTTP correlation context plus an
    explicit ``tool_call_id`` both appear simultaneously, each sourced from
    its own mechanism (``context.get_correlation_id()`` vs. the record's
    ``extra`` attribute)."""
    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("tool-call-id-and-correlation-test")
    generated = uuid.uuid4()

    token = _set_correlation_id("coexistence-check")
    try:
        log_event(logger, "coexistence.check", component="test", tool_call_id=generated)
        record = caplog.records[-1]
        # JsonFormatter reads correlation_id live from the ContextVar at
        # format time, not from the LogRecord -- it must be formatted here,
        # before the context is reset below.
        payload = json.loads(JsonFormatter().format(record))
    finally:
        _reset_correlation_id(token)

    assert payload["correlation_id"] == "coexistence-check"
    assert payload["tool_call_id"] == str(generated)


def test_correlation_id_is_absent_when_no_request_context_is_active(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Phase 12 Task 12C (ADR-0019 D4): outside any HTTP request context --
    the normal case for every other test in this file, and for CLI/lifespan
    execution -- ``get_correlation_id()`` returns ``None``, so a formatted
    record has exactly the five original keys and ``correlation_id`` is
    absent entirely, never ``null``."""
    assert get_correlation_id() is None

    configure_logging(level="INFO")
    caplog.clear()
    logger = get_logger("no-context-test")

    log_event(logger, "no.context.check", component="test")

    record = caplog.records[-1]
    payload = json.loads(JsonFormatter().format(record))
    assert set(payload) == {"timestamp", "level", "logger", "event", "component"}
    assert "correlation_id" not in payload


def test_api_and_cli_component_loggers_propagate_to_root_and_are_observed_by_caplog(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Proves records reach ``caplog`` (attached to the root logger) --
    i.e. that ``configure_logging()`` never sets ``propagate = False``."""
    configure_logging(level="INFO")
    caplog.clear()

    log_event(get_logger("api"), "api.propagation.check", component="api")
    log_event(get_logger("cli"), "cli.propagation.check", component="cli")

    observed_names = {record.name for record in caplog.records}
    assert "app.api" in observed_names
    assert "app.cli" in observed_names
