import math
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated

from pydantic import AfterValidator, Field

from app.schemas.content_safety import reject_operational_language

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CREDENTIAL_RE = re.compile(
    r"(?i)\b(password|passwd|api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]"
)

_PROHIBITED_PATTERNS = (_EMAIL_RE, _PHONE_RE, _SSN_RE, _CREDENTIAL_RE)


def ensure_utc(value: datetime) -> datetime:
    """Reject naive or non-UTC-offset datetimes.

    This is a heuristic PII/format guard only; it cannot detect that a
    fictional name happens to resemble a real country or organization.
    """
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("datetime must be timezone-aware and UTC")
    return value


def reject_real_data_indicators(value: str) -> str:
    for pattern in _PROHIBITED_PATTERNS:
        if pattern.search(value):
            raise ValueError(
                "text contains a prohibited real-data indicator pattern "
                f"(matched: {pattern.pattern!r})"
            )
    return value


def reject_non_finite(value: float) -> float:
    """Reject ``NaN``/``+inf``/``-inf`` at construction time (Phase 5A, Task
    5A-4A, plan section H's "Non-finite-value rejection").

    Construction-time rejection, never silent normalization/clamping/
    discarding -- relying on a downstream JSON-serialization failure would
    not prove the *domain layer* itself rejects a non-finite value, only
    that some encoder happens to choke on it.
    """
    if math.isnan(value) or math.isinf(value):
        raise ValueError(f"value must be finite (not NaN/inf/-inf), got {value!r}")
    return value


UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]
SafeText = Annotated[str, Field(min_length=1), AfterValidator(reject_real_data_indicators)]

# Rejects prescriptive/operational phrases (attack plans, targeting packages,
# autonomous engagement, etc.) so no generated or authored text -- claims,
# evidence-document content -- can read as a recommendation. Phrase-level,
# case-insensitive, same denylist and matching semantics as
# backend/tests/security/test_theming_boundaries.py (app.schemas.content_safety).
NonActionableText = Annotated[
    str, Field(min_length=1), AfterValidator(reject_operational_language)
]

# Rejects NaN/+inf/-inf at construction time (Phase 5A, Task 5A-4A). Used by
# every float field on FeatureContribution/RuleExplanationComponent/
# ExplanationPacket (backend/app/schemas/explanation.py) that carries a
# computed numeric value -- see that module's docstring.
FiniteFloat = Annotated[float, AfterValidator(reject_non_finite)]

UTC_EPOCH = datetime(2025, 1, 1, tzinfo=UTC)
