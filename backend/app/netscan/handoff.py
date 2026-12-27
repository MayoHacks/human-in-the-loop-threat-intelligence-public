"""Handing a finished scan to the existing importer and assessment (ADR-0032 D8).

A finished scan is saved as a new import through the same importer the command line uses (the same
size, element and entity limits, the same attestation text, idempotent by hash), then assessed with
the same assessment code and saved with the same writer. This is the one module of ``app.netscan``
that reaches the importer and the assessment; it adds no parsing of its own.

The importer and the assessment require ``NETWORK_DISCOVERY_MODE=passive`` today. Work item 19D
makes ``active`` include everything ``passive`` allows (ADR-0032 D3); until it does, a scan can be
handed off only in ``passive`` mode, which is how the tests run it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.clock import Clock
from app.netobs.assess.runner import run_assessment
from app.netobs.assess.store import save_assessment
from app.netobs.importer import import_nmap_file


@dataclass(frozen=True)
class HandoffResult:
    import_sha256: str
    assessed: bool
    """False when the import was saved but the assessment failed (``imported_not_assessed``)."""


class Handoff(Protocol):
    def __call__(
        self, xml_path: Path, *, clock: Clock, root: Path, on_assessing: Callable[[], None]
    ) -> HandoffResult: ...


def import_and_assess(
    xml_path: Path, *, clock: Clock, root: Path, on_assessing: Callable[[], None]
) -> HandoffResult:
    """Imports ``xml_path`` (raises on any import refusal, saving nothing) and then assesses the
    new import. A failed assessment never discards the import: it is real data, so the result says
    ``assessed=False`` and the person can run the assessment later."""
    # MAC addresses follow the importer's own default (kept locally, ADR-0030 2026-11-26), so a
    # later change to that default reaches scans too; the button has no option of its own.
    imported = import_nmap_file(xml_path, attested=True, clock=clock, output_root=root)
    sha = imported.manifest.source_sha256
    on_assessing()
    try:
        assessment = run_assessment(sha, observations_root=root)
        save_assessment(assessment, clock=clock, output_root=root)
    except Exception:
        return HandoffResult(import_sha256=sha, assessed=False)
    return HandoffResult(import_sha256=sha, assessed=True)
