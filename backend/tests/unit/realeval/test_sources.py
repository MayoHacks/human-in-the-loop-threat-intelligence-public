"""Reading the validated snapshots for the evaluation (rules L6 and L9). Invented data only."""

import copy
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from app.publicdata.epss import parse_epss
from app.publicdata.kev import parse_kev
from app.publicdata.loader import PublicDatasetLoadError
from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from app.publicdata.nvd import parse_nvd_page
from app.publicdata.records import (
    NvdConfigNode,
    NvdConfiguration,
    NvdCpeMatch,
    NvdCveRecord,
)
from app.realeval.sources import (
    EpssLibrary,
    facts_from_record,
    iter_nvd_raw_pages,
    load_kev,
    load_nvd,
)

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "publicdata"
SHA = "d" * 64


def _write(root: Path, source: str, raw: bytes, retrieved_at: datetime) -> Path:
    digest = sha256_hex(raw)
    version: str | None = None
    source_date: date | None = None
    dropped: tuple[str, ...] = ()
    if source == "cisa_kev":
        parsed_kev = parse_kev(raw, snapshot_sha256=digest)
        count, version, source_date = (
            len(parsed_kev.entries),
            parsed_kev.catalog_version,
            parsed_kev.released,
        )
    elif source == "epss":
        parsed_epss = parse_epss(raw, snapshot_sha256=digest)
        count, version, source_date = (
            len(parsed_epss.scores),
            parsed_epss.model_version,
            parsed_epss.score_date,
        )
    else:
        parsed_nvd = parse_nvd_page(raw, snapshot_sha256=digest)
        count, dropped = len(parsed_nvd.records), parsed_nvd.dropped_reasons
    manifest = build_manifest(
        source=source,  # type: ignore[arg-type]
        source_url=f"https://fixture.invalid/{source}",
        file_name="fixture.bin",
        retrieved_at=retrieved_at,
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
    return directory


def _nvd_page(*records: tuple[str, str, float]) -> bytes:
    """A format-fixture NVD page with one record per ``(id, published, base score)``."""
    document = json.loads((FIX / "nvd_format_fixture.json").read_text("utf-8"))
    template = document["vulnerabilities"][0]
    items: list[dict[str, Any]] = []
    for cve_id, published, score in records:
        item = copy.deepcopy(template)
        item["cve"]["id"] = cve_id
        item["cve"]["published"] = published
        item["cve"]["lastModified"] = published
        item["cve"]["metrics"]["cvssMetricV31"][0]["cvssData"]["baseScore"] = score
        items.append(item)
    document["vulnerabilities"] = items
    document["totalResults"] = len(items)
    document["resultsPerPage"] = len(items)
    return json.dumps(document).encode()


def _kev_file(*entries: tuple[str, str], released: str = "2026-11-20T00:00:00.0000Z") -> bytes:
    document = json.loads((FIX / "kev_format_fixture.json").read_text("utf-8"))
    template = document["vulnerabilities"][0]
    items = []
    for cve_id, added in entries:
        item = copy.deepcopy(template)
        item["cveID"], item["dateAdded"] = cve_id, added
        items.append(item)
    document.update(vulnerabilities=items, count=len(items), dateReleased=released)
    document["catalogVersion"] = "0000.11.20"
    return json.dumps(document).encode()


def _epss_file(model: str, day: str, *rows: tuple[str, float]) -> bytes:
    lines = [
        "#FORMAT FIXTURE - invented rows",
        f"#model_version:{model},score_date:{day}T00:00:00Z",
        "cve,epss,percentile",
        *(f"{cve_id},{score:.5f},0.50000" for cve_id, score in rows),
    ]
    return ("\n".join(lines) + "\n").encode()


def _record(*matches: NvdCpeMatch, status: str | None = "Analyzed") -> NvdCveRecord:
    node = NvdConfigNode(matches=matches)
    return NvdCveRecord(
        snapshot_sha256=SHA,
        license_id="x",
        cve_id="CVE-0000-00001",
        published=datetime(2023, 5, 2, 23, 30, tzinfo=UTC),
        last_modified=datetime(2023, 5, 3, tzinfo=UTC),
        vuln_status=status,
        cvss_v31_base_score=6.5,
        configurations=(NvdConfiguration(nodes=(node,)),),
    )


def test_vendors_are_read_from_the_vulnerable_cpe_matches_in_both_cpe_forms() -> None:
    record = _record(
        NvdCpeMatch(criteria="cpe:2.3:a:Example_Vendor:widget:1.0:*:*:*:*:*:*:*", vulnerable=True),
        NvdCpeMatch(criteria="cpe:/a:other_vendor:thing:2", vulnerable=True),
        NvdCpeMatch(criteria="cpe:2.3:o:not_vulnerable:os:*:*:*:*:*:*:*:*", vulnerable=False),
        NvdCpeMatch(criteria="cpe:2.3:a:*:wildcard:*:*:*:*:*:*:*:*", vulnerable=True),
        NvdCpeMatch(criteria="cpe:2.3:a:-:dash:*:*:*:*:*:*:*:*", vulnerable=True),
        NvdCpeMatch(criteria="not a cpe", vulnerable=True),
    )
    facts = facts_from_record(record)
    assert facts.vendors == ("example_vendor", "other_vendor")  # lower-cased, sorted, no wildcards
    assert facts.cvss_v31_base_score == 6.5 and facts.rejected is False


def test_an_escaped_colon_in_a_cpe_does_not_split_the_vendor() -> None:
    record = _record(
        NvdCpeMatch(criteria=r"cpe:2.3:a:ven\:dor:prod:*:*:*:*:*:*:*:*", vulnerable=True)
    )
    assert facts_from_record(record).vendors == (r"ven\:dor",)


def test_the_published_date_is_the_utc_date_and_a_rejected_record_is_flagged() -> None:
    facts = facts_from_record(_record(status="Rejected"))
    assert facts.published == date(2023, 5, 2) and facts.rejected is True
    assert facts_from_record(_record(status=None)).rejected is False


def test_a_record_with_no_configurations_has_no_vendors() -> None:
    record = _record().model_copy(update={"configurations": ()})
    assert facts_from_record(record).vendors == ()


def test_load_kev_returns_the_added_dates_the_hash_and_the_catalog_version(tmp_path: Path) -> None:
    raw = _kev_file(("CVE-0000-00001", "2023-06-01"), ("CVE-0000-00002", "2023-07-15"))
    _write(tmp_path, "cisa_kev", raw, datetime(2026, 11, 22, tzinfo=UTC))
    kev = load_kev(tmp_path)
    assert kev.added == {"CVE-0000-00001": date(2023, 6, 1), "CVE-0000-00002": date(2023, 7, 15)}
    assert kev.sha256 == sha256_hex(raw)
    assert kev.catalog_version == "0000.11.20" and kev.released == date(2026, 11, 20)


def test_a_damaged_kev_snapshot_is_refused_not_read(tmp_path: Path) -> None:
    raw = _kev_file(("CVE-0000-00001", "2023-06-01"))
    directory = _write(tmp_path, "cisa_kev", raw, datetime(2026, 11, 22, tzinfo=UTC))
    (directory / "raw.bin").write_bytes(raw.replace(b"2023-06-01", b"2023-06-02"))  # rule L6
    with pytest.raises(PublicDatasetLoadError):
        load_kev(tmp_path)


def test_without_a_kev_or_nvd_snapshot_there_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(PublicDatasetLoadError):
        load_kev(tmp_path)
    with pytest.raises(PublicDatasetLoadError):
        load_nvd(tmp_path)


def test_the_newest_page_wins_when_a_cve_is_on_two_pages(tmp_path: Path) -> None:
    older = _nvd_page(
        ("CVE-0000-00001", "2023-05-02T10:00:00.000", 5.0),
        ("CVE-0000-00002", "2023-05-03T10:00:00.000", 4.0),
    )
    newer = _nvd_page(("CVE-0000-00001", "2023-05-02T10:00:00.000", 9.0))
    _write(tmp_path, "nvd_cve", older, datetime(2026, 11, 20, tzinfo=UTC))
    _write(tmp_path, "nvd_cve", newer, datetime(2026, 11, 21, tzinfo=UTC))
    view = load_nvd(tmp_path)
    assert set(view.facts) == {"CVE-0000-00001", "CVE-0000-00002"}
    assert view.facts["CVE-0000-00001"].cvss_v31_base_score == 9.0  # the newer copy
    assert view.facts["CVE-0000-00002"].cvss_v31_base_score == 4.0
    assert view.page_count == 2 and len(view.pages_digest) == 64


def test_the_same_pages_in_the_same_order_give_the_same_digest(tmp_path: Path) -> None:
    pages = [
        _nvd_page(("CVE-0000-00001", "2023-05-02T10:00:00.000", 5.0)),
        _nvd_page(("CVE-0000-00002", "2023-05-03T10:00:00.000", 6.0)),
    ]
    first, second = tmp_path / "a", tmp_path / "b"
    for root in (first, second):
        for position, page in enumerate(pages):
            _write(root, "nvd_cve", page, datetime(2026, 11, 20 + position, tzinfo=UTC))
    assert load_nvd(first).pages_digest == load_nvd(second).pages_digest


def test_the_digest_changes_when_overlapping_pages_are_read_in_the_other_order(
    tmp_path: Path,
) -> None:
    """Two pages hold different versions of one CVE, so which was fetched last decides the facts.

    The digest must tell the two datasets apart, or the recorded inputs would not identify the
    result."""
    low = _nvd_page(("CVE-0000-00001", "2023-05-02T10:00:00.000", 3.0))
    high = _nvd_page(("CVE-0000-00001", "2023-05-02T10:00:00.000", 9.0))
    first, second = tmp_path / "a", tmp_path / "b"
    for root, order in ((first, (low, high)), (second, (high, low))):
        for position, page in enumerate(order):
            _write(root, "nvd_cve", page, datetime(2026, 11, 20 + position, tzinfo=UTC))
    one, two = load_nvd(first), load_nvd(second)
    assert one.facts["CVE-0000-00001"].cvss_v31_base_score == 9.0  # the page fetched last wins
    assert two.facts["CVE-0000-00001"].cvss_v31_base_score == 3.0
    assert one.page_count == two.page_count == 2
    assert one.pages_digest != two.pages_digest


def test_raw_pages_are_yielded_after_their_hash_is_checked(tmp_path: Path) -> None:
    raw = _nvd_page(("CVE-0000-00001", "2023-05-02T10:00:00.000", 5.0))
    directory = _write(tmp_path, "nvd_cve", raw, datetime(2026, 11, 20, tzinfo=UTC))
    assert list(iter_nvd_raw_pages(tmp_path)) == [raw]
    (directory / "raw.bin").write_bytes(raw + b" ")
    with pytest.raises(PublicDatasetLoadError):
        list(iter_nvd_raw_pages(tmp_path))


def test_epss_snapshots_are_placed_by_score_date_with_their_model_version(tmp_path: Path) -> None:
    later = _epss_file("v2025.03.17", "2025-04-02", ("CVE-0000-00001", 0.4))
    earlier = _epss_file(
        "v2023.03.07", "2023-05-02", ("CVE-0000-00001", 0.1), ("CVE-0000-00002", 0.2)
    )
    _write(tmp_path, "epss", later, datetime(2026, 11, 22, tzinfo=UTC))
    _write(tmp_path, "epss", earlier, datetime(2026, 11, 22, 1, tzinfo=UTC))
    library = EpssLibrary(tmp_path)
    refs = library.refs()
    assert [ref.score_date for ref in refs] == [date(2023, 5, 2), date(2025, 4, 2)]
    assert [ref.model_version for ref in refs] == ["v2023.03.07", "v2025.03.17"]
    assert library.scores(refs[0]) == {"CVE-0000-00001": 0.1, "CVE-0000-00002": 0.2}
    assert library.scores(refs[1]) == {"CVE-0000-00001": 0.4}
    assert library.scores(refs[1]) == {"CVE-0000-00001": 0.4}  # the latest table is kept
    assert library.undated == 0


def test_an_epss_ref_that_is_not_in_the_library_is_refused(tmp_path: Path) -> None:
    from app.realeval.records import EpssRef

    library = EpssLibrary(tmp_path)
    assert library.refs() == ()
    with pytest.raises(PublicDatasetLoadError):
        library.scores(EpssRef("e" * 64, date(2023, 5, 2), None))
