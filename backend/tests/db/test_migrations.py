"""Alembic migration upgrade/downgrade regression test (Phase 3B; ADR-0009).

Makes the prior manual smoke test (upgrade head, downgrade base, upgrade
head again against real Postgres, confirmed in an earlier bounded task) a
real automated regression: a completely empty, freshly-created database
upgrades cleanly to Alembic head, and downgrading back to ``base`` leaves
no application tables behind. Deliberately does not use the
``migrated_database`` fixture (which already migrates) -- this is the one
place proving the migration step itself, starting from a genuinely empty
database, works end to end.
"""

import json
import logging
from urllib.parse import urlsplit

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from app.observability.logging import DynamicStreamHandler, configure_logging, get_logger, log_event
from tests.conftest import (
    alembic_config,
    build_test_database_url,
    create_test_database,
    drop_test_database,
    run_alembic_command,
)

_ALLOWED_FIELDS = {"timestamp", "level", "logger", "event", "component"}
_PRESERVATION_EVENT = "alembic.logger.preservation.check"


class _RecordingHandler(logging.Handler):
    """A temporary root-logger handler that keeps every record it receives
    -- standing in for pytest's ``caplog`` handler, which Alembic's
    ``fileConfig()`` removes from the root logger along with every other
    root handler."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


async def test_empty_database_upgrades_to_head_and_downgrades_cleanly(
    postgres_admin_url: str,
) -> None:
    db_name = await create_test_database(postgres_admin_url)
    db_url = build_test_database_url(postgres_admin_url, db_name)
    try:
        await run_alembic_command(db_url, lambda cfg: command.upgrade(cfg, "head"))

        expected_head = ScriptDirectory.from_config(alembic_config()).get_current_head()
        assert expected_head is not None

        engine = create_async_engine(db_url)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(text("SELECT version_num FROM alembic_version"))
                assert result.scalar_one() == expected_head
        finally:
            await engine.dispose()

        await run_alembic_command(db_url, lambda cfg: command.downgrade(cfg, "base"))

        engine = create_async_engine(db_url)
        try:
            async with engine.connect() as connection:
                remaining_tables = (
                    await connection.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema = 'public'"
                        )
                    )
                ).scalars().all()
                # `alembic_version` itself is the only table a full downgrade
                # to `base` is expected to leave behind.
                assert set(remaining_tables) == {"alembic_version"}
        finally:
            await engine.dispose()
    finally:
        await drop_test_database(postgres_admin_url, db_name)


async def test_in_process_migrations_preserve_existing_application_loggers(
    postgres_admin_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression: ``backend/alembic/env.py``'s ``fileConfig()`` call must
    not disable application loggers that already exist when a migration
    runs in-process. Python's default ``disable_existing_loggers=True``
    silently disabled ``app``/``app.api`` (created before the migration)
    while ``app.cli`` (created after) stayed enabled -- an order-dependent
    loss of structured operational logs.

    Never asserts on the plain-text line Alembic's own root console handler
    also echoes for the emitted event inside this pytest process: that echo
    is a separate, known residual, not this regression's subject, so only
    lines that parse as JSON are inspected below.
    """
    configure_logging(level="INFO")
    loggers = {"app": logging.getLogger("app"), "app.api": get_logger("api")}
    for logger in loggers.values():
        assert logger.disabled is False
    assert (
        len([h for h in loggers["app"].handlers if isinstance(h, DynamicStreamHandler)]) == 1
    )
    levels_before = {name: logger.level for name, logger in loggers.items()}
    propagate_before = {name: logger.propagate for name, logger in loggers.items()}
    handlers_before = {name: list(logger.handlers) for name, logger in loggers.items()}
    formatters_before = {
        name: [handler.formatter for handler in logger.handlers]
        for name, logger in loggers.items()
    }

    root_logger = logging.getLogger()
    root_handlers_before = list(root_logger.handlers)
    root_level_before = root_logger.level
    recorder = _RecordingHandler()

    db_name = await create_test_database(postgres_admin_url)
    db_url = build_test_database_url(postgres_admin_url, db_name)
    try:
        await run_alembic_command(db_url, lambda cfg: command.upgrade(cfg, "head"))
        await run_alembic_command(db_url, lambda cfg: command.downgrade(cfg, "base"))
        migration_output = capsys.readouterr()

        for name, logger in loggers.items():
            assert logger.disabled is False, f"{name!r} was disabled by Alembic's fileConfig()"
            assert logger.level == levels_before[name]
            assert logger.propagate is propagate_before[name]
            # Identity, not equality: the very same handler/formatter objects.
            assert len(logger.handlers) == len(handlers_before[name])
            for handler, original, formatter in zip(
                logger.handlers, handlers_before[name], formatters_before[name], strict=True
            ):
                assert handler is original
                assert handler.formatter is formatter

        # Two fileConfig() runs (upgrade, downgrade) replaced the root
        # logger's handlers rather than accumulating them.
        assert len(root_logger.handlers) == 1
        assert root_logger.handlers[0] not in root_handlers_before
        assert logging.getLogger("sqlalchemy.engine").level == logging.WARNING

        root_logger.addHandler(recorder)
        log_event(loggers["app.api"], _PRESERVATION_EVENT, component="api")
        emission_output = capsys.readouterr()
    finally:
        # Test hygiene only: fileConfig() bound its root console handler to
        # this test's capsys stream, which pytest closes after this test.
        # Restore the root logger so no later test inherits that handler.
        root_logger.handlers[:] = root_handlers_before
        root_logger.setLevel(root_level_before)
        await drop_test_database(postgres_admin_url, db_name)

    api_records = [record for record in recorder.records if record.name == "app.api"]
    assert len(api_records) == 1
    assert api_records[0].getMessage() == _PRESERVATION_EVENT

    structured_records = []
    for line in emission_output.err.splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("event") == _PRESERVATION_EVENT:
            structured_records.append(payload)
    assert len(structured_records) == 1
    assert set(structured_records[0]) == _ALLOWED_FIELDS
    assert structured_records[0]["logger"] == "app.api"
    assert structured_records[0]["component"] == "api"

    # This run's real ephemeral credential authority (user:password@host:port).
    db_url_parts = urlsplit(db_url)
    assert db_url_parts.username and db_url_parts.password
    credential_authority = db_url_parts.netloc
    for captured in (migration_output, emission_output):
        assert credential_authority not in captured.out
        assert credential_authority not in captured.err
