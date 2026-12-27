"""The report starts with the canonical disclosure and includes the complete data notice."""

import json
import re
from pathlib import Path

import pytest

from app.realeval.report import (
    DATA_NOTICE_TEXT,
    DISCLOSURE_TEXT,
    _coverage_cell,
    render_report,
    write_result,
)

_REPO = Path(__file__).resolve().parents[4]


def _canonical_block(path: Path, pattern: str) -> str:
    match = re.search(pattern, path.read_text(encoding="utf-8"), flags=re.DOTALL)
    assert match is not None
    return match.group(1).strip("\n")


def test_disclosure_constant_matches_its_canonical_document_exactly() -> None:
    document = _REPO / "docs" / "real-evaluation-disclosure.md"
    canonical = _canonical_block(document, r"```text\n(.*?)\n```")
    assert canonical == DISCLOSURE_TEXT


def test_data_notice_constant_matches_the_whole_canonical_notice_exactly() -> None:
    document = _REPO / "docs" / "data-notices.md"
    canonical = _canonical_block(
        document,
        r"## The notice \(canonical\)\s+```text\n(.*?)\n```",
    )
    assert canonical == DATA_NOTICE_TEXT


def test_rendered_report_opens_with_disclosure_then_the_full_notice() -> None:
    report = render_report(
        {
            "reproducibility_hash": "a" * 64,
            "leak_scan_status": "passed",
            "inputs": {"epss_sha256s": []},
            "horizons": [],
        }
    )
    assert report.startswith(f"{DISCLOSURE_TEXT}\n\n{DATA_NOTICE_TEXT}\n\n")
    assert "CVE Program license" in report


def test_coverage_table_shows_both_label_rates_and_flags_large_gaps() -> None:
    coverage = _coverage_cell(
        [
            {
                "feature": "cvss_v31_base_score",
                "positives_present": 9,
                "positives_total": 10,
                "positive_rate": 0.9,
                "negatives_present": 5,
                "negatives_total": 10,
                "negative_rate": 0.5,
                "gap": 0.4,
                "gap_over_10pp": True,
            }
        ]
    )
    assert "positive 9/10 (0.9000)" in coverage
    assert "negative 5/10 (0.5000)" in coverage
    assert "**GAP >10 pp**" in coverage
    assert "|" not in coverage


def test_result_file_is_deterministic_and_never_overwrites_an_existing_result(
    tmp_path: Path,
) -> None:
    result: dict[str, object] = {
        "reproducibility_hash": "b" * 64,
        "leak_scan_status": "passed",
        "inputs": {"epss_sha256s": []},
        "horizons": [],
    }
    destination = write_result(tmp_path, result)
    content = destination.read_text(encoding="utf-8")
    decoded = json.loads(content)
    report_path = destination.with_suffix(".md")
    assert report_path.read_text(encoding="utf-8").startswith(DISCLOSURE_TEXT)
    assert "report_markdown" not in decoded
    assert "CVE-0000-" not in content
    assert "CVE-0000-" not in report_path.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_result(tmp_path, result)
