"""Request and response DTOs for the scan routes (ADR-0032 D7, D9; ADR-0018 amendment, 19D).

Explicit field lists. A response carries a state, counts, the validated target network the person
chose, and a fixed task label; never an address or name from a scan, a path, or an argument list.
The start request is deliberately lenient about its field types (``object``): validation is the
scan manager's job, so that a wrong profile, target or attestation is a **recorded refusal** with a
fixed reason, not an unrecorded schema error. Only the three named fields are read; others are
ignored.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Dto(BaseModel):
    model_config = ConfigDict(frozen=True)


ScanJobState = Literal[
    "running",
    "importing",
    "assessing",
    "done",
    "failed",
    "cancelled",
    "timed_out",
    "imported_not_assessed",
]
ScanTaskLabel = Literal[
    "discovering_hosts", "resolving_names", "scanning_ports", "detecting_services", "tracing_routes"
]


ScanFailure = Literal[
    "nmap_start_failed",
    "nmap_exit_error",
    "no_result_file",
    "import_failed",
    "stop_failed",
    "internal_error",
]


class ScanTokenResponse(_Dto):
    token: str


class ScanProfileInfo(_Dto):
    name: Literal["quick", "standard"]
    top_ports: int
    overall_timeout_minutes: int


class ScanDetectResponse(_Dto):
    nmap_available: bool
    nmap_version: str | None
    unavailable_reason: Literal["nmap_missing", "nmap_too_old"] | None
    targets: tuple[str, ...]
    """The networks the page may propose, as CIDR text (each at most a /24)."""
    uses_configured_ranges: bool
    profiles: tuple[ScanProfileInfo, ...]


class ScanJob(_Dto):
    scan_id: str
    state: ScanJobState
    profile: Literal["quick", "standard"]
    elapsed_seconds: float
    task: ScanTaskLabel | None
    task_percent: float | None
    """The current task's percentage, **not** the whole scan's; the page never shows it as such."""
    remaining_seconds: int | None
    hosts_found: int | None
    import_id: str | None
    cancel_requested: bool
    failure: ScanFailure | None = None
    """For a failed scan, the step that failed, as fixed words; never any text from the scan."""
    exit_code: int | None = None
    """Nmap's own exit code, only when ``failure`` is ``nmap_exit_error``."""


class ScanStatusResponse(_Dto):
    job: ScanJob | None


class ScanAttemptDto(_Dto):
    scan_id: str
    started_at: datetime
    finished_at: datetime | None
    profile: str
    target: str
    nmap_version: str
    outcome: str
    """``done``, ``failed``, ``cancelled``, ``timed_out``, ``imported_not_assessed``, ``running``
    (the scan in progress now) or ``interrupted`` (a start with no finish that is not running)."""
    import_id: str | None


class ScanAttemptsResponse(_Dto):
    attempts: tuple[ScanAttemptDto, ...]


class ScanStartRequest(BaseModel):
    """What the browser sends to start a scan: a profile name, a target, and the attestation."""

    model_config = ConfigDict(extra="ignore")
    profile: object = None
    target: object = None
    attested: object = False


class ScanCancelRequest(BaseModel):
    """Cancel takes no data; an empty JSON object is sent so the content-type check applies."""

    model_config = ConfigDict(extra="ignore")
