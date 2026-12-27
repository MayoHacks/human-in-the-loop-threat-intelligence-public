"""Typed errors for public-dataset parsing. Messages are fixed text: they never echo file content,
so a hostile or malformed snapshot cannot put its own text into a log or an error message."""


class PublicDataError(Exception):
    """Base class; ``code`` is a stable machine-readable identifier."""

    code = "public_data_error"


class SnapshotTooLargeError(PublicDataError):
    code = "snapshot_too_large"

    def __init__(self) -> None:
        super().__init__("The snapshot is larger than the allowed size.")


class TooManyRecordsError(PublicDataError):
    code = "too_many_records"

    def __init__(self) -> None:
        super().__init__("The snapshot holds more records than the allowed maximum.")


class InvalidSnapshotError(PublicDataError):
    """The file is not in the source's published format. ``reason`` is a short fixed identifier."""

    code = "invalid_snapshot"

    def __init__(self, source: str, reason: str) -> None:
        self.source = source
        self.reason = reason
        super().__init__(f"The {source} snapshot is not in the expected format ({reason}).")
