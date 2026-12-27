"""Minimal scenario-building helper for labeling unit tests.

Built from the real synthetic generator, never hand-assembled -- ``Scenario``
has a referential-integrity validator that is easiest to satisfy by using
``generate_dataset`` directly and applying overrides afterward, mirroring
the pattern established in ``tests/unit/schemas/factories.py``.
"""

from typing import Any

from app.schemas.scenario import Scenario
from synthetic_data.generators.scenario_generator import generate_dataset


def make_scenario(*, seed: int = 1, index: int = 0, **overrides: Any) -> Scenario:
    """Generate ``index + 1`` scenarios from ``seed`` and return the one at
    ``index``, with any ``overrides`` applied via ``model_copy``.

    Overrides that only touch ``signal_level``/``is_contradictory``/
    ``is_incomplete``/``assessment`` are safe: ``Scenario``'s referential-
    integrity validator only checks cross-object id references, never these
    fields' values, so changing them never breaks validation.
    """
    scenario = generate_dataset(seed, index + 1)[index]
    if overrides:
        scenario = scenario.model_copy(update=overrides)
    return scenario
