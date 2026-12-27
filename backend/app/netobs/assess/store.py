"""Writes one assessment beside the imports (18F). The only writer of assessments.

``<observations dir>/assessments/<import id>.json`` holds the latest assessment of that import
(a newer run replaces it; the baselines and the imports themselves are never touched). The write
is atomic (a temporary file in the same directory, then a replace), refuses a symlinked directory,
and the stored file is read back only through ``app.netobs.reader``.
"""

import os
import re
from pathlib import Path

from app.clock import Clock
from app.netobs.assess.records import ImportAssessment, StoredAssessment
from app.netobs.errors import NetobsError
from app.netobs.importer import get_observations_root

ASSESSMENTS_DIR = "assessments"
_IMPORT_ID = re.compile(r"^[0-9a-f]{64}$")


class AssessmentStoreError(NetobsError):
    code = "assessment_not_saved"

    def __init__(self) -> None:
        super().__init__("The assessment could not be saved.")


def save_assessment(
    assessment: ImportAssessment, *, clock: Clock, output_root: Path | None = None
) -> StoredAssessment:
    """Stores ``assessment`` (named by its import hash) and returns what was written."""
    import_id = assessment.import_sha256
    if _IMPORT_ID.match(import_id) is None:
        raise AssessmentStoreError
    root = output_root if output_root is not None else get_observations_root(create=True)
    directory = root / ASSESSMENTS_DIR
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise AssessmentStoreError
    stored = StoredAssessment(generated_at=clock.now(), assessment=assessment)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{import_id}.json"
        temporary = directory / f".{import_id}.tmp"
        temporary.write_text(stored.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temporary, target)
    except OSError as exc:
        raise AssessmentStoreError from exc
    return stored
