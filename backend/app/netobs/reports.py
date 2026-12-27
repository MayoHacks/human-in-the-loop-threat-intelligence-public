"""Local reports on one device (ADR-0018 and ADR-0030 amendments of 2026-11-24, 18H).

A report is a **human act**: a person looks at one device in the topology view, chooses which of
its issue categories to record, and writes a note. It records the person's observation for
follow-up; it approves, rejects, escalates, and decides nothing, and nothing is sent anywhere.

The browser supplies only the asset, the chosen categories, and the note. This module loads the
import and its saved assessment itself and **copies** the device type, status, findings, address,
host names, snapshot dates, and rule versions into the report, so a report can never hold evidence
the assessment did not produce. A report is one JSON file,
``<observations dir>/reports/<import id>/<report id>.json``, where the report id is the SHA-256 of
the report's canonical JSON; it is written atomically, never replaced, and never edited or deleted
here. Reading refuses a symlink, an oversized file, a file that fails validation, a file whose
content does not hash to its name, and a file that belongs to another import, with fixed text that
never echoes a path or content.

This is the only writer of reports. The API imports this module and ``app.netobs.reader`` and
nothing else from ``app.netobs``.
"""

import contextlib
import hashlib
import ipaddress
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.clock import Clock
from app.netobs import filelock, labels, reader
from app.netobs.assess.records import (
    AssetStatus,
    DeviceTypeAssessment,
    Finding,
    FindingCategory,
)
from app.netobs.data_notice import DATA_NOTICE
from app.netobs.errors import NetobsError
from app.netobs.importer import get_observations_root
from app.schemas.validators import UtcDatetime

__all__ = [
    "MAX_NOTE_CHARS",
    "MAX_REPORTS_PER_IMPORT",
    "Report",
    "ReportAsset",
    "ReportAssessmentInfo",
    "ReportInvalidError",
    "MAX_REQUEST_BYTES",
    "ReportLimitError",
    "ReportMediaTypeError",
    "ReportNotFoundError",
    "ReportNotSavedError",
    "ReportSummary",
    "ReportTooLargeError",
    "create_report",
    "list_reports",
    "load_report",
    "render_markdown",
    "report_data_notice",
    "status_words",
]

REPORTS_DIR = "reports"
MAX_NOTE_CHARS = 2000
MAX_REPORTS_PER_IMPORT = 200
MAX_REQUEST_BYTES = 16 * 1024
_MAX_REPORT_BYTES = 1024 * 1024
"""The most a stored report may hold. ``create_report`` refuses to save a report larger than this,
so every report that is saved can be read back."""
_ID = re.compile(r"^[0-9a-f]{64}$")
_PUBLIC_DATA_CATEGORIES = frozenset({"kev_name_match", "kev_version_match", "epss_high"})
"""Findings whose evidence carries CVE identifiers or scores from KEV, NVD, or EPSS: an export with
one of them includes the whole data notice."""

DATA_LABEL = (
    "Contains local network data. It was made on this machine; keep it here unless you choose "
    "to share it."
)
ASSESSMENT_LABEL = "Machine assessment, not reviewed by a person. The note is the person's own."

_CATEGORY_LABELS: dict[str, str] = {
    "legacy_service": "Exposed legacy service",
    "baseline_deviation": "Deviation from baseline",
    "kev_version_match": "Possible known-exploited match (version checked)",
    "kev_name_match": "Possible known-exploited match (version not checked)",
    "epss_high": "High exploit-probability score",
    "unidentified_software": "Software not identified",
}


class ReportNotFoundError(NetobsError):
    code = "report_not_found"

    def __init__(self) -> None:
        super().__init__("No report with that identifier exists.")


class ReportInvalidError(NetobsError):
    code = "report_invalid"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)


class ReportLimitError(NetobsError):
    code = "report_limit_reached"

    def __init__(self) -> None:
        super().__init__("This import already has the most reports it can hold.")


class ReportTooLargeError(NetobsError):
    code = "report_too_large"

    def __init__(self) -> None:
        super().__init__("The request is larger than a report request can be.")


class ReportMediaTypeError(NetobsError):
    code = "report_unsupported_media_type"

    def __init__(self) -> None:
        super().__init__("A report request must be sent as application/json.")


class ReportNotSavedError(NetobsError):
    code = "report_not_saved"

    def __init__(self) -> None:
        super().__init__("The report could not be saved.")


class ReportAsset(BaseModel):
    """The device as the import recorded it."""

    model_config = ConfigDict(frozen=True)

    asset_id: str
    address: str
    hostnames: tuple[str, ...] = ()
    subnet: str


