"""EPSS daily scores parser (ADR-0029 D2).

Input is the daily CSV (gzip or plain): an optional first comment line
``#model_version:vYYYY.MM.DD,score_date:YYYY-MM-DDTHH:MM:SSZ`` (files from model v2 on carry it),
then the header ``cve,epss,percentile``, then one row per CVE. The score is a model output; the
model version and score date are kept on every record where the file states them, because a time
series that crosses a model version reflects a change of method (``docs/real-data-sources.md``).

Strict: a malformed row, an out-of-range score, a duplicate CVE id, or a wrong header refuses the
snapshot.
"""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date

from app.publicdata._common import (
    ParseLimits,
    check_count,
    check_size,
    maybe_gunzip,
    parse_iso_date,
)
from app.publicdata.errors import InvalidSnapshotError
from app.publicdata.records import CVE_ID_PATTERN, LICENSE_IDS, EpssScore

SOURCE = "epss"
_CVE = re.compile(CVE_ID_PATTERN)
_MODEL = re.compile(r"model_version:([A-Za-z0-9._-]+)")
_DATE = re.compile(r"score_date:([0-9]{4}-[0-9]{2}-[0-9]{2})")
_HEADER = ["cve", "epss", "percentile"]


@dataclass(frozen=True)
class ParsedEpss:
    model_version: str | None
    score_date: date | None
    scores: tuple[EpssScore, ...]


def _unit_float(text: str, reason: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise InvalidSnapshotError(SOURCE, reason) from exc
    if not 0.0 <= value <= 1.0 or value != value:
        raise InvalidSnapshotError(SOURCE, reason)
    return value


def parse_epss(
    data: bytes, *, snapshot_sha256: str, limits: ParseLimits | None = None
) -> ParsedEpss:
    """Parse and validate one EPSS daily file. Raises ``PublicDataError`` on any problem."""
    limits = limits or ParseLimits()
    check_size(data, limits)
    raw = maybe_gunzip(data, limits)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidSnapshotError(SOURCE, "not_utf8") from exc
    lines = text.splitlines()
    model: str | None = None
    score_date: date | None = None
    while lines and lines[0].startswith("#"):
        comment = lines.pop(0)
        m = _MODEL.search(comment)
        d = _DATE.search(comment)
        model = m.group(1) if m else model
        score_date = parse_iso_date(d.group(1), SOURCE, "bad_score_date") if d else score_date
    reader = csv.reader(io.StringIO("\n".join(lines)))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise InvalidSnapshotError(SOURCE, "empty") from exc
    if [h.strip().lower() for h in header] != _HEADER:
        raise InvalidSnapshotError(SOURCE, "bad_header")
    scores: list[EpssScore] = []
    seen: set[str] = set()
    for row in reader:
        if not row:
            continue
        if len(row) != 3:
            raise InvalidSnapshotError(SOURCE, "bad_row")
        cve_id = row[0].strip()
        if _CVE.match(cve_id) is None:
            raise InvalidSnapshotError(SOURCE, "bad_cve")
        if cve_id in seen:
            raise InvalidSnapshotError(SOURCE, "duplicate_cve")
        seen.add(cve_id)
        check_count(len(scores) + 1, limits)
        scores.append(
            EpssScore(
                snapshot_sha256=snapshot_sha256,
                license_id=LICENSE_IDS[SOURCE],
                cve_id=cve_id,
                epss=_unit_float(row[1], "bad_epss"),
                percentile=_unit_float(row[2], "bad_percentile"),
                score_date=score_date,
                model_version=model,
            )
        )
    return ParsedEpss(model_version=model, score_date=score_date, scores=tuple(scores))
