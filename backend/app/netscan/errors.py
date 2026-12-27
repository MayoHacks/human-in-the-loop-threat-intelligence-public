"""Typed errors for the scan runner. Messages are fixed text: they never include a target, an
address, a host name, a path, an argument list, or anything Nmap printed (ADR-0032 D6, D8)."""

from typing import Literal

RefusalReason = Literal[
    "attestation_missing",
    "target_malformed",
    "target_not_private",
    "target_too_large",
    "target_outside_allowed_range",
    "no_allowed_range",
    "nmap_missing",
    "nmap_too_old",
    "scan_already_running",
    "unknown_profile",
    "mode_not_active",
    "shutting_down",
    "peer_not_loopback",
    "host_not_local",
    "origin_not_allowed",
    "content_type_not_json",
    "body_too_large",
    "body_invalid",
    "token_invalid",
]
"""The fixed set of reason codes a refused attempt can be recorded under (the scan record holds no
raw request text, only one of these)."""


class ScanError(Exception):
    """Base class; ``code`` is a stable machine-readable identifier and ``reason`` is the fixed
    refusal reason recorded for the attempt."""

    code = "scan_error"
    reason: RefusalReason | None = None
    """Set by the errors that refuse a start request; ``None`` for the others."""


class TargetRejectedError(ScanError):
    code = "target_rejected"

    def __init__(self, reason: RefusalReason) -> None:
        super().__init__("The scan target was refused.")
        self.reason: RefusalReason = reason


class InvalidAllowedRangesError(ScanError):
    """``NETWORK_SCAN_ALLOWED_RANGES`` holds something other than private IPv4 CIDR ranges."""

    code = "invalid_allowed_ranges"

    def __init__(self) -> None:
        super().__init__(
            "NETWORK_SCAN_ALLOWED_RANGES must be a comma-separated list of IPv4 CIDR ranges, each "
            "inside 10.0.0.0/8, 172.16.0.0/12 or 192.168.0.0/16."
        )


class AttestationMissingError(ScanError):
    code = "attestation_missing"
    reason: RefusalReason = "attestation_missing"

    def __init__(self) -> None:
        super().__init__(
            "A scan requires the attestation that the network is one you own or are authorized "
            "to scan."
        )


class UnknownProfileError(ScanError):
    code = "unknown_profile"
    reason: RefusalReason = "unknown_profile"

    def __init__(self) -> None:
        super().__init__("The scan profile must be quick or standard.")


class NmapUnavailableError(ScanError):
    """Nmap was not found, or is not a version this feature is known to work with."""

    code = "nmap_unavailable"

    def __init__(self, reason: Literal["nmap_missing", "nmap_too_old"]) -> None:
        if reason == "nmap_missing":
            super().__init__("Nmap was not found. Install it from https://nmap.org/download.html.")
        else:
            super().__init__("The installed Nmap is older than this feature supports.")
        self.reason: RefusalReason = reason


class ScanAlreadyRunningError(ScanError):
    code = "scan_already_running"
    reason: RefusalReason = "scan_already_running"

    def __init__(self) -> None:
        super().__init__("A scan is already running.")


class ScanModeError(ScanError):
    """The discovery mode does not allow a scan (it must be ``active``)."""

    code = "scan_mode_not_active"
    reason: RefusalReason = "mode_not_active"

    def __init__(self) -> None:
        super().__init__("Scanning is off. NETWORK_DISCOVERY_MODE must be active.")


class ScanRequestRefusedError(ScanError):
    """A request failed one of the route protections (ADR-0032 D9): not from this machine, not
    from the dashboard's own origin, not JSON, too large, malformed, or without the session token.
    The message is fixed and never repeats a request value; the code names only the layer."""

    code = "scan_request_refused"

    def __init__(self, reason: RefusalReason) -> None:
        super().__init__("The scan request was refused.")
        self.reason: RefusalReason = reason


class ScanShuttingDownError(ScanError):
    """The application is stopping; no new scan starts."""

    code = "scan_shutting_down"
    reason: RefusalReason = "shutting_down"

    def __init__(self) -> None:
        super().__init__("The application is shutting down, so no scan can start.")


class NoScanRunningError(ScanError):
    code = "no_scan_running"

    def __init__(self) -> None:
        super().__init__("No scan is running.")


class ScanNotCancellableError(ScanError):
    """The scan has finished and its result is being saved; that cannot be cancelled."""

    code = "scan_not_cancellable"

    def __init__(self) -> None:
        super().__init__(
            "The scan has finished and is being saved, so it can no longer be cancelled."
        )
