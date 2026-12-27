"""Leakage-safe, scenario-level, temporally-ordered dataset splitting
(ADR-0011).

This is a purely temporal split: scenarios are sorted by
``Scenario.generated_at`` (ties broken by ``scenario_id`` for full
determinism) and cut into train/validation/test/holdout using cumulative
index boundaries derived from ``SplitConfig``'s fractions. No PRNG is used
anywhere in this module -- the ordering is a deterministic sort, not a
random sample, so two calls with the same inputs always produce the same
``split_assignments``.

**Honest scope note, per ADR-0011.** The current synthetic generator
(``backend/synthetic_data/generators/scenario_generator.py``) draws each
scenario's ``generated_at`` independently and uncorrelated with anything
else -- ``base_time`` is ``UTC_EPOCH + timedelta(days=rng.randint(0, 364),
seconds=rng.randint(0, 86399))``, drawn fresh per scenario from the shared
seeded RNG with no relationship to `signal_level`, evidence content, or any
other field. Today's dataset therefore has no real temporal structure for
a temporal split to protect against leaking; a random split would not (yet)
leak anything a temporal split prevents. This module exists as the correct
leakage-safe *design* for when the generator eventually produces temporally
structured data (e.g. entities or events that recur or evolve over time),
not because it currently prevents a specific, demonstrated leak. State this
plainly rather than implying a protection this dataset does not yet need.
"""

from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from app.evaluation.warnings import EvaluationWarning
from app.labeling.label_set import LabelDefinition
from app.labeling.labels import LabelResult, compute_label
from app.schemas.scenario import Scenario

_FRACTION_SUM_EPSILON = 1e-9


class SplitName(StrEnum):
    """The dataset partitions a scenario can be assigned to.

    ``EXCLUDED`` is not one of the four proportioned splits -- it is the
    assignment given to scenarios ``compute_label`` marks as ``excluded``
    (ambiguous scenarios under a label definition whose ``ambiguous_policy``
    is ``"exclude"``) so that ``split_dataset`` can guarantee every input
    scenario always has exactly one entry in its returned mapping.
    """

    TRAIN = "train"
    VALIDATION = "validation"
    TEST = "test"
    HOLDOUT = "holdout"
    EXCLUDED = "excluded"


class SplitConfig(BaseModel):
    """Proportions and minimum class-balance thresholds for
    ``split_dataset``.

    The four fractions must each be non-negative and sum to ``1.0`` (within
    a small floating-point epsilon); an invalid configuration fails clearly
    at construction time rather than silently producing a malformed split.
    """

    model_config = ConfigDict(frozen=True)

    train_fraction: float = 0.6
    validation_fraction: float = 0.2
    test_fraction: float = 0.15
    holdout_fraction: float = 0.05
    min_positive_per_split: int = 1
    min_negative_per_split: int = 1

    @model_validator(mode="after")
    def _check_fractions(self) -> Self:
        fractions = {
            "train_fraction": self.train_fraction,
            "validation_fraction": self.validation_fraction,
            "test_fraction": self.test_fraction,
            "holdout_fraction": self.holdout_fraction,
        }
        negative = {name: value for name, value in fractions.items() if value < 0.0}
        if negative:
            raise ValueError(f"split fractions must be non-negative, got: {negative}")
        total = sum(fractions.values())
        if abs(total - 1.0) > _FRACTION_SUM_EPSILON:
            raise ValueError(
                "train_fraction + validation_fraction + test_fraction + "
                f"holdout_fraction must sum to 1.0, got {total}"
            )
        return self


def _class_imbalance_warning(
    split_name: SplitName, positive: int, negative: int
) -> EvaluationWarning:
    return EvaluationWarning(
        code="class_imbalance",
        message=(
            f"split {split_name.value} has {positive} positive and {negative} negative "
            "examples, below the configured minimum"
        ),
        scenario_id=None,
    )


def split_dataset(
    scenarios: list[Scenario], label_definition: LabelDefinition, config: SplitConfig
) -> tuple[dict[UUID, SplitName], list[EvaluationWarning]]:
    """Assign every scenario in ``scenarios`` to exactly one ``SplitName``.

    Scenarios whose ``compute_label(..., label_definition).excluded`` is
    ``True`` are assigned ``SplitName.EXCLUDED`` and removed from the
    population being proportioned into train/validation/test/holdout. If
    every scenario is excluded, this is an impossible split configuration
    and raises ``ValueError`` rather than returning an empty dataset.

    The remaining population is sorted by ``generated_at`` ascending (ties
    broken by ``scenario_id``) and cut using cumulative index boundaries
    computed from ``config``'s fractions, so the split is fully
    deterministic and every scenario is assigned exactly once with no
    floating-point drift between runs. Each of the four proportioned splits
    with a positive or negative count below ``config.min_positive_per_split``
    / ``config.min_negative_per_split`` produces one ``class_imbalance``
    warning rather than an error -- small synthetic datasets can
    legitimately be sparse.
    """
    labels_by_scenario: dict[UUID, LabelResult] = {
        scenario.scenario_id: compute_label(scenario, label_definition) for scenario in scenarios
    }

    included = [
        scenario
        for scenario in scenarios
        if not labels_by_scenario[scenario.scenario_id].excluded
    ]
    if not included:
        raise ValueError(
            "split_dataset: every scenario was excluded by the label definition's "
            "ambiguous_policy; there is no population left to split"
        )

    ordered = sorted(included, key=lambda scenario: (scenario.generated_at, scenario.scenario_id))
    n = len(ordered)

    train_end = round(n * config.train_fraction)
    validation_end = round(n * (config.train_fraction + config.validation_fraction))
    test_end = round(
        n * (config.train_fraction + config.validation_fraction + config.test_fraction)
    )

    partitions: dict[SplitName, list[Scenario]] = {
        SplitName.TRAIN: ordered[:train_end],
        SplitName.VALIDATION: ordered[train_end:validation_end],
        SplitName.TEST: ordered[validation_end:test_end],
        SplitName.HOLDOUT: ordered[test_end:],
    }

    split_assignments: dict[UUID, SplitName] = {
        scenario.scenario_id: SplitName.EXCLUDED
        for scenario in scenarios
        if labels_by_scenario[scenario.scenario_id].excluded
    }
    warnings: list[EvaluationWarning] = []

    for split_name, split_scenarios in partitions.items():
        for scenario in split_scenarios:
            split_assignments[scenario.scenario_id] = split_name
        positive = sum(
            1
            for scenario in split_scenarios
            if labels_by_scenario[scenario.scenario_id].is_positive
        )
        negative = len(split_scenarios) - positive
        if positive < config.min_positive_per_split or negative < config.min_negative_per_split:
            warnings.append(_class_imbalance_warning(split_name, positive, negative))

    return split_assignments, warnings
