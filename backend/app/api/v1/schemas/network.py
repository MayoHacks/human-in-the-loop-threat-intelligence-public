"""Response DTOs for the read-only network routes (ADR-0018 amendment 2026-11-22, 18E).

Explicit field lists, not the stored records: nothing from a file's raw text, no filesystem path,
and no per-record manifest hash is exposed. Every string is data to be rendered as text by the
client (ADR-0018 D11).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Dto(BaseModel):
    model_config = ConfigDict(frozen=True)


class NetworkModeResponse(_Dto):
    mode: Literal["off", "passive", "active"]


class NetworkImportSummary(_Dto):
    import_id: str
    source_format: Literal["nmap_xml", "csv_asset_list"]
    source_file_name: str
    source_size_bytes: int
    tool_name: str
    tool_version: str | None
    scan_started_at: datetime | None
    imported_at: datetime
    mac_addresses_kept: bool
    host_count: int
    service_count: int
    link_count: int


class NetworkAsset(_Dto):
    asset_id: str
    address: str
    address_family: Literal["ipv4", "ipv6"]
    hostnames: tuple[str, ...]
    mac_address: str | None
    mac_vendor: str | None
    """The maker Nmap reported for the MAC address; a clue, not what the device is."""


class NetworkService(_Dto):
    observation_id: str
    asset_id: str
    protocol: Literal["tcp", "udp", "sctp", "ip"]
    port: int
    state: str
    service_name: str | None
    product: str | None
    version: str | None
    extra_info: str | None
    identification_method: Literal["table", "probed"] | None
    identification_confidence: int | None
    cpes: tuple[str, ...]


class NetworkLink(_Dto):
    link_id: str
    from_address: str
    to_address: str
    kind: Literal["traceroute_hop"]


class NetworkImportDetail(_Dto):
    data_origin: Literal["local_network_observation"] = "local_network_observation"
    manifest: NetworkImportSummary
    assets: tuple[NetworkAsset, ...]
    services: tuple[NetworkService, ...]
    links: tuple[NetworkLink, ...]
    total_assets: int
    truncated: bool


class NetworkFinding(_Dto):
    category: Literal[
        "legacy_service",
        "baseline_deviation",
        "kev_name_match",
        "kev_version_match",
        "epss_high",
        "unidentified_software",
    ]
    rule: str
    confidence: Literal["high", "medium", "low"]
    evidence: tuple[str, ...]


class NetworkDeviceType(_Dto):
    device_type: str
    confidence: Literal["high", "medium", "low"]
    evidence: tuple[str, ...]
    rule: str


class NetworkAssetAssessment(_Dto):
    asset_id: str
    address: str
    device_type: NetworkDeviceType | None
    statuses: tuple[Literal["bad", "suspicious", "good", "normal", "unknown"], ...]
    display_status: Literal["bad", "suspicious", "good", "normal", "unknown"]
    findings: tuple[NetworkFinding, ...]
    notes: tuple[str, ...]


class NetworkAssessment(_Dto):
    """A saved machine assessment of one import: decision support, never a determination. It can be
    older than the snapshots it used, so it always carries when it was made and the snapshot
    dates. It shows content from KEV, NVD and EPSS, so a view of it carries the whole notice."""

    data_origin: Literal["local_network_observation"] = "local_network_observation"
    import_id: str
    generated_at: datetime
    baseline_import_id: str | None
    snapshot_kev: date | None
    snapshot_nvd: date | None
    snapshot_epss: date | None
    inputs_missing: tuple[str, ...]
    rule_versions: dict[str, str]
    coverage: dict[str, int]
    assessments: tuple[NetworkAssetAssessment, ...]


_FindingCategory = Literal[
    "legacy_service",
    "baseline_deviation",
    "kev_name_match",
    "kev_version_match",
    "epss_high",
    "unidentified_software",
]
_Status = Literal["bad", "suspicious", "good", "normal", "unknown"]


class CreateNetworkReportRequest(BaseModel):
    """What the browser may send: which device, which of its issue categories, and a note. Nothing
    else is accepted (unknown fields are refused), because the server copies the evidence from the
    saved assessment itself (ADR-0018 amendment 2026-11-24)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    asset_id: str = Field(min_length=1, max_length=64)
    categories: list[_FindingCategory] = Field(default_factory=list, max_length=6)
    note: str = Field(default="", max_length=2000)
    include_label: bool = False
    """Copy the device's current name from the local label store into the report. The browser only
    says yes or no; the server reads the name itself and never accepts one from the request."""


