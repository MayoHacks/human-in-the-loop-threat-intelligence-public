"""Count-only joins over hand-built fixture snapshots."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.publicdata.epss import parse_epss
from app.publicdata.kev import parse_kev
from app.publicdata.loader import list_snapshots
from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from app.publicdata.nvd import parse_nvd_page
from app.publicdata.summary import summarize

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "publicdata"


def _write_snapshot(root: Path, source: str, raw: bytes, at: datetime) -> None:
    digest = sha256_hex(raw)
    count: int
    dropped: tuple[str, ...]
    version: str | None
    source_date: date | None
    if source == "cisa_kev":
        parsed_kev = parse_kev(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_kev.entries), ()
        version, source_date = parsed_kev.catalog_version, parsed_kev.released
    elif source == "epss":
        parsed_epss = parse_epss(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_epss.scores), ()
        version, source_date = parsed_epss.model_version, parsed_epss.score_date
    else:
        parsed_nvd = parse_nvd_page(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_nvd.records), parsed_nvd.dropped_reasons
        version, source_date = None, None
    manifest = build_manifest(
        source=source,  # type: ignore[arg-type]
        source_url=f"https://fixture.invalid/{source}",
        file_name="format-fixture.bin",
        retrieved_at=at,
        data=raw,
        record_count=count,
        source_version=version,
        source_date=source_date,
        dropped_reasons=dropped,
    )
    directory = root / source / digest
    directory.mkdir(parents=True)
    (directory / "raw.bin").write_bytes(raw)
    (directory / "manifest.json").write_text(manifest_to_json(manifest), encoding="utf-8")


def test_summary_reports_source_metadata_dates_and_cross_source_counts(tmp_path: Path) -> None:
    now = datetime(2026, 10, 22, tzinfo=UTC)
    kev = json.loads((FIX / "kev_format_fixture.json").read_bytes())
    _write_snapshot(tmp_path, "cisa_kev", json.dumps(kev).encode(), now)

    older_epss = b"cve,epss,percentile\nCVE-0000-00002,0.2,0.3\n"
    latest_epss = b"cve,epss,percentile\nCVE-0000-00001,0.1,0.2\nCVE-0000-00004,0.3,0.4\n"
    _write_snapshot(tmp_path, "epss", older_epss, now - timedelta(days=1))
    _write_snapshot(tmp_path, "epss", latest_epss, now)

    nvd = json.loads((FIX / "nvd_format_fixture.json").read_bytes())
    nvd["totalResults"] = 2
    nvd["resultsPerPage"] = 1
    for start, cve in ((0, "CVE-0000-00003"), (1, "CVE-0000-00004")):
        page = dict(nvd, startIndex=start)
        page["vulnerabilities"] = [
            item for item in nvd["vulnerabilities"] if item["cve"]["id"] == cve
        ]
        _write_snapshot(
            tmp_path, "nvd_cve", json.dumps(page).encode(), now - timedelta(minutes=start)
        )

    result = summarize(tmp_path)

    assert result.sources["cisa_kev"].status == "present"
    assert result.sources["epss"].latest is not None
    assert result.sources["epss"].latest.record_count == 2
    assert result.sources["nvd_cve"].latest is not None
    assert result.sources["nvd_cve"].latest.dropped_record_count == 0
    assert result.kev_date_added_range is not None
    assert result.kev_date_added_range.earliest.isoformat() == "2000-01-02"
    assert result.kev_date_added_range.latest.isoformat() == "2000-01-04"
    assert result.kev_entries_with_epss_score == 1
    assert result.kev_entries_with_nvd_record == 1
    assert len(list_snapshots(tmp_path, "nvd_cve")) == 2


def test_empty_root_reports_sources_not_present_and_zero_joins(tmp_path: Path) -> None:
    missing_root = tmp_path / "empty"
    result = summarize(missing_root)

    assert all(item.status == "not present" for item in result.sources.values())
    assert result.kev_date_added_range is None
    assert result.kev_entries_with_epss_score == 0
    assert result.kev_entries_with_nvd_record == 0
    assert not missing_root.exists()
