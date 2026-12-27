"""Controls against the label reaching a feature (rule L1; ADR-0031 D3).

NVD's records carry fields that exist because a CVE is on KEV (the four ``cisa*`` fields), and a
ranking that read one would be reading the answer. Two controls:

* a **denied list** of fields that may never be a feature, and a check on every feature name;
* a **label-leak scan** over the real NVD data: for every field path, how often it is present on KEV
  CVEs and on other CVEs. A path present on nearly every KEV CVE and almost never elsewhere is a
  leak, so a field this list did not name is still caught.

Standard library only; nothing here reads a file. The scan is given raw NVD page bytes."""

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

DENIED_FIELDS: frozenset[str] = frozenset(
    {
        "cisaExploitAdd",
        "cisaActionDue",
        "cisaRequiredAction",
        "cisaVulnerabilityName",
        "references[].tags[]=US Government Resource",
    }
)
"""NVD CVE fields and reference tags that appear on KEV CVE records and carry the label. Paths are
relative to the CVE object, with ``[]`` for a list. The reference tag is on every KEV CVE in the
real snapshot and on about 3 percent of the others, which the first version of the scan (a ceiling
of 1 percent on the others) missed; the ratio rule in ``find_leaks`` now catches that shape."""

_FORBIDDEN_WORDS = ("kev", "cisa", "date_added", "dateadded", "known_exploited")
_MAX_DEPTH = 12


class LeakageError(Exception):
    """A feature reads, or is derived from, the label."""


def assert_features_clean(names: Iterable[str]) -> None:
    """Raise ``LeakageError`` if any feature name is a denied field or names a KEV value."""
    for name in names:
        lowered = name.lower()
        if name in DENIED_FIELDS or any(word in lowered for word in _FORBIDDEN_WORDS):
            raise LeakageError(f"The feature {name!r} reads the label.")


def flatten_paths(value: Any, prefix: str = "", depth: int = 0) -> set[str]:
    """Every field path in a JSON value, with ``[]`` for a list and never a value, except the
    strings in a list named ``tags`` (a reference tag can itself be a KEV marker), which become
    ``path[]=tag``."""
    paths: set[str] = set()
    if depth > _MAX_DEPTH:
        return paths
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            paths.add(path)
            if key == "tags" and isinstance(child, list):
                paths.update(f"{path}[]={tag}" for tag in child if isinstance(tag, str))
            paths |= flatten_paths(child, path, depth + 1)
    elif isinstance(value, list):
        item_path = f"{prefix}[]"
        if prefix:
            paths.add(item_path)
        for item in value:
            paths |= flatten_paths(item, item_path, depth + 1)
    return paths


@dataclass(slots=True)
class LeakStats:
    """How often each field path is present on KEV CVEs and on all other CVEs."""

    kev_total: int = 0
    other_total: int = 0
    kev_paths: Counter[str] = field(default_factory=Counter)
    other_paths: Counter[str] = field(default_factory=Counter)
    seen: set[str] = field(default_factory=set)


def scan_page(raw: bytes, kev_ids: frozenset[str], stats: LeakStats) -> None:
    """Add the CVEs of one NVD page to ``stats``. A CVE seen on an earlier page is counted once."""
    document = json.loads(raw)
    for item in document.get("vulnerabilities", []):
        cve = item.get("cve") if isinstance(item, dict) else None
        if not isinstance(cve, dict):
            continue
        cve_id = cve.get("id")
        if not isinstance(cve_id, str) or cve_id in stats.seen:
            continue
        stats.seen.add(cve_id)
        paths = flatten_paths(cve)
        if cve_id in kev_ids:
            stats.kev_total += 1
            stats.kev_paths.update(paths)
        else:
            stats.other_total += 1
            stats.other_paths.update(paths)


@dataclass(frozen=True, slots=True)
class LeakFinding:
    path: str
    kev_fraction: float
    other_fraction: float
    denied: bool
    """True when the path is already on the denied list; a finding that is not denied is
    unexplained."""


def find_leaks(
    stats: LeakStats,
    *,
    kev_min: float = 0.8,
    other_max: float = 0.01,
    ratio_min: float = 20.0,
    min_kev_cves: int = 1,
) -> list[LeakFinding]:
    """The field paths present on at least ``kev_min`` of KEV CVEs that are also **rare elsewhere**:
    present on at most ``other_max`` of the other CVEs, or at least ``ratio_min`` times as common on
    KEV CVEs as on the others (so a path on every KEV CVE and 3 percent of the rest is still a
    leak).

    With fewer than ``min_kev_cves`` KEV CVEs in the scan nothing can be said, so nothing is
    reported."""
    if stats.kev_total < min_kev_cves or stats.kev_total == 0:
        return []
    findings: list[LeakFinding] = []
    for path, count in stats.kev_paths.items():
        kev_fraction = count / stats.kev_total
        other_fraction = (stats.other_paths[path] / stats.other_total) if stats.other_total else 0.0
        ratio = kev_fraction / other_fraction if other_fraction else float("inf")
        if kev_fraction >= kev_min and (other_fraction <= other_max or ratio >= ratio_min):
            findings.append(LeakFinding(path, kev_fraction, other_fraction, path in DENIED_FIELDS))
    return sorted(findings, key=lambda f: (-f.kev_fraction, f.path))


def unexplained_leaks(stats: LeakStats, **kwargs: Any) -> list[LeakFinding]:
    """The leaking paths that are **not** on the denied list. A passing evaluation has none."""
    return [finding for finding in find_leaks(stats, **kwargs) if not finding.denied]
