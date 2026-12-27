"""Repo-wide PostgreSQL test infrastructure (Phase 3B; ADR-0009).

Starts exactly one ephemeral ``postgres:17`` Testcontainer for the whole
pytest session (never one per test) and exposes the primitives both
``backend/tests/contract/conftest.py`` (the ``postgres`` bundle-factory
parametrization) and ``backend/tests/db/`` (Postgres-only tests the
in-memory adapter structurally cannot exercise) use to provision, migrate,
and tear down their own uniquely-named per-test databases.

Every per-test database is migrated to Alembic head *programmatically*
(``alembic.command.upgrade``/``downgrade`` against ``app.db.models``'s
metadata via ``backend/alembic/env.py``) -- never ``Base.metadata.create_all``
or any other shortcut -- so these tests exercise the exact same migrations
that provision the dev and manual test-db Compose services.

Skips the whole session cleanly (a clear ``pytest.skip``, not an error) if
Docker is unreachable.
"""

import asyncio
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.postgres import PostgresContainer

from alembic import command as alembic_command
from app.api import local_host

_POSTGRES_IMAGE = "postgres:17"
_DB_NAME_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")


@pytest.fixture(autouse=True)
def _allow_test_client_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The in-process clients use placeholder host names; the running application allows none."""
    monkeypatch.setattr(local_host, "also_allowed", frozenset({"testserver", "test"}))


@dataclass(frozen=True)
class ProvisionedDatabase:
    """One uniquely-named database, already migrated to Alembic head.

    ``url`` is a ``postgresql+asyncpg://`` connection string pointed at
    this specific database -- never the admin/maintenance database.
    """

    name: str
    url: str


def _validate_database_identifier(name: str) -> None:
    """Defensively re-validates a database name before it is ever
    formatted into a ``CREATE DATABASE``/``DROP DATABASE`` statement.

    ``name`` is always server-generated (``f"itest_{uuid4().hex}"``), never
    derived from external/untrusted input -- this assertion is
    defense-in-depth, not a response to an expected untrusted-input path.
    """
    assert _DB_NAME_PATTERN.match(name), (
        f"Refusing to use {name!r} as a database identifier -- it does not "
        f"match {_DB_NAME_PATTERN.pattern!r}."
    )


def _generate_database_name() -> str:
    name = f"itest_{uuid4().hex}"
    _validate_database_identifier(name)
    return name


def build_test_database_url(admin_url: str, db_name: str) -> str:
    """Builds a ``postgresql+asyncpg://`` URL for ``db_name`` on the same
    server/credentials as ``admin_url``, whose own database name component
    is replaced with ``db_name``."""
    _validate_database_identifier(db_name)
    base, _, _ = admin_url.rpartition("/")
    return f"{base}/{db_name}"


def alembic_config() -> Config:
    """Builds an Alembic ``Config`` pointed at this repo's ``alembic.ini``.

    Never mutates ``alembic.ini`` itself -- the real ``DATABASE_URL`` is
    read by ``backend/alembic/env.py`` from the process environment at
    command time (see ``run_alembic_command``).
    """
    ini_path = Path(__file__).resolve().parent.parent / "alembic.ini"
    return Config(str(ini_path))


async def run_alembic_command(database_url: str, command_fn: Callable[[Config], None]) -> None:
    """Runs one Alembic command function (e.g. ``lambda cfg:
    alembic.command.upgrade(cfg, "head")``) against ``database_url``.

    ``backend/alembic/env.py`` calls ``asyncio.run(...)`` internally, which
    cannot be invoked from within an already-running event loop. Since this
    whole suite runs under pytest-asyncio, every Alembic command must run
    in a worker thread via ``asyncio.to_thread`` rather than being awaited
    directly.

    ``DATABASE_URL`` is temporarily set to ``database_url`` for the
    duration of the call and always restored to whatever it was before,
    even if ``command_fn`` raises. This is the only place any helper in
    this module ever *writes* to ``DATABASE_URL``; nothing here ever reads
    an ambient value to decide where to connect.
    """
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        cfg = alembic_config()
        await asyncio.to_thread(command_fn, cfg)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


async def migrate_database_to_head(database_url: str) -> None:
    """Runs ``alembic.command.upgrade(cfg, "head")`` against ``database_url``."""
    await run_alembic_command(database_url, lambda cfg: alembic_command.upgrade(cfg, "head"))


async def create_test_database(admin_url: str) -> str:
    """Creates one uniquely-named, empty database (no migrations run) over
    an autocommit admin connection and returns its name.

    ``CREATE DATABASE`` cannot run inside a transaction, hence the
    ``AUTOCOMMIT`` isolation level on this connection.
    """
    db_name = _generate_database_name()
    admin_engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{db_name}"'))
    finally:
        await admin_engine.dispose()
    return db_name


async def provision_test_database(admin_url: str) -> ProvisionedDatabase:
    """Creates one uniquely-named database and migrates it to Alembic head.

    The combined helper both ``backend/tests/contract/conftest.py`` (the
    ``postgres`` bundle-factory pool) and ``backend/tests/db/conftest.py``
    (one database per test) use to provision a ready-to-use database.

    If migration fails, the just-created database is dropped (via
    ``drop_test_database``) before the original exception is re-raised --
    otherwise it would never be returned to either caller and would sit
    orphaned on the shared Testcontainers instance for the rest of the
    pytest session.
    """
    db_name = await create_test_database(admin_url)
    db_url = build_test_database_url(admin_url, db_name)
    try:
        await migrate_database_to_head(db_url)
    except Exception:
        await drop_test_database(admin_url, db_name)
        raise
    return ProvisionedDatabase(name=db_name, url=db_url)


async def drop_test_database(admin_url: str, db_name: str) -> None:
    """Terminates any remaining backends on ``db_name`` and drops it, over
    an autocommit admin connection.

    Uses ``DROP DATABASE IF EXISTS`` so this is safe to call even for a
    database that was only partially provisioned; callers must run this in
    a ``finally`` block so it executes even when the test that provisioned
    the database failed.
    """
    _validate_database_identifier(db_name)
    admin_engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with admin_engine.connect() as connection:
            await connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :name AND pid <> pg_backend_pid()"
                ),
                {"name": db_name},
            )
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        await admin_engine.dispose()


def _assert_ambient_database_url_is_safe(admin_url: str) -> None:
    """Guards against the automated suite ever accidentally pointing at a
    developer's real dev-Compose database.

    These tests never *read* an ambient ``DATABASE_URL`` to decide where to
    connect -- they only ever use ``admin_url`` (derived from the
    Testcontainers container) -- but if one happens to already be set in
    the ambient environment, its host:port must not coincide with the
    Testcontainers admin connection's host:port.
    """
    ambient = os.environ.get("DATABASE_URL")
    if ambient is None:
        return
    ambient_parts = urlsplit(ambient)
    admin_parts = urlsplit(admin_url)
    assert (ambient_parts.hostname, ambient_parts.port) != (
        admin_parts.hostname,
        admin_parts.port,
    ), (
        "Ambient DATABASE_URL "
        f"({ambient_parts.hostname}:{ambient_parts.port}) matches the "
        "Testcontainers-managed postgres:17 instance's host:port for this "
        "test session. Refusing to proceed -- the automated suite must "
        "never risk operating against a real development database. Unset "
        "DATABASE_URL before running the test suite."
    )


@pytest.fixture(scope="session")
def _postgres_container() -> Iterator[PostgresContainer]:
    """Starts exactly one ephemeral ``postgres:17`` Testcontainer for the
    whole pytest session (never one per test). Skips the entire session
    clearly (not as an error) if Docker is unreachable."""
    container = PostgresContainer(_POSTGRES_IMAGE, driver="asyncpg")
    try:
        container.start()
    except Exception as exc:
        pytest.skip(
            "Docker is not reachable; skipping the Postgres-backed test "
            f"session (testcontainers failed to start {_POSTGRES_IMAGE}): {exc}"
        )
    try:
        yield container
    finally:
        container.stop()


@pytest.fixture(scope="session")
def postgres_admin_url(_postgres_container: PostgresContainer) -> str:
    """The asyncpg admin/maintenance connection URL for the session's
    shared Testcontainers Postgres instance.

    Usable to run ``CREATE DATABASE``/``DROP DATABASE`` (issued by this
    module's helpers over an ``AUTOCOMMIT``-isolation connection -- neither
    statement can run inside a transaction).
    """
    admin_url: str = _postgres_container.get_connection_url()
    _assert_ambient_database_url_is_safe(admin_url)
    return admin_url
