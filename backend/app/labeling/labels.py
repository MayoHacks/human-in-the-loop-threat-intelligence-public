"""Pure, deterministic ground-truth label derivation for a ``Scenario``.

Per ADR-0011, ground truth must come only from the synthetic generator's
own scenario-level fields (``signal_level``, ``is_contradictory``,
``is_incomplete``, ``scenario_id``) -- never from the existing
deterministic assessment's output, since scoring the baseline against
labels partly derived from its own verdict would be circular. A companion
test asserts this holds both by behavior and, via ``inspect.getsource``,
by the literal absence of the assessment sub-object's name from this
module's label function (mirroring the wall-clock/``uuid4()`` structural
guard in ``backend/tests/unit/generators/test_determinism.py``).
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.labeling.label_set import LabelDefinition, SeverityClass
from app.schemas.scenario import Scenario


class LabelResult(BaseModel):
    """One scenario's derived ground-truth label under a given
    ``LabelDefinition`` version."""

    model_config = ConfigDict(frozen=True)

    scenario_id: UUID
    label_definition_version: str
    is_positive: bool
    severity: SeverityClass
    is_ambiguous: bool
    excluded: bool


def compute_label(scenario: Scenario, label_definition: LabelDefinition) -> LabelResult:
    """Derive ``scenario``'s ground-truth label under ``label_definition``.

    Deterministic and side-effect free. Reads only the scenario's own
    top-level signal fields, never its scored verdict.
    """
    is_positive = scenario.signal_level in label_definition.positive_signal_levels
    severity = label_definition.severity_map[scenario.signal_level]
    is_ambiguous = scenario.is_contradictory or scenario.is_incomplete
    excluded = is_ambiguous and label_definition.ambiguous_policy == "exclude"

    return LabelResult(
        scenario_id=scenario.scenario_id,
        label_definition_version=label_definition.version,
        is_positive=is_positive,
        severity=severity,
        is_ambiguous=is_ambiguous,
        excluded=excluded,
    )
