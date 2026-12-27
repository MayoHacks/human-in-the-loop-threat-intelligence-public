"""Read-only access to the imports the import commands wrote (ADR-0018 amendment 2026-11-22, 18E).

This is the **only** module of ``app.netobs`` the API may import. It lists and loads imports from
the validated, git-ignored observations directory and never writes, creates, or deletes anything.
The directory checks are the importer's (no symlink, no file, no in-repository directory other than
the ignored default); a file larger than the cap, a symlinked entry, an identifier that is not a
64-character lowercase SHA-256, or a record that fails validation is refused with fixed text that
never echoes a path or file content.
"""

import json
import re
from pathlib import Path

from app.netobs.assess.records import StoredAssessment
from app.netobs.errors import (
    DiscoveryDisabledError,
    NetobsError,
    ScanDisabledError,
    UnsafeOutputDirectoryError,
)
from app.netobs.importer import get_observations_root
from app.netobs.mode import (
    NetworkDiscoveryMode,
    get_network_discovery_mode,
    require_active_mode,
    require_data_mode,
)
from app.netobs.nmap_xml import MAX_ELEMENTS
from app.netobs.records import ImportedObservations, ImportManifest

__all__ = [
    "MAX_ASSETS_PER_IMPORT",
    "DiscoveryDisabledError",
    "AssessmentNotFoundError",
    "ImportManifest",
    "ImportNotFoundError",
    "ImportedObservations",
    "NetobsError",
    "NetworkDiscoveryMode",
    "ScanDisabledError",
    "UnreadableImportError",
    "UnsafeOutputDirectoryError",
    "current_mode",
    "list_imports",
    "load_assessment",
    "load_import",
    "require_active_mode",
    "require_data_mode",
]

MAX_ASSETS_PER_IMPORT = 2000
"""The first version returns at most this many assets per import and says so."""

# The importer accepts up to ``MAX_ELEMENTS`` hosts or rows, each of which becomes records of well
# under a kilobyte (a measured 80,000-row CSV wrote a 69 MB ``records.json``). The reader's cap is
# derived from that limit so any import the application itself wrote can be read back; a file past
# even that is not one the importer produced and is refused.
_MAX_FILE_BYTES = MAX_ELEMENTS * 1536
_IMPORT_ID = re.compile(r"^[0-9a-f]{64}$")


class ImportNotFoundError(NetobsError):
    code = "import_not_found"

    def __init__(self) -> None:
        super().__init__("No import with that identifier exists.")


class AssessmentNotFoundError(NetobsError):
    code = "assessment_not_found"

    def __init__(self) -> None:
        super().__init__("No assessment has been saved for this import.")


class UnreadableImportError(NetobsError):
    code = "unreadable_import"

    def __init__(self) -> None:
        super().__init__("The stored import could not be read.")


def current_mode() -> NetworkDiscoveryMode:
    """``off``, ``passive`` or ``active``; raises for an unknown value (ADR-0030 D8)."""
    return get_network_discovery_mode()


def _read_text(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise UnreadableImportError
    if path.stat().st_size > _MAX_FILE_BYTES:
        raise UnreadableImportError
    try:
        return path.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UnreadableImportError from exc


def _read_manifest(directory: Path) -> ImportManifest:
    try:
        manifest = ImportManifest.model_validate_json(_read_text(directory / "manifest.json"))
    except ValueError as exc:
        raise UnreadableImportError from exc
    if manifest.source_sha256 != directory.name:
        raise UnreadableImportError
    return manifest


def list_imports() -> tuple[ImportManifest, ...]:
    """The manifests of the stored imports, newest first. Entries that are not a valid import
    directory are skipped, never reported."""
    root = get_observations_root(create=False)
    if not root.is_dir():
        return ()
    manifests: list[ImportManifest] = []
    for child in root.iterdir():
        if not _IMPORT_ID.match(child.name) or child.is_symlink() or not child.is_dir():
            continue
        try:
            manifests.append(_read_manifest(child))
        except NetobsError:
            continue
    manifests.sort(key=lambda m: (m.imported_at, m.source_sha256), reverse=True)
    return tuple(manifests)


def load_import(import_id: str, root: Path | None = None) -> ImportedObservations:
    """One whole import. ``import_id`` must be a SHA-256 hex digest and nothing else, so no value a
    caller supplies is ever used as a path."""
    if _IMPORT_ID.match(import_id) is None:
        raise ImportNotFoundError
    if root is None:
        root = get_observations_root(create=False)
    directory = root / import_id
    if directory.is_symlink() or not directory.is_dir():
        raise ImportNotFoundError
    manifest = _read_manifest(directory)
    try:
        records = json.loads(_read_text(directory / "records.json"))
        return ImportedObservations.model_validate({"manifest": manifest, **records})
    except (ValueError, TypeError) as exc:
        raise UnreadableImportError from exc


# An import may hold 200,000 rows and a pretty-printed assessment needs about 600 bytes a device,
# so this is sized to read anything `--save` can write for a supported import.
_MAX_ASSESSMENT_BYTES = 512 * 1024 * 1024


def load_assessment(import_id: str, root: Path | None = None) -> StoredAssessment:
    """The assessment saved for one import, if there is one. It must be about that import (its own
    hash must match the identifier), so a file placed under another name is refused."""
    if _IMPORT_ID.match(import_id) is None:
        raise ImportNotFoundError
    if root is None:
        root = get_observations_root(create=False)
    directory = root / "assessments"
    path = directory / f"{import_id}.json"
    if directory.is_symlink() or not path.exists():
        raise AssessmentNotFoundError
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_ASSESSMENT_BYTES:
        raise UnreadableImportError
    try:
        stored = StoredAssessment.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise UnreadableImportError from exc
    if stored.assessment.import_sha256 != import_id:
        raise UnreadableImportError
    return stored
