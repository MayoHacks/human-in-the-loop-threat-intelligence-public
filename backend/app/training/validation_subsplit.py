"""Deterministic three-way carve-out of Phase 4A's ``VALIDATION`` split
(ADR-0012).

Applied only to the subset of scenarios ``app.evaluation.splitting.
split_dataset`` already assigned ``SplitName.VALIDATION`` -- this module
never touches ``TRAIN``, ``TEST``, or ``HOLDOUT`` scenarios, and never
re-derives or overrides Phase 4A's own split assignment. The result is
recorded only by the caller (a training-run manifest), never fed back
into ``DatasetManifest``.

Uses the exact same deterministic algorithm as ``split_dataset``: sort by
``(generated_at, scenario_id)``, cut by cumulative fraction boundaries.
No PRNG. Scenario-grouping is automatically satisfied -- each ``Scenario``
is already the atomic unit of prediction (ADR-0011), so there is no
cross-scenario linkage a subsplit could accidentally split apart.
"""

from enum import StrEnum
from uuid import UUID

from app.evaluation.warnings import EvaluationWarning
from app.labeling.label_set import LabelDefinition
from app.labeling.labels import compute_label
from app.schemas.scenario import Scenario
from app.training.contract import ValidationSubsplitConfig


class SubsplitName(StrEnum):
    """The three training-owned partitions of Phase 4A's ``VALIDATION``
    split, each fit for exactly one purpose (ADR-0012):

    - ``VALIDATION_TUNE`` -- hyperparameter candidate selection only.
    - ``VALIDATION_CALIBRATION`` -- sigmoid calibration fitting only.
    - ``VALIDATION_POLICY`` -- threshold and abstention-policy selection only.
    """

    VALIDATION_TUNE = "validation_tune"
    VALIDATION_CALIBRATION = "validation_calibration"
    VALIDATION_POLICY = "validation_policy"


def _empty_subsplit_warning(subsplit_name: SubsplitName) -> EvaluationWarning:
    return EvaluationWarning(
        code="validation_subsplit_empty",
        message=(
            f"validation subsplit {subsplit_name.value} received zero scenarios; "
            "any fitting step scoped to this subsplit must fall back rather than "
            "silently operating on no data"
        ),
        scenario_id=None,
    )


def split_validation_subsets(
    validation_scenarios: list[Scenario],
    label_definition: LabelDefinition,
    config: ValidationSubsplitConfig,
) -> tuple[dict[UUID, SubsplitName], list[EvaluationWarning]]:
    """Assigns every scenario in ``validation_scenarios`` to exactly one
    ``SubsplitName``.

    ``validation_scenarios`` must already be exactly the population Phase
    4A's ``split_dataset`` assigned ``SplitName.VALIDATION`` -- this
    function performs no exclusion-by-label-definition step of its own
    (Phase 4A's split already excluded ambiguous scenarios before
    assigning ``VALIDATION`` in the first place); ``label_definition`` is
    used only to compute each scenario's label for the (informational)
    empty-subsplit warning check, mirroring ``split_dataset``'s own shape.

    Raises ``ValueError`` if ``validation_scenarios`` is empty -- there is
    no population to proportion.
    """
    if not validation_scenarios:
        raise ValueError(
            "split_validation_subsets: validation_scenarios is empty; there is no "
            "population left to partition into validation_tune/validation_calibration/"
            "validation_policy"
        )

    # label_definition is not otherwise used by this deterministic temporal
    # partition, but every scenario's label is computed here (and discarded)
    # so a caller-supplied label_definition version mismatch surfaces early,
    # rather than silently succeeding on a mismatched population.
    for scenario in validation_scenarios:
        compute_label(scenario, label_definition)

    ordered = sorted(
        validation_scenarios, key=lambda scenario: (scenario.generated_at, scenario.scenario_id)
    )
    n = len(ordered)

    tune_end = round(n * config.tune_fraction)
    calibration_end = round(n * (config.tune_fraction + config.calibration_fraction))

    partitions: dict[SubsplitName, list[Scenario]] = {
        SubsplitName.VALIDATION_TUNE: ordered[:tune_end],
        SubsplitName.VALIDATION_CALIBRATION: ordered[tune_end:calibration_end],
        SubsplitName.VALIDATION_POLICY: ordered[calibration_end:],
    }

    subsplit_assignments: dict[UUID, SubsplitName] = {}
    warnings: list[EvaluationWarning] = []
    for subsplit_name, subsplit_scenarios in partitions.items():
        for scenario in subsplit_scenarios:
            subsplit_assignments[scenario.scenario_id] = subsplit_name
        if not subsplit_scenarios:
            warnings.append(_empty_subsplit_warning(subsplit_name))

    return subsplit_assignments, warnings
