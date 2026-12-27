"""The accepted baseline: a person accepts one stored import as "what normal looks like" (ADR-0030,
18D amendment, item 1).

Accepting is a deliberate human act done by a command, never by a browser route and never
automatically. Each acceptance appends one numbered, hash-chained JSON record under
``<observations dir>/baselines/``: the import hash, the time, the attestation text, and the
SHA-256 of the previous record's file. The newest record is current; earlier ones are kept, and
a changed or removed record breaks the chain and is refused rather than read. Same output-
directory rules as the importer (no symlink, no in-repository directory other than the git-
ignored default).
"""

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.clock import Clock
from app.netobs.assess.records import BASELINE_ATTESTATION_TEXT
from app.netobs.errors import AttestationRequiredError, NetobsError
from app.netobs.importer import _check_output_root, get_observations_root
from app.netobs.mode import require_data_mode
from app.netobs.reader import ImportNotFoundError, UnreadableImportError, load_import
from app.schemas.validators import UtcDatetime

BASELINES_DIR = "baselines"
_IMPORT_ID = re.compile(r"^[0-9a-f]{64}$")
_RECORD_NAME = re.compile(r"^(\d{4})\.json$")
_MAX_RECORD_BYTES = 64 * 1024


class BaselineError(NetobsError):
    """A fixed-text baseline error; never a path, an address, or file content."""

    code = "baseline_error"

    def __init__(self, message: str = "The baseline could not be read or written.") -> None:
        super().__init__(message)


class BaselineNotFoundError(BaselineError):
    code = "import_not_found"

    def __init__(self) -> None:
        super().__init__("No import with that identifier exists.")


class BaselineHistoryError(BaselineError):
    code = "baseline_history_inconsistent"

    def __init__(self) -> None:
        super().__init__("The baseline history is inconsistent and was not read.")


class BaselineRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    sequence: int = Field(ge=1)
    import_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    accepted_at: UtcDatetime
    attestation: str
    previous_record_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class AcceptResult:
    record: BaselineRecord
    already_current: bool


def _canonical(record: BaselineRecord) -> str:
    return json.dumps(record.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"


def _resolve_root(output_root: Path | None, *, create: bool) -> Path:
    if output_root is not None:
        return _check_output_root(output_root)
    return get_observations_root(create=create)


def _baselines_dir(root: Path) -> Path:
    directory = root / BASELINES_DIR
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise BaselineError("The baselines directory must be a real directory.")
    return directory


def _read_records(directory: Path) -> tuple[tuple[BaselineRecord, str], ...]:
    """The records in order, each with the SHA-256 of its file; verifies the whole chain."""
    if not directory.is_dir():
        return ()
    items: list[tuple[int, Path]] = []
    for child in directory.iterdir():
        match = _RECORD_NAME.match(child.name)
        if match is None:
            continue
        if child.is_symlink() or not child.is_file():
            raise BaselineHistoryError
        items.append((int(match.group(1)), child))
    items.sort()
    records: list[tuple[BaselineRecord, str]] = []
    previous_sha: str | None = None
    for expected, (number, path) in enumerate(items, start=1):
        if number != expected or path.stat().st_size > _MAX_RECORD_BYTES:
            raise BaselineHistoryError
        raw = path.read_bytes()
        try:
            record = BaselineRecord.model_validate_json(raw.decode("utf-8"))
        except (ValueError, ValidationError, UnicodeDecodeError) as exc:
            raise BaselineHistoryError from exc
        if record.sequence != number or record.previous_record_sha256 != previous_sha:
            raise BaselineHistoryError
        previous_sha = hashlib.sha256(raw).hexdigest()
        records.append((record, previous_sha))
    return tuple(records)


def list_baselines(output_root: Path | None = None) -> tuple[BaselineRecord, ...]:
    """Every accepted baseline, oldest first. Read-only; creates nothing."""
    root = _resolve_root(output_root, create=False)
    return tuple(record for record, _ in _read_records(_baselines_dir(root)))


def current_baseline(output_root: Path | None = None) -> BaselineRecord | None:
    records = list_baselines(output_root)
    return records[-1] if records else None


def _require_import(root: Path, import_id: str) -> None:
    """The import must load exactly as the reader loads it: a manifest whose identifier matches its
    directory, and valid records. An import that cannot be loaded can never become the baseline."""
    if _IMPORT_ID.match(import_id) is None:
        raise BaselineNotFoundError
    try:
        load_import(import_id, root)
    except (ImportNotFoundError, UnreadableImportError) as exc:
        raise BaselineNotFoundError from exc


def accept_baseline(
    import_id: str,
    *,
    attested: bool,
    clock: Clock,
    output_root: Path | None = None,
) -> AcceptResult:
    """Accepts ``import_id`` as the current baseline. Gates, in order: the mode must be ``passive``,
    the attestation must be given, and the import must exist and validate. Accepting the import that
    is already current changes nothing."""
    require_data_mode()
    if not attested:
        raise AttestationRequiredError
    root = _resolve_root(output_root, create=True)
    _require_import(root, import_id)
    directory = _baselines_dir(root)
    existing = _read_records(directory)
    if existing and existing[-1][0].import_sha256 == import_id:
        return AcceptResult(record=existing[-1][0], already_current=True)

    record = BaselineRecord(
        sequence=len(existing) + 1,
        import_sha256=import_id,
        accepted_at=clock.now(),
        attestation=BASELINE_ATTESTATION_TEXT,
        previous_record_sha256=existing[-1][1] if existing else None,
    )
    directory.mkdir(exist_ok=True)
    target = directory / f"{record.sequence:04d}.json"
    fd, temporary_name = tempfile.mkstemp(prefix=".baseline-", dir=directory)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_canonical(record))
        # a hard link fails if the target exists, on every platform: the history is append-only
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return AcceptResult(record=record, already_current=False)
