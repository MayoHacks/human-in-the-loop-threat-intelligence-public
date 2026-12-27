"""Parser tests for the three public sources: invented format fixtures and in-memory cases."""

import copy
import gzip
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from app.publicdata._common import ParseLimits
from app.publicdata.epss import parse_epss
from app.publicdata.errors import (
    InvalidSnapshotError,
    PublicDataError,
    SnapshotTooLargeError,
    TooManyRecordsError,
)
from app.publicdata.kev import parse_kev
from app.publicdata.manifest import (
    build_manifest,
    manifest_from_json,
    manifest_to_json,
    sha256_hex,
)
from app.publicdata.nvd import parse_nvd_page

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "publicdata"
HASH = "a" * 64


def _kev_doc() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((FIX / "kev_format_fixture.json").read_text("utf-8"))
    return doc


def _kev_bytes(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc).encode("utf-8")


# ---------------- KEV ----------------


def test_kev_fixture_parses() -> None:
    parsed = parse_kev((FIX / "kev_format_fixture.json").read_bytes(), snapshot_sha256=HASH)
    assert parsed.catalog_version == "0000.00.00"
    assert parsed.released == date(2000, 1, 1)
    ids = [e.cve_id for e in parsed.entries]
    assert ids == ["CVE-0000-00001", "CVE-0000-00002", "CVE-0000-00003"]
    first, second, third = parsed.entries
    assert first.due_date == date(2000, 1, 23) and first.cwes == ("CWE-0",)
    # an empty dueDate and an empty notes string are read as absent
    assert second.due_date is None and second.notes is None
    assert third.cwes == () and third.known_ransomware_campaign_use is None
    for entry in parsed.entries:
        assert entry.data_origin == "public_dataset" and entry.source == "cisa_kev"
        assert entry.is_derived is True and entry.snapshot_sha256 == HASH
        assert entry.license_id == "CC0-1.0"


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (lambda d: d["vulnerabilities"][0].pop("cveID"), "bad_cveID"),
        (lambda d: d["vulnerabilities"][0].update(cveID="not-a-cve"), "bad_cveID"),
        (lambda d: d["vulnerabilities"][0].pop("dueDate"), "missing_dueDate"),
        (lambda d: d["vulnerabilities"][0].update(dateAdded="yesterday"), "bad_dateAdded"),
        (lambda d: d["vulnerabilities"][0].update(product=""), "bad_product"),
        (lambda d: d["vulnerabilities"][0].update(cwes="CWE-1"), "bad_cwes"),
        (lambda d: d.update(count=2), "count_mismatch"),
        (lambda d: d.update(count="3"), "bad_count"),
        (lambda d: d["vulnerabilities"][1].update(cveID="CVE-0000-00001"), "duplicate_cveID"),
        (lambda d: d.pop("catalogVersion"), "bad_catalogVersion"),
        (lambda d: d.update(vulnerabilities={}), "bad_vulnerabilities"),
    ],
)
def test_kev_rejects_malformed(mutate, reason: str) -> None:  # type: ignore[no-untyped-def]
    doc = copy.deepcopy(_kev_doc())
    mutate(doc)
    with pytest.raises(InvalidSnapshotError) as exc:
        parse_kev(_kev_bytes(doc), snapshot_sha256=HASH)
    assert exc.value.reason == reason


def test_kev_rejects_non_json_and_non_object() -> None:
    for bad in (b"not json", b"[1, 2]", b"\xff\xfe"):
        with pytest.raises(InvalidSnapshotError):
            parse_kev(bad, snapshot_sha256=HASH)


def test_kev_limits() -> None:
    data = (FIX / "kev_format_fixture.json").read_bytes()
    with pytest.raises(SnapshotTooLargeError):
        parse_kev(data, snapshot_sha256=HASH, limits=ParseLimits(max_bytes=10))
    with pytest.raises(TooManyRecordsError):
        parse_kev(data, snapshot_sha256=HASH, limits=ParseLimits(max_records=2))


def test_error_messages_never_echo_file_content() -> None:
    doc = _kev_doc()
    doc["vulnerabilities"][0]["cveID"] = "SECRET-TOKEN-VALUE"
    with pytest.raises(PublicDataError) as exc:
        parse_kev(_kev_bytes(doc), snapshot_sha256=HASH)
    assert "SECRET-TOKEN-VALUE" not in str(exc.value)


# ---------------- EPSS ----------------


