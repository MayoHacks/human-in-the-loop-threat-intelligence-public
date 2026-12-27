"""Versioned label-definition declarations for Phase 4A evaluation (ADR-0011).

Mirrors the versioning pattern established by ``RiskRuleset``
(``backend/app/scoring/ruleset.py``): a frozen, versioned Pydantic model
carrying the policy choices that ``app.labeling.labels.compute_label``
applies. Per ADR-0011, ground truth is derived from the synthetic
generator's own scenario fields (``signal_level``, ``is_contradictory``,
``is_incomplete``) -- never from the existing deterministic assessment's
output -- so that benchmarking the baseline against these labels is not
circular.
"""

from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import SignalLevel


class SeverityClass(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class LabelDefinition(BaseModel):
    """A named, versioned policy for deriving ground-truth labels from a
    ``Scenario``'s own generator-assigned fields."""

    model_config = ConfigDict(frozen=True)

    version: str
    positive_signal_levels: frozenset[SignalLevel] = frozenset({SignalLevel.HIGH})
    severity_map: dict[SignalLevel, SeverityClass] = Field(
        description="Must cover every SignalLevel member."
    )
    ambiguous_policy: Literal["exclude", "separate_bucket"] = "exclude"

    @model_validator(mode="after")
    def _check_severity_map_coverage(self) -> Self:
        missing = set(SignalLevel) - set(self.severity_map)
        if missing:
            names = sorted(level.value for level in missing)
            raise ValueError(f"severity_map is missing entries for: {names}")
        return self


DEFAULT_LABEL_DEFINITION = LabelDefinition(
    version="labeldef-2026.1",
    positive_signal_levels=frozenset({SignalLevel.HIGH}),
    severity_map={
        SignalLevel.LOW: SeverityClass.LOW,
        SignalLevel.MEDIUM: SeverityClass.MODERATE,
        SignalLevel.HIGH: SeverityClass.HIGH,
    },
    ambiguous_policy="exclude",
)
