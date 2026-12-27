"""Record types for the three approved public sources (ADR-0029 D4).

Deliberately separate from every existing record: they are never ``is_synthetic`` and never local
network records. Each carries ``data_origin = "public_dataset"``, the source identifier from the
allowlist, the SHA-256 of the raw snapshot it was parsed from, and the source's license
identifier. They are derived (normalized) views of the snapshot: the raw file stays unmodified, and
a derived record must never be presented as the source's own content (``real-data-sources.md``,
rule 2). There is no database table behind them.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.validators import UtcDatetime

DataOrigin = Literal["public_dataset"]
DATA_ORIGIN: DataOrigin = "public_dataset"

SourceId = Literal["cisa_kev", "epss", "nvd_cve"]

LICENSE_IDS: dict[str, str] = {
    "cisa_kev": "CC0-1.0",
    "epss": "FIRST-EPSS-terms (attribution requested)",
    "nvd_cve": "NIST public domain; CVE Usage license (MITRE)",
}
NOTICE_ID = "data-notices-v2"
"""The approved notice (``docs/data-notices.md``, notice text version 2) that must accompany any
shown or exported content from these sources."""

_SHA256 = r"^[0-9a-f]{64}$"
CVE_ID_PATTERN = r"^CVE-[0-9]{4}-[0-9]{4,19}$"


class _PublicRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    data_origin: DataOrigin = DATA_ORIGIN
    source: SourceId
    snapshot_sha256: str = Field(pattern=_SHA256)
    license_id: str
    is_derived: Literal[True] = True


class KevEntry(_PublicRecord):
    """One CISA KEV catalog entry (fields from the published JSON Schema)."""

    source: Literal["cisa_kev"] = "cisa_kev"
    cve_id: str = Field(pattern=CVE_ID_PATTERN)
    vendor_project: str
    product: str
    vulnerability_name: str
    date_added: date
    short_description: str
    required_action: str
    due_date: date | None = None
    known_ransomware_campaign_use: str | None = None
    notes: str | None = None
    cwes: tuple[str, ...] = ()


class EpssScore(_PublicRecord):
    """One EPSS score: a model output, never an outcome. Always carries its date and model version
    where the file states them."""

    source: Literal["epss"] = "epss"
    cve_id: str = Field(pattern=CVE_ID_PATTERN)
    epss: float = Field(ge=0.0, le=1.0)
    percentile: float = Field(ge=0.0, le=1.0)
    score_date: date | None = None
    model_version: str | None = None


class NvdCpeMatch(BaseModel):
    """One ``cpeMatch`` entry of an NVD configuration (a derived view; the raw page is
    unchanged)."""

    model_config = ConfigDict(frozen=True)

    criteria: str
    vulnerable: bool
    match_criteria_id: str | None = None
    version_start_including: str | None = None
    version_start_excluding: str | None = None
    version_end_including: str | None = None
    version_end_excluding: str | None = None


class NvdConfigNode(BaseModel):
    model_config = ConfigDict(frozen=True)

    operator: str | None = None
    negate: bool = False
    matches: tuple[NvdCpeMatch, ...] = ()


class NvdConfiguration(BaseModel):
    """A configuration keeps its structure (operator, nodes, negate) because a vulnerable component
    inside an AND, or beside non-vulnerable platform entries, cannot be fully verified from one
    scanned service (18D implementation note, section 4)."""

    model_config = ConfigDict(frozen=True)

    operator: str | None = None
    negate: bool = False
    nodes: tuple[NvdConfigNode, ...] = ()


class NvdAffectedVersion(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    less_than: str | None = None
    less_than_or_equal: str | None = None
    version_type: str | None = None
    status: str | None = None


class NvdAffectedEntry(BaseModel):
    """CVE-record (CNA) affected data: free-text vendor and product, not a CPE."""

    model_config = ConfigDict(frozen=True)

    source: str | None = None
    vendor: str
    product: str
    default_status: str | None = None
    versions: tuple[NvdAffectedVersion, ...] = ()


class NvdCveRecord(_PublicRecord):
    """A normalized view of one NVD CVE record (API 2.0). Not NVD content: a derived summary."""

    source: Literal["nvd_cve"] = "nvd_cve"
    cve_id: str = Field(pattern=CVE_ID_PATTERN)
    published: UtcDatetime
    last_modified: UtcDatetime
    vuln_status: str | None = None
    description_en: str | None = None
    cvss_v31_base_score: float | None = Field(default=None, ge=0.0, le=10.0)
    cvss_v31_severity: str | None = None
    cwes: tuple[str, ...] = ()
    reference_urls: tuple[str, ...] = ()
    configurations: tuple[NvdConfiguration, ...] = ()
    affected: tuple[NvdAffectedEntry, ...] = ()
    configurations_unreadable: bool = False
    """True when the record had a ``configurations`` value this parser could not read (or that
    exceeded the size cap). The record is kept, so the manifest's counts do not change; the matcher
    must treat the record as having no usable configuration."""
    affected_unreadable: bool = False


class SnapshotManifest(BaseModel):
    """One snapshot: what source, where from, when, and the hash and count of the raw file
    (ADR-0029 D5). Metadata only; carries no record content."""

    model_config = ConfigDict(frozen=True)

    data_origin: DataOrigin = DATA_ORIGIN
    source: SourceId
    source_url: str
    file_name: str
    retrieved_at: UtcDatetime
    sha256: str = Field(pattern=_SHA256)
    size_bytes: int = Field(ge=0)
    record_count: int = Field(ge=0)
    license_id: str
    notice_id: str = NOTICE_ID
    source_version: str | None = None
    """KEV ``catalogVersion`` or the EPSS model version."""
    source_date: date | None = None
    """KEV ``dateReleased`` (the date part) or the EPSS score date."""
    dropped_record_count: int = Field(default=0, ge=0)
    dropped_reasons: tuple[str, ...] = ()
    """Fixed reason identifiers for records that were dropped, never record content."""
