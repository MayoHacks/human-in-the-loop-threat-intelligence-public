"""Assess one stored network import with the 18D rules (Phase 18; ADR-0030 and its 18D amendment).

Reads one stored import, the accepted baseline (if any), and the local public-data snapshots (KEV,
NVD, EPSS; if any), and prints what the deterministic rules found. It writes nothing and sends
nothing, except that ``--save`` stores the result beside the import for the dashboard (one file
per import under ``assessments/``, replaced by a newer run). It does nothing unless
``NETWORK_DISCOVERY_MODE=passive`` is set.

The default output is counts only: assets by status, findings by category and confidence, device
types, which inputs were missing, and how much was actually checked. ``--assets`` adds one entry
per asset with its findings and evidence; because that shows CVE identifiers it also carries the
whole data notice (``docs/data-notices.md``) word for word.

Every result is a machine assessment for a human reviewer: "possible match", never "vulnerable",
and "no known issues as of <snapshot date>", never "safe".

Usage (from ``backend/``)::

    NETWORK_DISCOVERY_MODE=passive python -m scripts.assess_network_observations \
        --import-id <the 64-character source_sha256 printed by the import> \
        [--assets] [--no-baseline]
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, NoReturn

from app.clock import SystemClock
from app.netobs.assess.records import ImportAssessment
from app.netobs.assess.runner import run_assessment
from app.netobs.assess.store import save_assessment
from app.netobs.errors import NetobsError

_NOTICE_FILE = Path(__file__).resolve().parents[2] / "docs" / "data-notices.md"
_NOTICE_BLOCK = re.compile(r"^```text\r?\n(.*?)\r?\n```", re.DOTALL | re.MULTILINE)


class _FixedErrorArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command arguments.\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _FixedErrorArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--import-id", required=True, help="The source_sha256 of a stored import.")
    parser.add_argument(
        "--assets", action="store_true", help="Include per-asset findings (adds the data notice)."
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Save the assessment beside the import so the dashboard can show it.",
    )
    parser.add_argument(
        "--no-baseline", action="store_true", help="Ignore the accepted baseline for this run."
    )
    return parser


def _fail(code: str, message: str) -> NoReturn:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)
    sys.exit(1)


def read_notice(path: Path = _NOTICE_FILE) -> str:
    """The canonical notice text, exactly as ``docs/data-notices.md`` holds it."""
    match = _NOTICE_BLOCK.search(path.read_text("utf-8"))
    if match is None:
        raise ValueError("notice block not found")
    return match.group(1).replace("\r\n", "\n")


def summarize(assessment: ImportAssessment, *, assets: bool, notice: str | None) -> dict[str, Any]:
    """Counts by default; per-asset detail (and the notice) only with ``assets``."""
    by_display = Counter(item.display_status for item in assessment.assessments)
    by_status = Counter(status for item in assessment.assessments for status in item.statuses)
    by_finding = Counter(
        f"{finding.category}:{finding.confidence}"
        for item in assessment.assessments
        for finding in item.findings
    )
    by_device = Counter(
        item.device_type.device_type if item.device_type else "none"
        for item in assessment.assessments
    )
    result: dict[str, Any] = {
        "import_sha256": assessment.import_sha256,
        "baseline_import_sha256": assessment.baseline_import_sha256,
        "snapshots": assessment.snapshots.model_dump(mode="json"),
        "inputs_missing": list(assessment.inputs_missing),
        "rule_versions": dict(sorted(assessment.rule_versions.items())),
        "coverage": dict(sorted(assessment.coverage.items())),
        "assets": len(assessment.assessments),
        "by_display_status": dict(sorted(by_display.items())),
        "by_status_earned": dict(sorted(by_status.items())),
        "findings": dict(sorted(by_finding.items())),
        "device_types": dict(sorted(by_device.items())),
    }
    if assets:
        result["notice"] = notice
        result["asset_details"] = [
            {
                "address": item.address,
                "display_status": item.display_status,
                "statuses": list(item.statuses),
                "device_type": item.device_type.model_dump(mode="json")
                if item.device_type
                else None,
                "findings": [finding.model_dump(mode="json") for finding in item.findings],
                "notes": list(item.notes),
            }
            for item in assessment.assessments
        ]
    return result


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        notice = read_notice() if args.assets else None
        assessment = run_assessment(args.import_id, use_baseline=not args.no_baseline)
        stored = save_assessment(assessment, clock=SystemClock()) if args.save else None
    except NetobsError as exc:
        _fail(exc.code, str(exc))
    except Exception:  # noqa: BLE001 -- fixed text only; never a path, address, or trace
        _fail("assessment_failed", "The assessment could not be completed.")
    output = summarize(assessment, assets=args.assets, notice=notice)
    if stored is not None:
        output["saved_generated_at"] = stored.generated_at.isoformat()
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