class ReportAssessmentInfo(BaseModel):
    """Which assessment the report was copied from, so a reader can judge how old it is."""

    model_config = ConfigDict(frozen=True)

    generated_at: UtcDatetime
    baseline_import_id: str | None = None
    snapshot_kev: date | None = None
    snapshot_nvd: date | None = None
    snapshot_epss: date | None = None
    rule_versions: dict[str, str] = {}
    inputs_missing: tuple[str, ...] = ()


class ReportLabel(BaseModel):
    """The person's own name for the device, copied from the label store when the report was made
    (ADR-0030 amendment of 2026-11-26, item 4i). Never the key that identifies the device."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=labels.MAX_NAME_CODE_POINTS)
    as_of: UtcDatetime


class Report(BaseModel):
    """What is stored and served. ``report_id`` is the SHA-256 of every other field, canonical."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: UtcDatetime
    data_origin: Literal["local_network_observation"] = "local_network_observation"
    data_label: str = DATA_LABEL
    assessment_label: str = ASSESSMENT_LABEL
    import_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    asset: ReportAsset
    device_type: DeviceTypeAssessment | None = None
    statuses: tuple[AssetStatus, ...]
    display_status: AssetStatus
    findings: tuple[Finding, ...] = ()
    assessment: ReportAssessmentInfo
    note: str = ""
    label: ReportLabel | None = None
    """Left out of the canonical form when absent, so a report made before labels existed still
    verifies against its own hash."""


class ReportSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: str
    created_at: UtcDatetime
    asset_id: str
    categories: tuple[FindingCategory, ...]
    has_note: bool


def _canonical(report: Report) -> bytes:
    excluded = {"report_id"} | ({"label"} if report.label is None else set())
    payload = report.model_dump(mode="json", exclude=excluded)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _subnet(address: str) -> str:
    ip = ipaddress.ip_address(address)
    prefix = 24 if ip.version == 4 else 64
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def _check_id(value: str) -> None:
    if _ID.match(value) is None:
        raise ReportNotFoundError


def create_report(
    import_id: str,
    asset_id: str,
    categories: tuple[str, ...],
    note: str,
    *,
    clock: Clock,
    include_label: bool = False,
    root: Path | None = None,
) -> Report:
    """Creates and stores one report. ``import_id`` and ``asset_id`` must name an asset of that
    import that has a saved assessment; every requested category must be one of that asset's
    findings. With ``include_label`` the device's current name is copied from the label store (never
    taken from the caller) and recorded with the time of the copy; a device with no name records
    none. Raises ``ImportNotFoundError`` and ``AssessmentNotFoundError`` (from the reader) for a
    missing import or assessment, and ``ReportInvalidError`` for a bad choice."""
    note = note.strip()
    if len(note) > MAX_NOTE_CHARS or "\x00" in note:
        raise ReportInvalidError(
            "The note is too long or contains a character that is not allowed."
        )
    wanted = tuple(dict.fromkeys(categories))
    if not wanted and not note:
        raise ReportInvalidError("Choose at least one issue category or write a note.")

    imported = reader.load_import(import_id, root)
    stored = reader.load_assessment(import_id, root)
    asset = next((a for a in imported.assets if a.asset_id == asset_id), None)
    assessed = next((a for a in stored.assessment.assessments if a.asset_id == asset_id), None)
    if asset is None or assessed is None:
        raise ReportInvalidError("That device is not in this import's saved assessment.")
    present = {finding.category for finding in assessed.findings}
    if any(category not in present for category in wanted):
        raise ReportInvalidError("A chosen issue category does not apply to that device.")

    assessment = stored.assessment
    named = labels.current_label(import_id, asset_id, root) if include_label else None
    draft = Report(
        report_id="0" * 64,
        created_at=clock.now(),
        import_id=import_id,
        asset=ReportAsset(
            asset_id=asset.asset_id,
            address=asset.address,
            hostnames=asset.hostnames,
            subnet=_subnet(asset.address),
        ),
        device_type=assessed.device_type,
        statuses=assessed.statuses,
        display_status=assessed.display_status,
        findings=tuple(finding for finding in assessed.findings if finding.category in wanted),
        assessment=ReportAssessmentInfo(
            generated_at=stored.generated_at,
            baseline_import_id=assessment.baseline_import_sha256,
            snapshot_kev=assessment.snapshots.kev,
            snapshot_nvd=assessment.snapshots.nvd,
            snapshot_epss=assessment.snapshots.epss,
            rule_versions=dict(assessment.rule_versions),
            inputs_missing=assessment.inputs_missing,
        ),
        note=note,
        label=ReportLabel(name=named.name, as_of=clock.now())
        if named is not None and named.name is not None
        else None,
    )
    report = draft.model_copy(update={"report_id": hashlib.sha256(_canonical(draft)).hexdigest()})
    serialized = report.model_dump_json(indent=2)
    if len(serialized.encode("utf-8")) > _MAX_REPORT_BYTES:
        raise ReportInvalidError(
            "This device has more recorded detail than a report can hold. Nothing was saved."
        )
    _store(report, serialized, root)
    return report