def test_epss_fixture_parses_with_header_comment() -> None:
    parsed = parse_epss((FIX / "epss_format_fixture.csv").read_bytes(), snapshot_sha256=HASH)
    assert parsed.model_version == "v0000.00.00" and parsed.score_date == date(2000, 1, 2)
    assert [s.cve_id for s in parsed.scores][:2] == ["CVE-0000-00001", "CVE-0000-00002"]
    assert parsed.scores[1].epss == 0.97 and parsed.scores[3].percentile == 1.0
    for score in parsed.scores:
        assert score.model_version == "v0000.00.00" and score.score_date == date(2000, 1, 2)
    assert all(s.source == "epss" and s.data_origin == "public_dataset" for s in parsed.scores)


def test_epss_without_comment_and_gzipped() -> None:
    text = b"cve,epss,percentile\nCVE-0000-00009,0.5,0.5\n"
    plain = parse_epss(text, snapshot_sha256=HASH)
    assert plain.model_version is None and plain.score_date is None and len(plain.scores) == 1
    zipped = parse_epss(gzip.compress(text), snapshot_sha256=HASH)
    assert zipped.scores == plain.scores


@pytest.mark.parametrize(
    "body,reason",
    [
        (b"cve,score,percentile\nCVE-0000-00001,0.1,0.1\n", "bad_header"),
        (b"cve,epss,percentile\nCVE-0000-00001,0.1\n", "bad_row"),
        (b"cve,epss,percentile\nnot-a-cve,0.1,0.1\n", "bad_cve"),
        (b"cve,epss,percentile\nCVE-0000-00001,1.5,0.1\n", "bad_epss"),
        (b"cve,epss,percentile\nCVE-0000-00001,0.1,-0.1\n", "bad_percentile"),
        (b"cve,epss,percentile\nCVE-0000-00001,abc,0.1\n", "bad_epss"),
        (b"cve,epss,percentile\nCVE-0000-00001,nan,0.1\n", "bad_epss"),
        (b"cve,epss,percentile\nCVE-0000-00001,0.1,0.1\nCVE-0000-00001,0.2,0.2\n", "duplicate_cve"),
        (b"", "empty"),
        (b"\xff\xfe\x00", "not_utf8"),
    ],
)
def test_epss_rejects_malformed(body: bytes, reason: str) -> None:
    with pytest.raises(InvalidSnapshotError) as exc:
        parse_epss(body, snapshot_sha256=HASH)
    assert exc.value.reason == reason


def test_epss_gzip_bomb_and_row_limits() -> None:
    bomb = gzip.compress(b"cve,epss,percentile\n" + b"x" * 5_000)
    with pytest.raises(SnapshotTooLargeError):
        parse_epss(bomb, snapshot_sha256=HASH, limits=ParseLimits(max_bytes=1_000))
    with pytest.raises(InvalidSnapshotError):
        parse_epss(b"\x1f\x8bnot really gzip", snapshot_sha256=HASH)
    rows = b"cve,epss,percentile\n" + b"".join(
        f"CVE-0000-{i:05d},0.1,0.1\n".encode() for i in range(1, 6)
    )
    with pytest.raises(TooManyRecordsError):
        parse_epss(rows, snapshot_sha256=HASH, limits=ParseLimits(max_records=3))


# ---------------- NVD ----------------


def _nvd_doc() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((FIX / "nvd_format_fixture.json").read_text("utf-8"))
    return doc


def test_nvd_fixture_parses_into_derived_records() -> None:
    parsed = parse_nvd_page((FIX / "nvd_format_fixture.json").read_bytes(), snapshot_sha256=HASH)
    assert parsed.total_results == 3 and parsed.dropped_reasons == ()
    first, second, third = parsed.records
    assert first.description_en and first.description_en.startswith("FORMAT FIXTURE")
    assert first.cvss_v31_base_score == 7.5 and first.cvss_v31_severity == "HIGH"
    assert first.cwes == ("CWE-0",)
    # the ftp URL is not kept
    assert first.reference_urls == ("https://example.invalid/advisory/1",)
    assert first.published == datetime(2000, 1, 1, 10, 0, tzinfo=UTC)  # naive read as UTC
    assert second.cvss_v31_base_score is None and second.cwes == () and second.reference_urls == ()
    assert third.description_en is None
    for rec in parsed.records:
        assert rec.is_derived and rec.source == "nvd_cve" and rec.data_origin == "public_dataset"


def test_nvd_drops_bad_records_with_fixed_reasons_and_keeps_the_rest() -> None:
    doc = copy.deepcopy(_nvd_doc())
    doc["vulnerabilities"][0]["cve"]["id"] = "bogus"
    doc["vulnerabilities"][1]["cve"]["published"] = "not a date"
    doc["vulnerabilities"].append({"cve": copy.deepcopy(doc["vulnerabilities"][2]["cve"])})
    doc["vulnerabilities"].append("garbage")
    parsed = parse_nvd_page(json.dumps(doc).encode(), snapshot_sha256=HASH)
    assert [r.cve_id for r in parsed.records] == ["CVE-0000-00003"]
    assert sorted(parsed.dropped_reasons) == sorted(
        ["bad_id", "bad_published", "duplicate_id", "record_not_object"]
    )
    assert "bogus" not in " ".join(parsed.dropped_reasons)


