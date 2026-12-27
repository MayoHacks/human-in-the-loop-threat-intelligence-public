"""Typed errors for the network-observation import. Messages are fixed text: they never include a
host, address, file content, or filesystem path."""


class NetobsError(Exception):
    """Base class; ``code`` is a stable machine-readable identifier."""

    code = "netobs_error"


class DiscoveryModeError(NetobsError):
    code = "discovery_mode"


class UnknownDiscoveryModeError(DiscoveryModeError):
    code = "unknown_discovery_mode"

    def __init__(self) -> None:
        super().__init__("NETWORK_DISCOVERY_MODE must be one of: off, passive, active.")


class DiscoveryDisabledError(DiscoveryModeError):
    code = "discovery_disabled"

    def __init__(self) -> None:
        super().__init__(
            "Network observation import is off. Set NETWORK_DISCOVERY_MODE=passive to enable it."
        )


class ScanDisabledError(DiscoveryModeError):
    """Scanning needs ``NETWORK_DISCOVERY_MODE=active`` (ADR-0032 D3)."""

    code = "scan_disabled"

    def __init__(self) -> None:
        super().__init__(
            "Scanning is off. It needs NETWORK_DISCOVERY_MODE=active when the application starts."
        )


class AttestationRequiredError(NetobsError):
    code = "attestation_required"

    def __init__(self) -> None:
        super().__init__(
            "Import requires the attestation that the data describes a network you own or are "
            "authorized to assess."
        )


class MacSettingConflictError(NetobsError):
    """The same file was already imported with the other MAC address setting."""

    code = "mac_setting_conflict"

    def __init__(self) -> None:
        super().__init__(
            "This file was already imported with a different MAC address setting, and an import "
            "is never changed. Nothing was done. To import it again with the other setting, delete "
            "the stored import first (see docs/local-network-data.md)."
        )


class UnsafeInputError(NetobsError):
    """The input file is rejected before or during parsing (size, structure, entities, encoding)."""

    code = "unsafe_input"


class InvalidObservationFileError(NetobsError):
    """The file is well-formed enough to read but is not a usable Nmap XML file."""

    code = "invalid_observation_file"


class UnsafeOutputDirectoryError(NetobsError):
    code = "unsafe_output_directory"