def _import_directory(import_id: str, root: Path | None) -> Path:
    base = root if root is not None else get_observations_root(create=False)
    return base / REPORTS_DIR / import_id


def _store(report: Report, serialized: str, root: Path | None) -> None:
    base = root if root is not None else get_observations_root(create=True)
    reports_dir = base / REPORTS_DIR
    directory = reports_dir / report.import_id
    for candidate in (reports_dir, directory):
        if candidate.is_symlink() or (candidate.exists() and not candidate.is_dir()):
            raise ReportNotSavedError
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(directory / ".lock"):
            target = directory / f"{report.report_id}.json"
            if target.exists():
                return  # the same report again (same content and second): nothing to replace
            existing = [p for p in directory.glob("*.json") if p.is_file() and not p.is_symlink()]
            if len(existing) >= MAX_REPORTS_PER_IMPORT:
                raise ReportLimitError
            temporary = directory / f".{report.report_id}.tmp"
            temporary.write_text(serialized, encoding="utf-8")
            with contextlib.suppress(OSError):  # not every file system has these permissions
                os.chmod(temporary, 0o600)
            os.replace(temporary, target)
    except OSError as exc:
        raise ReportNotSavedError from exc


def _read_report(path: Path, import_id: str, report_id: str | None = None) -> Report:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_REPORT_BYTES:
        raise reader.UnreadableImportError
    try:
        report = Report.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValueError, ValidationError, UnicodeDecodeError) as exc:
        raise reader.UnreadableImportError from exc
    expected = report_id if report_id is not None else path.stem
    if (
        report.import_id != import_id
        or report.report_id != expected
        or hashlib.sha256(_canonical(report)).hexdigest() != report.report_id
    ):
        raise reader.UnreadableImportError
    return report


def load_report(import_id: str, report_id: str, root: Path | None = None) -> Report:
    """One stored report. Both identifiers must be SHA-256 hex digests and nothing else, so no value
    a caller supplies is ever used as a path."""
    if _ID.match(import_id) is None:
        raise reader.ImportNotFoundError
    _check_id(report_id)
    base = root if root is not None else get_observations_root(create=False)
    directory = base / REPORTS_DIR / import_id
    path = directory / f"{report_id}.json"
    if (base / REPORTS_DIR).is_symlink() or directory.is_symlink() or not path.exists():
        raise ReportNotFoundError
    return _read_report(path, import_id, report_id)


def list_reports(import_id: str, root: Path | None = None) -> tuple[ReportSummary, ...]:
    """The import's reports, newest first (at most ``MAX_REPORTS_PER_IMPORT``). An entry that is
    not a valid report of this import is skipped, never reported."""
    if _ID.match(import_id) is None:
        raise reader.ImportNotFoundError
    base = root if root is not None else get_observations_root(create=False)
    if not (base / import_id).is_dir() or (base / import_id).is_symlink():
        raise reader.ImportNotFoundError
    directory = base / REPORTS_DIR / import_id
    if (base / REPORTS_DIR).is_symlink() or directory.is_symlink() or not directory.is_dir():
        return ()
    summaries: list[ReportSummary] = []
    for path in directory.glob("*.json"):
        if _ID.match(path.stem) is None:
            continue
        try:
            report = _read_report(path, import_id)
        except NetobsError:
            continue
        summaries.append(
            ReportSummary(
                report_id=report.report_id,
                created_at=report.created_at,
                asset_id=report.asset.asset_id,
                categories=tuple(dict.fromkeys(f.category for f in report.findings)),
                has_note=bool(report.note),
            )
        )
    summaries.sort(key=lambda s: (s.created_at, s.report_id), reverse=True)
    return tuple(summaries[:MAX_REPORTS_PER_IMPORT])