def test_nvd_rejects_wrong_page_shape_and_limits() -> None:
    for bad in (b"[]", b'{"vulnerabilities": "x"}', b"nope"):
        with pytest.raises(InvalidSnapshotError):
            parse_nvd_page(bad, snapshot_sha256=HASH)
    data = (FIX / "nvd_format_fixture.json").read_bytes()
    with pytest.raises(TooManyRecordsError):
        parse_nvd_page(data, snapshot_sha256=HASH, limits=ParseLimits(max_records=2))
    with pytest.raises(SnapshotTooLargeError):
        parse_nvd_page(data, snapshot_sha256=HASH, limits=ParseLimits(max_bytes=5))


# ---------------- manifest ----------------


def test_manifest_hashes_raw_bytes_and_round_trips_canonically() -> None:
    data = (FIX / "kev_format_fixture.json").read_bytes()
    parsed = parse_kev(data, snapshot_sha256=sha256_hex(data))
    manifest = build_manifest(
        source="cisa_kev",
        source_url="https://example.invalid/kev.json",
        file_name="kev_format_fixture.json",
        retrieved_at=datetime(2000, 1, 6, tzinfo=UTC),
        data=data,
        record_count=len(parsed.entries),
        source_version=parsed.catalog_version,
        source_date=parsed.released,
    )
    assert manifest.sha256 == sha256_hex(data) and manifest.size_bytes == len(data)
    assert manifest.record_count == 3 and manifest.license_id == "CC0-1.0"
    assert manifest.notice_id == "data-notices-v2" and manifest.dropped_record_count == 0
    text = manifest_to_json(manifest)
    assert text.endswith("\n") and manifest_to_json(manifest_from_json(text)) == text


def test_manifest_records_dropped_reasons_not_content() -> None:
    manifest = build_manifest(
        source="nvd_cve",
        source_url="https://example.invalid/nvd",
        file_name="page.json",
        retrieved_at=datetime(2000, 1, 6, tzinfo=UTC),
        data=b"{}",
        record_count=1,
        dropped_reasons=("bad_id", "duplicate_id"),
    )
    assert manifest.dropped_record_count == 2
    assert manifest.dropped_reasons == ("bad_id", "duplicate_id")


def test_naive_retrieved_at_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_manifest(
            source="epss",
            source_url="https://example.invalid/epss",
            file_name="e.csv.gz",
            retrieved_at=datetime(2000, 1, 6),  # naive
            data=b"x",
            record_count=0,
        )


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("descriptions", 42, "bad_descriptions"),
        ("references", "x", "bad_references"),
        ("weaknesses", 7, "bad_weaknesses"),
        ("metrics", [], "bad_metrics"),
    ],
)
def test_nvd_malformed_nested_collections_drop_only_that_record(
    field: str, value: object, reason: str
) -> None:
    doc = copy.deepcopy(_nvd_doc())
    doc["vulnerabilities"][0]["cve"][field] = value
    parsed = parse_nvd_page(json.dumps(doc).encode(), snapshot_sha256=HASH)
    assert [r.cve_id for r in parsed.records] == ["CVE-0000-00002", "CVE-0000-00003"]
    assert parsed.dropped_reasons == (reason,)


def test_nvd_malformed_inner_collections_do_not_abort_the_page() -> None:
    doc = copy.deepcopy(_nvd_doc())
    doc["vulnerabilities"][0]["cve"]["metrics"] = {"cvssMetricV31": 5}
    doc["vulnerabilities"][1]["cve"]["weaknesses"] = [{"description": 3}]
    parsed = parse_nvd_page(json.dumps(doc).encode(), snapshot_sha256=HASH)
    assert [r.cve_id for r in parsed.records] == ["CVE-0000-00003"]
    assert sorted(parsed.dropped_reasons) == ["bad_cvssMetricV31", "bad_description"]


def test_epss_corrupt_deflate_payload_is_a_snapshot_error_not_a_zlib_error() -> None:
    good = bytearray(gzip.compress(b"cve,epss,percentile\n" + b"CVE-0000-00001,0.1,0.1\n" * 50))
    for i in range(12, len(good) - 8):
        good[i] = 0xFF  # a valid gzip header and trailer around a corrupt DEFLATE body
    with pytest.raises(PublicDataError):
        parse_epss(bytes(good), snapshot_sha256=HASH)
