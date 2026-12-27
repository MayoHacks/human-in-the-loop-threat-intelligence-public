"""Tests for ``scripts.seed_demo`` (Phase 14 task 14B).

``main`` is called in-process and the tests are plain ``def``: ``main`` calls
``asyncio.run`` itself, which cannot run inside pytest-asyncio's loop (same
convention as ``test_cli_commands.py``). The PostgreSQL test provisions its own
migrated database from the shared Testcontainers instance.
"""

import asyncio
import contextlib
import io
import json
from collections.abc import Awaitable
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine

from app.bootstrap import demo as demo_module
from app.db.models import entities, evidence_items, observed_events
from scripts import seed_demo
from tests.conftest import drop_test_database, provision_test_database


def test_refuses_to_run_without_database_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        seed_demo.main([])

    assert exit_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "configuration_error"
    assert "DATABASE_URL" in error["message"]


@pytest.mark.parametrize("raw", ["0", "51", "-1"])
def test_scenario_count_is_bounded(raw: str) -> None:
    with pytest.raises(SystemExit) as exit_info:
        seed_demo.main(["--scenario-count", raw])

    assert exit_info.value.code == 2


def _count_rows(url: str) -> tuple[int, int, int]:
    async def _query() -> tuple[int, int, int]:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection:
                counts: list[int] = []
                for table in (entities, observed_events, evidence_items):
                    result = await connection.execute(select(func.count()).select_from(table))
                    counts.append(int(result.scalar_one()))
                return counts[0], counts[1], counts[2]
        finally:
            await engine.dispose()

    return asyncio.run(_query())


def _run_main(argv: list[str]) -> tuple[str, str]:
    """Runs ``seed_demo.main`` capturing stdout/stderr without ``capsys``.

    The database is provisioned by Alembic, whose ``fileConfig`` binds a
    logging handler to whatever ``sys.stderr`` is at that moment. Under
    ``capsys`` that stream is closed when the test ends and every later logging
    test then reports a logging error, so this test stays on pytest's
    session-level capture like the other database tests.
    """
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        seed_demo.main(argv)
    return out.getvalue(), err.getvalue()


def test_failure_after_successful_inserts_rolls_everything_back(
    monkeypatch: pytest.MonkeyPatch,
    postgres_admin_url: str,
) -> None:
    """The seed is all-or-nothing: a failure after every insert has succeeded
    (so the transaction holds uncommitted rows) leaves all tables empty."""
    real_seed = demo_module.seed_demo_data

    async def _seed_then_fail(*args: Any, **kwargs: Any) -> Any:
        await real_seed(*args, **kwargs)
        raise RuntimeError("injected failure after the inserts")

    monkeypatch.setattr(seed_demo, "seed_demo_data", _seed_then_fail)
    database = asyncio.run(provision_test_database(postgres_admin_url))
    try:
        monkeypatch.setenv("DATABASE_URL", database.url)

        with pytest.raises(SystemExit) as exit_info:
            _run_main(["--seed", "7", "--scenario-count", "2"])

        assert exit_info.value.code == 1
        assert _count_rows(database.url) == (0, 0, 0)
    finally:
        asyncio.run(drop_test_database(postgres_admin_url, database.name))


def test_seeds_postgres_once_and_a_repeat_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    postgres_admin_url: str,
) -> None:
    def _run(coro: Awaitable[Any]) -> Any:
        return asyncio.run(coro)  # type: ignore[arg-type]

    database = _run(provision_test_database(postgres_admin_url))
    try:
        monkeypatch.setenv("DATABASE_URL", database.url)

        out, _err = _run_main(["--seed", "7", "--scenario-count", "2"])
        summary = json.loads(out)

        assert summary["backend"] == "postgres"
        assert summary["seed"] == 7
        assert summary["scenario_count"] == 2
        seeded = _count_rows(database.url)
        assert seeded == (
            summary["entity_count"],
            summary["observed_event_count"],
            summary["evidence_count"],
        )
        assert min(seeded) > 0

        # Only source data: nothing the human-review workflow owns exists.
        # A repeat run with the same seed fails and rolls back atomically.
        with pytest.raises(SystemExit) as exit_info:
            _run_main(["--seed", "7", "--scenario-count", "2"])
        assert exit_info.value.code == 1
        assert _count_rows(database.url) == seeded
    finally:
        _run(drop_test_database(postgres_admin_url, database.name))
