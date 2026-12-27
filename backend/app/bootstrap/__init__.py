"""Opt-in local-development bootstrap (Phase 3A).

Nothing in this package runs during normal application startup. See
``app.bootstrap.demo`` for the demonstration-only seeding profile and the
constraints it operates under.
"""

from app.bootstrap.demo import (
    DemoSeedSummary,
    create_demo_app,
    demo_app_factory,
    seed_demo_data,
)

__all__ = [
    "DemoSeedSummary",
    "create_demo_app",
    "demo_app_factory",
    "seed_demo_data",
]
