"""CISA Known Exploited Vulnerabilities catalog parser (ADR-0029 D2; CC0).

Validates against the field names of the published JSON Schema
(``known_exploited_vulnerabilities_schema.json``, recorded in ``docs/real-data-sources.md``). The
file is strict: any malformed entry, a duplicate CVE id, or a ``count`` that does not match the
entries refuses the whole snapshot, because the catalog is small and authoritative and a partial
read would silently change what "known exploited" means.

One tolerance, recorded here on purpose: ``dueDate`` must be present, but an empty string is read
as "no due date" (``None``).
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.publicdata._common import (
    ParseLimits,
    check_count,
    load_json,
    opt_str,
    parse_iso_date,
    req_str,
)
from app.publicdata.errors import InvalidSnapshotError
from app.publicdata.records import CVE_ID_PATTERN, LICENSE_IDS, KevEntry

SOURCE = "cisa_kev"
_CVE = re.compile(CVE_ID_PATTERN)


@dataclass(frozen=True)
class ParsedKev:
    catalog_version: str
    released: date
    entries: tuple[KevEntry, ...]


def _entry(raw: Any, snapshot_sha256: str) -> KevEntry:
    if not isinstance(raw, dict):
        raise InvalidSnapshotError(SOURCE, "entry_not_object")
    cve_id = req_str(raw, "cveID", SOURCE)
    if _CVE.match(cve_id) is None:
        raise InvalidSnapshotError(SOURCE, "bad_cveID")
    if "dueDate" not in raw:
        raise InvalidSnapshotError(SOURCE, "missing_dueDate")
    due_raw = req_str(raw, "dueDate", SOURCE, allow_empty=True)
    cwes_raw = raw.get("cwes", [])
    if not isinstance(cwes_raw, list) or not all(isinstance(c, str) for c in cwes_raw):
        raise InvalidSnapshotError(SOURCE, "bad_cwes")
    return KevEntry(
        snapshot_sha256=snapshot_sha256,
        license_id=LICENSE_IDS[SOURCE],
        cve_id=cve_id,
        vendor_project=req_str(raw, "vendorProject", SOURCE),
        product=req_str(raw, "product", SOURCE),
        vulnerability_name=req_str(raw, "vulnerabilityName", SOURCE),
        date_added=parse_iso_date(req_str(raw, "dateAdded", SOURCE), SOURCE, "bad_dateAdded"),
        short_description=req_str(raw, "shortDescription", SOURCE),
        required_action=req_str(raw, "requiredAction", SOURCE),
        due_date=parse_iso_date(due_raw, SOURCE, "bad_dueDate") if due_raw else None,
        known_ransomware_campaign_use=opt_str(raw, "knownRansomwareCampaignUse", SOURCE),
        notes=opt_str(raw, "notes", SOURCE),
        cwes=tuple(cwes_raw),
    )


def parse_kev(data: bytes, *, snapshot_sha256: str, limits: ParseLimits | None = None) -> ParsedKev:
    """Parse and validate one KEV catalog file. Raises ``PublicDataError`` on any problem."""
    limits = limits or ParseLimits()
    doc = load_json(data, SOURCE, limits)
    if not isinstance(doc, dict):
        raise InvalidSnapshotError(SOURCE, "not_object")
    version = req_str(doc, "catalogVersion", SOURCE)
    released = parse_iso_date(req_str(doc, "dateReleased", SOURCE), SOURCE, "bad_dateReleased")
    raw_entries = doc.get("vulnerabilities")
    declared = doc.get("count")
    if not isinstance(raw_entries, list):
        raise InvalidSnapshotError(SOURCE, "bad_vulnerabilities")
    if not isinstance(declared, int) or isinstance(declared, bool):
        raise InvalidSnapshotError(SOURCE, "bad_count")
    check_count(len(raw_entries), limits)
    if declared != len(raw_entries):
        raise InvalidSnapshotError(SOURCE, "count_mismatch")
    entries = tuple(_entry(raw, snapshot_sha256) for raw in raw_entries)
    if len({e.cve_id for e in entries}) != len(entries):
        raise InvalidSnapshotError(SOURCE, "duplicate_cveID")
    return ParsedKev(catalog_version=version, released=released, entries=entries)
