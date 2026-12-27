import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.enums import (
    AffiliationStance,
    CorroborationStatus,
    EventCategory,
    EvidenceReliability,
)
from app.schemas.validators import reject_real_data_indicators
from app.scoring.rules import compute_assessment
from synthetic_data.generators.scenario_generator import generate_dataset
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_entity,
    make_evidence_item,
    make_observed_event,
)


@pytest.mark.parametrize(
    "text",
    [
        "Contact analyst.designate@example.com for details.",
        "Reach the duty desk at 555-123-4567.",
        "Reference identifier 123-45-6789 for this record.",
        "Configuration includes password: hunter2",
        "Set api_key=abcd1234 before continuing.",
    ],
)
def test_prohibited_patterns_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        reject_real_data_indicators(text)


@pytest.mark.parametrize(
    "text",
    [
        "Reporting indicates unusual activity near Solari Forward Operating Base.",
        "Task Force Amber Wolf conducted routine coordination near Northgate.",
    ],
)
def test_clean_fictional_text_passes(text: str) -> None:
    assert reject_real_data_indicators(text) == text


def test_schema_fields_reject_prohibited_text() -> None:
    with pytest.raises(ValidationError):
        make_entity(display_name="Contact test@example.com for more information")
    with pytest.raises(ValidationError):
        make_evidence_item(content="Credentials: password=hunter2")


def test_generator_output_never_trips_the_heuristic() -> None:
    for scenario in generate_dataset(seed=11, count=12):
        for entity in scenario.entities:
            reject_real_data_indicators(entity.display_name)
            if entity.description is not None:
                reject_real_data_indicators(entity.description)
        for evidence in scenario.evidence_items:
            reject_real_data_indicators(evidence.content)
        for event in scenario.observed_events:
            reject_real_data_indicators(event.summary)
        reject_real_data_indicators(scenario.assessment.narrative)


def test_scoring_engine_output_never_trips_the_heuristic() -> None:
    entity = make_entity(affiliation=AffiliationStance.ADVERSARIAL)
    event = make_observed_event(
        category=EventCategory.FORCE_PROTECTION_ANOMALY, entity_ids=[entity.entity_id]
    )
    evidence = [
        make_evidence_item(
            observed_event_id=event.event_id,
            reliability=EvidenceReliability.HIGH,
            corroboration_status=CorroborationStatus.CONTRADICTED,
        )
    ]
    assessment = compute_assessment(event, evidence, [], generated_at=SAMPLE_TIME)

    reject_real_data_indicators(assessment.narrative)
    reject_real_data_indicators(assessment.confidence.basis)
    reject_real_data_indicators(assessment.uncertainty.rationale)
    for gap in assessment.information_gaps:
        reject_real_data_indicators(gap)
    for factor in assessment.risk_factors:
        reject_real_data_indicators(factor.description)


# --- No committed text may carry a MAC address that could belong to a real device -----------------
# (ADR-0030, the MAC amendment of 2026-11-26, item 7). Real MACs are kept locally by default, so
# the repository must never hold one. Allowed: locally administered addresses, the ranges RFC 9542
# (which obsoletes RFC 7042, section 2.1.4) assigns for documentation, and the two placeholders.

_REPO = Path(__file__).resolve().parents[3]
_SCANNED = (
    "docs",
    "README.md",
    "backend/app",
    "backend/scripts",
    "backend/tests",
    "frontend/src",
)
_TEXT_SUFFIXES = {".py", ".md", ".ts", ".tsx", ".json", ".xml", ".csv", ".txt", ".yml", ".yaml"}
_MAC_SHAPED = re.compile(
    r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])"
)


def _is_allowed_committed_mac(mac: str) -> bool:
    text = mac.upper().replace("-", ":")
    first = int(text[:2], 16)
    return (
        bool(first & 0x02)  # locally administered
        or text.startswith("00:00:5E:00:53:")  # unicast documentation range
        or text.startswith("01:00:5E:90:10:")  # multicast documentation range
        or text in {"00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"}  # placeholders
    )


def _committed_text_files() -> list[Path]:
    files: list[Path] = []
    for entry in _SCANNED:
        root = _REPO / entry
        found = [root] if root.is_file() else sorted(root.rglob("*")) if root.is_dir() else []
        files.extend(
            path
            for path in found
            if path.is_file()
            and path.suffix in _TEXT_SUFFIXES
            and "node_modules" not in path.parts
            and "__pycache__" not in path.parts
        )
    return files


def test_the_committed_mac_scan_actually_reads_the_repository() -> None:
    files = _committed_text_files()
    names = {path.name for path in files}
    assert len(files) > 100  # a wrong root would otherwise let the scan pass over nothing
    assert {"safety-and-scope.md", "synthetic_nmap.xml", "deviation.py"} <= names


def test_no_committed_text_carries_a_mac_that_could_belong_to_a_real_device() -> None:
    offenders: list[str] = []
    for path in _committed_text_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in _MAC_SHAPED.finditer(text):
            if not _is_allowed_committed_mac(match.group(0)):
                # Name the file and line, never the value.
                line = text.count(chr(10), 0, match.start()) + 1
                offenders.append(f"{path.relative_to(_REPO).as_posix()}:{line}")
    assert offenders == []


def test_the_committed_mac_rule_distinguishes_real_looking_from_synthetic() -> None:
    assert _is_allowed_committed_mac("02:00:00:00:00:10")
    assert _is_allowed_committed_mac("00-00-5e-00-53-0A")
    assert _is_allowed_committed_mac("01:00:5E:90:10:01")
    assert _is_allowed_committed_mac("FF:FF:FF:FF:FF:FF")
    assert not _is_allowed_committed_mac(":".join(("00", "1A", "2B", "3C", "4D", "5E")))
    assert not _is_allowed_committed_mac(":".join(("00", "00", "5E", "00", "01", "01")))