class NetworkReportAsset(_Dto):
    asset_id: str
    address: str
    hostnames: tuple[str, ...]
    subnet: str


class NetworkReportAssessmentInfo(_Dto):
    generated_at: datetime
    baseline_import_id: str | None
    snapshot_kev: date | None
    snapshot_nvd: date | None
    snapshot_epss: date | None
    rule_versions: dict[str, str]
    inputs_missing: tuple[str, ...]


class NetworkReportLabel(_Dto):
    name: str
    as_of: datetime


class NetworkReport(_Dto):
    """A local report on one device: the person's note beside a copy of the machine assessment.
    It is a human act that records an observation; it decides nothing. It carries the whole data
    notice when it holds KEV, NVD, or EPSS content."""

    data_origin: Literal["local_network_observation"] = "local_network_observation"
    data_label: str
    assessment_label: str
    report_id: str
    created_at: datetime
    import_id: str
    asset: NetworkReportAsset
    device_type: NetworkDeviceType | None
    statuses: tuple[_Status, ...]
    display_status: _Status
    status_words: str
    """The status in the required wording: "possible match" and "no known issues as of <date>",
    never "vulnerable" or "safe"."""
    findings: tuple[NetworkFinding, ...]
    assessment: NetworkReportAssessmentInfo
    note: str
    label: NetworkReportLabel | None = None
    """The person's own name for the device, copied from the label store when the report is made."""
    data_notice: str | None


class NetworkReportSummary(_Dto):
    report_id: str
    created_at: datetime
    asset_id: str
    categories: tuple[_FindingCategory, ...]
    has_note: bool


LabelActionName = Literal["set", "lock", "unlock", "clear", "link"]
_LabelEventName = Literal["set", "change", "lock", "unlock", "clear", "link", "moved"]


class LabelActionRequest(BaseModel):
    """One action on one device's name (ADR-0030 amendment 2026-11-26, item 4h). The browser sends
    the import and the device; the **server** works out which hardware address or address the
    name belongs to, so no key is ever in a URL or a request. Unknown fields are refused."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    import_id: str = Field(min_length=1, max_length=64)
    asset_id: str = Field(min_length=1, max_length=64)
    action: LabelActionName
    name: str | None = Field(default=None, max_length=400)
    """Only for ``set``. Longer than the 80 code points a name may have, so the server's own
    message, not a generic one, tells the person why a long name was refused."""
    based_on: int = Field(ge=0, le=1_000_000)
    """The sequence number the person last saw for this device (0 when it has no name yet)."""
    confirm_unlock: bool = False


class NetworkLabelHistoryEntry(_Dto):
    sequence: int
    action: _LabelEventName
    name: str | None
    at: datetime


class NetworkDeviceLabel(_Dto):
    """A device's name and lock state. Never carries the hardware address or the address the name
    is kept under."""

    asset_id: str
    name: str | None
    locked: bool
    sequence: int
    set_at: datetime | None
    locked_at: datetime | None
    identified_by: Literal["hardware_address", "address"]
    """Says which kind of identity the name follows, so the dashboard can say "this name follows
    the address, not the device"."""
    link_available: bool
    """A name set by address can be linked to the hardware address the import now shows."""
    history: tuple[NetworkLabelHistoryEntry, ...]


class NetworkLabelSet(_Dto):
    labels: tuple[NetworkDeviceLabel, ...]
    unmatched_labels: int
    """Names kept by hardware address that match no device in this import (for example an import
    made without hardware addresses): "labels not matched in this import"."""
