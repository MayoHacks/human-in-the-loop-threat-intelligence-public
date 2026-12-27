"""Seeds deterministic synthetic source data into a configured PostgreSQL
database (Phase 14 task 14B).

This is the PostgreSQL counterpart of the opt-in in-memory demo bootstrap
(``app.bootstrap.demo``): the same generator, the same seed defaults, and the
same ingestion use cases, so the synthetic-data attestation gate applies to
seeded records exactly as it does over HTTP. Only *source* data is seeded
(entities, observed events, evidence); no ``Assessment`` and no
``HumanReview`` is created.

The command reads ``DATABASE_URL`` (there is no default), runs the whole seed
in one transaction (all of it is committed, or none of it), and prints one
JSON summary. Run it once against an empty, migrated database; a second run
with the same seed reports a duplicate-identifier error and changes nothing.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    DATABASE_URL=postgresql+asyncpg://... python -m scripts.seed_demo
    python -m scripts.seed_demo --seed 7 --scenario-count 2
"""

import argparse

from app.adapters.postgres.unit_of_work import PostgresUnitOfWork
from app.bootstrap.demo import (
    DEFAULT_DEMO_SCENARIO_COUNT,
    DEFAULT_DEMO_SEED,
    seed_demo_data,
)
from app.config import get_database_url
from app.db.engine import build_async_engine, build_session_factory
from scripts._shared import print_json_object, run

_MAX_SCENARIO_COUNT = 50


def _bounded_scenario_count(raw: str) -> int:
    value = int(raw)
    if not 1 <= value <= _MAX_SCENARIO_COUNT:
        raise argparse.ArgumentTypeError(
            f"--scenario-count must be between 1 and {_MAX_SCENARIO_COUNT}"
        )
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_DEMO_SEED)
    parser.add_argument(
        "--scenario-count",
        type=_bounded_scenario_count,
        default=DEFAULT_DEMO_SCENARIO_COUNT,
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            async with PostgresUnitOfWork(session_factory) as bundle:
                summary = await seed_demo_data(
                    bundle,
                    seed=args.seed,
                    scenario_count=args.scenario_count,
                )
        finally:
            await engine.dispose()
        print_json_object(
            backend="postgres",
            generator_name=summary.generator_name,
            generator_version=summary.generator_version,
            seed=summary.seed,
            generated_at=summary.generated_at.isoformat(),
            scenario_count=summary.scenario_count,
            entity_count=summary.entity_count,
            observed_event_count=summary.observed_event_count,
            evidence_count=summary.evidence_count,
        )

    run(_body)


if __name__ == "__main__":
    main()
