"""The status rules (``status-v2``; ADR-0030 D6 as refined by the 18D amendment).

Pure: given an asset, its open services, the findings already produced for it, and which inputs
were available, return the statuses it earned (in display order) and why a status was not
reachable.

- **Bad**: a version-aware KEV match (a ``kev_version_match`` finding). A name-only match never
  sets it.
- **Suspicious**: a baseline deviation.
- **Good**: in the baseline, unchanged, software identified (every open service has a CPE, so it
  could actually be checked), **no possible match of any kind**
  (name-only KEV, version-aware KEV, or high EPSS), and the vulnerability data was loaded (the
  caller words it "no known issues as of <snapshot date>", never "safe").
- **Normal**: in the baseline and unchanged, but the software could not be identified well
  enough to check.
- **Unknown**: anything else, with the reason in the notes.

An asset keeps every status it earned. Absence of evidence is not evidence of safety, so a
missing baseline or missing data produces a note, never a clean result.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.netobs.assess.records import STATUS_PRECEDENCE, AssetStatus, Finding
from app.netobs.records import ServiceObservation

STATUS_RULES_VERSION = "status-v2"

_POSSIBLE_MATCH_CATEGORIES = frozenset({"kev_name_match", "kev_version_match", "epss_high"})
"""Any of these means the dataset has a possible match for the asset, so it can never be Good.
Only a version-aware KEV match sets Bad; the others are shown as issue categories."""


@dataclass(frozen=True)
class StatusResult:
    statuses: tuple[AssetStatus, ...]
    notes: tuple[str, ...]

    @property
    def display_status(self) -> AssetStatus:
        return self.statuses[0]


def software_identified(services: Sequence[ServiceObservation]) -> bool:
    """True when the asset has at least one open service and every open service has a CPE.

    A product or version string alone is not enough: without a CPE the service cannot be matched
    against the vulnerability data, so "no known issue" would say nothing about it. (status-v1
    accepted any product or version text, which let a device be Good with nothing checked.)"""
    open_services = [s for s in services if s.state == "open"]
    if not open_services:
        return False
    return all(s.cpes for s in open_services)


def derive_statuses(
    services: Sequence[ServiceObservation],
    findings: Sequence[Finding],
    *,
    baseline_present: bool,
    in_baseline: bool,
    vulnerability_data_present: bool,
) -> StatusResult:
    earned: set[AssetStatus] = set()
    notes: list[str] = []
    categories = {finding.category for finding in findings}

    if "kev_version_match" in categories:
        earned.add("bad")
    elif not vulnerability_data_present:
        notes.append("no KEV and NVD snapshot loaded, so Bad could not be checked")

    deviates = "baseline_deviation" in categories
    if deviates:
        earned.add("suspicious")

    if not baseline_present:
        notes.append("no accepted baseline, so Suspicious, Good, and Normal could not be checked")
    elif not in_baseline and not deviates:
        notes.append("not in the baseline")
    elif in_baseline and not deviates:
        identified = software_identified(services)
        if not identified:
            earned.add("normal")
        elif not vulnerability_data_present:
            notes.append("software identified but no vulnerability data was loaded to check it")
        elif categories & _POSSIBLE_MATCH_CATEGORIES:
            notes.append("a possible match in the dataset keeps this asset from being Good")
        else:
            earned.add("good")

    if not earned:
        earned.add("unknown")
    ordered = tuple(status for status in STATUS_PRECEDENCE if status in earned)
    return StatusResult(statuses=ordered, notes=tuple(notes))
