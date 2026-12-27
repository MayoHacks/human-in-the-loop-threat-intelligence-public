from datetime import datetime
from typing import Protocol

from app.schemas.assessment import Assessment
from app.schemas.entities import SyntheticEntity
from app.schemas.evidence import EvidenceItem
from app.schemas.records import ObservedEvent


class RiskModel(Protocol):
    """Abstract risk-scoring provider (ADR-0003).

    Defined before any concrete implementation exists so that orchestration,
    review, and audit depend only on this interface, never on a specific
    provider. The only implementation in this phase is a deterministic
    rule-based model (``app.scoring.rules.RuleBasedRiskModel``); a future
    real ML/LLM-backed provider would implement this same interface and be
    selected via configuration, without any change to its callers.
    """

    def assess(
        self,
        event: ObservedEvent,
        evidence: list[EvidenceItem],
        entities: list[SyntheticEntity],
        *,
        generated_at: datetime,
    ) -> Assessment: ...