def report_data_notice(report: Report) -> str | None:
    """The whole data notice when the report shows anything that comes from the KEV, NVD, or EPSS
    data: a chosen finding with CVE identifiers or scores, a Bad or Good status (both are derived
    from that data), or the snapshot dates of the data the assessment used. Otherwise ``None``."""
    info = report.assessment
    derived = (
        any(finding.category in _PUBLIC_DATA_CATEGORIES for finding in report.findings)
        or any(status in ("bad", "good") for status in report.statuses)
        or any(d is not None for d in (info.snapshot_kev, info.snapshot_nvd, info.snapshot_epss))
    )
    return DATA_NOTICE if derived else None


def _fenced(text: str) -> str:
    """``text`` inside a code fence longer than any run of backticks in it, so nothing in it can
    close the fence or change the structure of the document."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def _oldest_snapshot(report: Report) -> str:
    """The oldest KEV or NVD snapshot date, which is what "no known issues as of" is true of."""
    info = report.assessment
    dates = [d for d in (info.snapshot_kev, info.snapshot_nvd) if d is not None]
    return min(dates).isoformat() if dates else "the snapshot dates"


def status_words(report: Report) -> str:
    """A status in the project's required wording: a possible match, never "vulnerable", and "no
    known issues as of <date>", never "safe" (ADR-0030 D6)."""
    status = report.display_status
    if status == "bad":
        return (
            "Bad: a possible match to a known-exploited vulnerability, version checked; a machine "
            "assessment, not a finding that the device is vulnerable"
        )
    if status == "good":
        return (
            f"Good: no known issues as of {_oldest_snapshot(report)}; this is not a statement "
            "that the device is safe"
        )
    if status == "suspicious":
        return (
            "Suspicious: differs from the accepted baseline (new host, port, service, or version)"
        )
    if status == "normal":
        return (
            "Normal: matches the accepted baseline; its software could not be identified well "
            "enough to check"
        )
    return "Unknown: could not be assessed (see the notes in the saved assessment)"


def render_markdown(report: Report) -> str:
    """The Markdown export. Every string that came from an import, and the note, is fenced."""
    info = report.assessment
    snapshots = ", ".join(
        f"{name} {value.isoformat() if value else 'not loaded'}"
        for name, value in (
            ("KEV", info.snapshot_kev),
            ("NVD", info.snapshot_nvd),
            ("EPSS", info.snapshot_epss),
        )
    )
    versions = ", ".join(f"{k} {v}" for k, v in sorted(info.rule_versions.items()))
    versions = versions or "none recorded"
    device = report.device_type
    lines = [
        "# Report on one device",
        "",
        f"**{DATA_LABEL}**",
        "",
        f"*{ASSESSMENT_LABEL}*",
        "",
        f"- Report: {report.report_id}",
        f"- Created: {report.created_at.isoformat()}",
        f"- Import: {report.import_id}",
        f"- Assessment made: {info.generated_at.isoformat()}; snapshots: {snapshots}",
        f"- Rule versions: {versions}",
        f"- Inputs not available: {', '.join(info.inputs_missing) or 'none'}",
        "",
        "## Device (as the import recorded it)",
        "",
        _fenced(
            "\n".join(
                [
                    f"address: {report.asset.address}",
                    f"host names: {', '.join(report.asset.hostnames) or 'none recorded'}",
                    f"subnet: {report.asset.subnet}",
                ]
            )
        ),
        "",
    ]
    if report.label is not None:
        lines += [
            "## Your label (the person's own name for the device, not a finding)",
            "",
            f"As of {report.label.as_of.isoformat()}.",
            "",
            _fenced(report.label.name),
            "",
        ]
    lines += [
        "## Inferred type and status (machine assessment)",
        "",
        f"- Status: {status_words(report)}",
        f"- Every status it earned: {', '.join(report.statuses)}",
    ]
    if device is None:
        lines.append("- Type: not assessed")
    else:
        lines += [
            f"- Type (inferred): {device.device_type}, {device.confidence} confidence, "
            f"rule {device.rule}",
            "",
            _fenced("\n".join(device.evidence) or "none recorded"),
        ]
    lines += ["", "## Issue categories the person chose to record", ""]
    if not report.findings:
        lines.append("None chosen; see the note.")
    for finding in report.findings:
        lines += [
            f"### {_CATEGORY_LABELS.get(finding.category, finding.category)}",
            "",
            f"- Rule: {finding.rule}",
            f"- Confidence: {finding.confidence}",
            "",
            _fenced("\n".join(finding.evidence) or "none recorded"),
            "",
        ]
    lines += ["## Note (the person's own words)", "", _fenced(report.note or "(no note)")]
    notice = report_data_notice(report)
    if notice is not None:
        lines += ["", "## Data sources and licenses (required notice)", "", _fenced(notice)]
    return "\n".join(lines) + "\n"
