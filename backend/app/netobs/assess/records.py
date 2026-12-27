"""Output types of the 18D assessment (``docs/phase-18/18d-implementation-note.md``, section 1).

Plain, frozen data: a ``Finding`` (a category with its rule, evidence, and confidence), a
device-type assessment, the statuses of ADR-0030 D6, and the per-import result. Evidence strings
are short and fixed-format; they never carry a host name, a file's raw text, or a path.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.validators import UtcDatetime

Confidence = Literal["high", "medium", "low"]

FindingCategory = Literal[
    "legacy_service",
    "baseline_deviation",
    "kev_name_match",
    "kev_version_match",
    "epss_high",
    "unidentified_software",
]

AssetStatus = Literal["bad", "suspicious", "good", "normal", "unknown"]

STATUS_PRECEDENCE: tuple[AssetStatus, ...] = ("bad", "suspicious", "good", "normal", "unknown")
"""Display precedence (ADR-0030 D6): Bad, then Suspicious, then Good or Normal, then Unknown. An
asset keeps every status it earned; the first in this order is the one shown first."""

BASELINE_ATTESTATION_TEXT = (
    "I attest that I have reviewed this import and accept it as the baseline for this network."
)


class Finding(BaseModel):
    """One issue category that applies to an asset, with why."""

    model_config = ConfigDict(frozen=True)

    category: FindingCategory
    rule: str
    confidence: Confidence
    evidence: tuple[str, ...] = ()


class DeviceTypeAssessment(BaseModel):
    """An inferred device type: always a guess from recorded data, shown as "inferred"."""

    model_config = ConfigDict(frozen=True)

    device_type: str
    confidence: Confidence
    evidence: tuple[str, ...] = ()
    rule: str


class AssetAssessment(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset_id: str
    address: str
    device_type: DeviceTypeAssessment | None = None
    statuses: tuple[AssetStatus, ...]
    display_status: AssetStatus
    findings: tuple[Finding, ...] = ()
    notes: tuple[str, ...] = ()
    """Why a status was or was not reachable, for example "no accepted baseline"."""


class SnapshotDates(BaseModel):
    """Which public-dataset snapshots were available, and their dates. ``None`` means not loaded."""

    model_config = ConfigDict(frozen=True)

    kev: date | None = None
    nvd: date | None = None
    epss: date | None = None


class ImportAssessment(BaseModel):
    model_config = ConfigDict(frozen=True)

    import_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline_import_sha256: str | None = None
    snapshots: SnapshotDates = SnapshotDates()
    inputs_missing: tuple[str, ...] = ()
    """Inputs that were not available, so the reader can tell "no finding" from "not checked"."""
    rule_versions: dict[str, str] = {}
    coverage: dict[str, int] = {}
    """Counts that show how much was actually checked (services with a usable CPE, versions that
    could not be ordered, NVD pages and records read), so "no finding" is never mistaken for a
    clean result."""
    assessments: tuple[AssetAssessment, ...] = ()


class StoredAssessment(BaseModel):
    """What ``assess_network_observations --save`` writes beside an import and the read-only API
    serves: the assessment and when it was made. It can be older than the snapshots, so a reader
    always sees ``generated_at`` and the snapshot dates."""

    model_config = ConfigDict(frozen=True)

    generated_at: UtcDatetime
    assessment: ImportAssessment
