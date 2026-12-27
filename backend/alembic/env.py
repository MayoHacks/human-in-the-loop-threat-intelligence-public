import asyncio
import os
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.db.models import metadata

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
# ``disable_existing_loggers=False``: migrations also run in-process (e.g.
# the per-test Testcontainers databases), where Python's default of ``True``
# would silently disable application loggers (``app``, ``app.api``) that
# already exist in the calling process.
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Autogenerate support: the six Core ``Table`` objects defined in
# ``app.db.models`` (Phase 3B; ADR-0009). Every environment (dev, manual
# test-db, and each per-test Testcontainers database) migrates against this
# same metadata.
target_metadata = metadata

# The real database URL is intentionally never read from alembic.ini's
# ``sqlalchemy.url`` (left as a placeholder there) -- it is read here from
# the ``DATABASE_URL`` environment variable at runtime, so credentials never
# live in a version-controlled file and the same env.py works unmodified
# for `uv run alembic upgrade head` against the dev Compose database and for
# a later test-infrastructure task pointing this at a per-test Testcontainers
# database before invoking ``alembic.command.upgrade`` programmatically. No
# ``.env`` file is loaded here -- the caller is responsible for ensuring
# ``DATABASE_URL`` is already present in the process environment.
def _get_database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL environment variable is not set. Alembic requires "
            "a 'postgresql+asyncpg://user:password@host:port/dbname' URL in "
            "the process environment to run migrations; alembic.ini's "
            "sqlalchemy.url is a placeholder and is never used for real "
            "connections."
        )
    return url


config.set_main_option("sqlalchemy.url", _get_database_url())


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
