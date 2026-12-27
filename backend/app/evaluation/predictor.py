"""The model-independent evaluation contract (ADR-0011).

Every predictor evaluated in Phase 4A -- the existing deterministic
rule-based baseline and any future statistical/ML model -- is scored
through this one contract, so the benchmark harness and metrics code never
need to know which kind of predictor produced a result.

``PredictorInput`` deliberately excludes any label field. Do not add one,
even optionally. This is a security-reviewed, load-bearing design
requirement: a ``Predictor`` implementation must never be able to see the
ground truth it is being scored against, and ``Predictor.predict`` accepts
only a ``PredictorInput``. Ground truth (``LabelResult``) is assembled
alongside a ``PredictorInput`` only in ``app.evaluation.cases`` and is used
solely by benchmark/metrics code that runs *after* prediction, never
passed into ``predict()``.

``PredictorInput`` bundles both raw domain records (``event``, ``evidence``,
``entities``) -- needed by the rule-based baseline, which recomputes its
scoring directly from those records -- and a precomputed ``FeatureVector``
(needed by a future statistical model, which would read only
``.features.values`` and ignore the raw records). Bundling both in one
contract lets either kind of predictor be evaluated identically without a
second harness.

This module has zero imports from scikit-learn, SQLAlchemy, or FastAPI
DTOs, and must stay that way: it is a pure domain/typing module shared by
every predictor implementation and the benchmark harness.
"""

from enum import StrEnum
from typing import Protocol, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.features.extraction import FeatureVector
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import RiskTier
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent
from app.schemas.validators import SafeText, UtcDatetime


class PredictorInput(BaseModel):
    """Everything a ``Predictor`` may see for one scenario -- and nothing
    else. There is deliberately no label field here; see the module
    docstring.

    ``entities`` must already be resolved against ``event.entity_ids``
    (the same filter-and-order-preserving logic used by
    ``app.scoring.rules._resolve_entities`` and
    ``app.features.extraction._resolve_entities``) before constructing this
    model, so every ``Predictor`` sees the same resolved entity list
    regardless of which raw ``entities`` collection the caller started
    from.
    """

    model_config = ConfigDict(frozen=True)

    scenario_id: UUID
    generated_at: UtcDatetime
    event: ObservedEvent
    evidence: list[EvidenceItem]
    entities: list[SyntheticEntity]
    features: FeatureVector


class PredictionOutcome(StrEnum):
    """The categorical verdict a ``Predictor`` reaches for one case."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    ABSTAIN = "abstain"


class PredictionResult(BaseModel):
    """The verdict a ``Predictor`` produces for a single case.

    ``score`` is ``None`` if and only if ``outcome`` is ``ABSTAIN`` --
    enforced below -- and otherwise falls in ``[0.0, 1.0]``. A predictor
    that abstains is declining to produce a numeric estimate at all, so a
    stray leftover score would be misleading; a predictor that reaches a
    definite verdict must always report the score it based that verdict
    on.
    """

    model_config = ConfigDict(frozen=True)

    scenario_id: UUID
    predictor_name: str
    predictor_version: str
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    outcome: PredictionOutcome
    tier: RiskTier | None = None
    rationale: SafeText | None = None

    @model_validator(mode="after")
    def _check_score_matches_outcome(self) -> Self:
        if self.outcome is PredictionOutcome.ABSTAIN:
            if self.score is not None:
                raise ValueError("score must be None when outcome is ABSTAIN")
        elif self.score is None:
            raise ValueError("score must not be None when outcome is not ABSTAIN")
        return self


class Predictor(Protocol):
    """Abstract, label-blind prediction provider (ADR-0011, mirroring the
    ``RiskModel`` Protocol pattern of ADR-0003).

    Any implementation -- the existing deterministic rule-based baseline
    (``app.evaluation.baseline.RuleBasedPredictorAdapter``) today, a future
    statistical/ML model tomorrow -- is evaluated through this same
    interface. ``predict`` receives only a ``PredictorInput``; it has no
    access to the ``LabelResult`` it will subsequently be scored against.
    """

    predictor_name: str
    predictor_version: str

    def predict(self, input: PredictorInput) -> PredictionResult: ...
