"""Phase 19A's disk-backed index: all records and addresses below are invented fixtures."""

import ast
import hashlib
import json
import time
import tracemalloc
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.netobs.assess import prebuilt_index, runner
from app.netobs.assess.prebuilt_index import (
    PrebuiltIndexError,
    build_vulnerability_index,
    load_prebuilt_data,
    nvd_shard_for_name,
)
from app.netobs.assess.records import ImportAssessment
from app.netobs.records import ImportedObservations
from app.publicdata.epss import parse_epss
from app.publicdata.kev import parse_kev
from app.publicdata.loader import list_snapshots, load_latest, load_snapshot
from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from app.publicdata.nvd import parse_nvd_page
from app.publicdata.records import SnapshotManifest
from scripts import summarize_public_dataset

from .factories import HASH_A, imported, svc
from .test_matching import _cpe

_NOW = datetime(2026, 11, 22, tzinfo=UTC)
_NVD_CPE = "cpe:2.3:a:examplevendor:exampled"


def _nvd_match(version: str, **bounds: str) -> dict[str, object]:
    return {"criteria": f"{_NVD_CPE}:{version}:*:*:*:*:*:*", "vulnerable": True, **bounds}


def _record(
    cve_id: str,
    *,
    matches: list[dict[str, object]] | None = None,
    status: str = "Analyzed",
    unreadable: bool = False,
    affected: bool = False,
) -> dict[str, object]:
    cve: dict[str, object] = {
        "id": cve_id,
        "published": "2000-01-01T00:00:00.000Z",
        "lastModified": "2000-01-02T00:00:00.000Z",
        "vulnStatus": status,
        "descriptions": [{"lang": "en", "value": "FORMAT FIXTURE: invented."}],
    }
    if unreadable:
        cve["configurations"] = "not-a-list"
    elif matches:
        cve["configurations"] = [
            {"operator": "OR", "nodes": [{"operator": "OR", "cpeMatch": matches}]}
        ]
    if affected:
        cve["affected"] = [
            {
                "source": "fixture.invalid",
                "affectedData": [
                    {
                        "vendor": "ExampleVendor",
                        "product": "ExampleD",
                        "versions": [
                            {
                                "version": "1.0",
                                "lessThan": "2.0",
                                "status": "affected",
                                "versionType": "custom",
                            }
                        ],
                    }
                ],
            }
        ]
    return {"cve": cve}


def _nvd_page(records: list[dict[str, object]]) -> bytes:
    return json.dumps(
        {
            "resultsPerPage": len(records),
            "startIndex": 0,
            "totalResults": len(records),
            "format": "NVD_CVE",
            "version": "2.0",
            "timestamp": "2000-01-02T00:00:00.000Z",
            "vulnerabilities": records,
        },
        separators=(",", ":"),
    ).encode()


def _kev_raw(
    ids: tuple[str, ...] = ("CVE-0000-00011", "CVE-0000-00012", "CVE-0000-00015"),
) -> bytes:
    entries = [
        {
            "cveID": cve_id,
            "vendorProject": "ExampleVendor",
            "product": "ExampleD",
            "vulnerabilityName": "FORMAT FIXTURE: invented.",
            "dateAdded": "2000-01-02",
            "dueDate": "",
            "shortDescription": "FORMAT FIXTURE: invented.",
            "requiredAction": "FORMAT FIXTURE: invented.",
        }
        for cve_id in ids
    ]
    return json.dumps(
        {
            "title": "FORMAT FIXTURE",
            "catalogVersion": "0000.00.00",
            "dateReleased": "2000-01-02T00:00:00Z",
            "count": len(entries),
            "vulnerabilities": entries,
        },
        separators=(",", ":"),
    ).encode()


def _epss_raw(extra_id: str | None = None) -> bytes:
    ids = ["CVE-0000-00012", "CVE-0000-00013"]
    if extra_id:
        ids.append(extra_id)
    rows = [
        "#FORMAT FIXTURE",
        "#model_version:v0000.00.00,score_date:2000-01-02T00:00:00Z",
        "cve,epss,percentile",
    ]
    rows.extend(f"{cve_id},0.97000,0.99900" for cve_id in ids)
    return ("\n".join(rows) + "\n").encode()


def _write_snapshot(
    root: Path, source: str, raw: bytes, retrieved_at: datetime
) -> SnapshotManifest:
    digest = sha256_hex(raw)
    dropped: tuple[str, ...]
    version: str | None
    source_date: date | None
    if source == "cisa_kev":
        parsed = parse_kev(raw, snapshot_sha256=digest)
        count, dropped = len(parsed.entries), ()
        version, source_date = parsed.catalog_version, parsed.released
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
    return manifest


def _write_acceptance_snapshots(root: Path) -> None:
    old_duplicate = _record("CVE-0000-00009", matches=[_nvd_match("1.5")])
    _write_snapshot(root, "nvd_cve", _nvd_page([old_duplicate]), _NOW - timedelta(days=1))
    tie = _record(
        "CVE-0000-00015",
        matches=[
            _nvd_match("1.5"),
            _nvd_match("*", versionStartIncluding="1.0", versionEndExcluding="2.0"),
        ],
    )
    newer_duplicate = _record("CVE-0000-00009", matches=[_nvd_match("2.0")])
    records = [
        newer_duplicate,
        _record("CVE-0000-00010", status="Rejected", matches=[_nvd_match("1.5")]),
        _record("CVE-0000-00011", unreadable=True, affected=True),
        _record("CVE-0000-00012", matches=[_nvd_match("1.5")]),
        _record(
            "CVE-0000-00013",
            matches=[_nvd_match("*", versionStartIncluding="1.0", versionEndExcluding="2.0")],
        ),
        _record("CVE-0000-00014", matches=[_nvd_match("*")]),
        tie,
        _record("CVE-0000-00016"),
    ]
    _write_snapshot(root, "nvd_cve", _nvd_page(records), _NOW)
    _write_snapshot(root, "cisa_kev", _kev_raw(), _NOW)
    _write_snapshot(root, "epss", _epss_raw("CVE-0000-00018"), _NOW)


def _current() -> ImportedObservations:
    address = "192.0.2.10"
    return imported(
        [address],
        [
            svc(
                address,
                "tcp",
                8080,
                name="http",
                product="ExampleD",
                version="1.5",
                cpes=(_cpe("1.5"),),
            )
        ],
    )


def _assessment(monkeypatch: pytest.MonkeyPatch, root: Path) -> ImportAssessment:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    monkeypatch.setattr(runner, "load_import", lambda _id, _root=None: _current())
    monkeypatch.setattr(runner, "current_baseline", lambda _root=None: None)
    return runner.run_assessment(HASH_A, snapshot_root=root)


def _without_index_coverage(result: ImportAssessment) -> ImportAssessment:
    return result.model_copy(
        update={
            "coverage": {
                key: value
                for key, value in result.coverage.items()
                if key not in {"nvd_pages_read", "index_prebuilt"}
            }
        }
    )


def _listed_shard_files(root: Path, key: str) -> set[str]:
    return {path.name for path in (root / "index").glob(f"nvd-{key}-*.jsonl")}


def test_current_prebuilt_assessment_is_field_equal_to_uncached_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_acceptance_snapshots(tmp_path)
    uncached = _assessment(monkeypatch, tmp_path)
    summary = build_vulnerability_index(tmp_path)
    cached = _assessment(monkeypatch, tmp_path)

    assert _without_index_coverage(cached) == _without_index_coverage(uncached)
    assert uncached.coverage["nvd_pages_read"] == 2
    assert uncached.coverage["index_prebuilt"] == 0
    assert cached.coverage["nvd_pages_read"] == 0
    assert cached.coverage["index_prebuilt"] == 1
    assert summary.nvd_records_seen == 8
    assert summary.nvd_records_skipped_rejected == 1
    assert summary.nvd_records_without_usable_data == 1
    assert summary.kev_entries == 3
    findings = [finding for item in cached.assessments for finding in item.findings]
    assert any(finding.category == "epss_high" for finding in findings)
    assert any(
        finding.category == "kev_name_match" and "cve:CVE-0000-00011" in finding.evidence
        for finding in findings
    )
    assert not any("cve:CVE-0000-00009" in finding.evidence for finding in findings)
    tie = next(f for f in findings if "cve:CVE-0000-00015" in f.evidence)
    assert "match:exact:1.5" in tie.evidence


def test_a_very_long_product_name_is_indexed_and_found(tmp_path: Path) -> None:
    """Regression: a real NVD record listed hundreds of device models as one product name, and
    an invented 256-character cap made the whole build fail. Names have no cap; the index keeps
    them."""
    long_product = "affected_device_model_" + ",_".join(f"fx{n:04d}" for n in range(80))
    assert len(long_product) > 400
    record = _record("CVE-0000-00020")
    cve = record["cve"]
    assert isinstance(cve, dict)
    cve["affected"] = [
        {
            "source": "fixture.invalid",
            "affectedData": [
                {
                    "vendor": "ExampleVendor",
                    "product": long_product,
                    "versions": [
                        {
                            "version": "1.0",
                            "lessThan": "2.0",
                            "status": "affected",
                            "versionType": "custom",
                        }
                    ],
                }
            ],
        }
    ]
    _write_snapshot(tmp_path, "nvd_cve", _nvd_page([record]), _NOW)

    summary = build_vulnerability_index(tmp_path)

    assert summary.nvd_records_seen == 1
    key = ("examplevendor", long_product.lower().replace(" ", "_"))
    loaded = load_prebuilt_data(
        tmp_path,
        nvd_manifests=list_snapshots(tmp_path, "nvd_cve"),
        kev_manifests=(),
        epss_manifests=(),
        wanted=frozenset({key}),
    )
    assert loaded.nvd_index is not None
    assert [match.cve_id for match in loaded.nvd_index.lookup(*key)] == ["CVE-0000-00020"]


def test_build_is_idempotent_and_a_new_keV_or_epss_snapshot_reuses_nvd(
    tmp_path: Path,
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    index_dir = tmp_path / "index"
    first_manifest = (index_dir / "manifest.json").read_bytes()
    first_shards = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in index_dir.glob("nvd-*.jsonl")
    }

    second = build_vulnerability_index(tmp_path)
    assert second.nvd_reused and second.kev_reused and second.epss_reused
    assert (index_dir / "manifest.json").read_bytes() == first_manifest
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in index_dir.glob("nvd-*.jsonl")
    } == first_shards

    _write_snapshot(tmp_path, "cisa_kev", _kev_raw(("CVE-0000-00012",)), _NOW + timedelta(days=1))
    _write_snapshot(tmp_path, "epss", _epss_raw("CVE-0000-00017"), _NOW + timedelta(days=1))
    refreshed = build_vulnerability_index(tmp_path)
    assert refreshed.nvd_reused
    assert not refreshed.kev_reused and not refreshed.epss_reused
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in index_dir.glob("nvd-*.jsonl")
    } == first_shards


def test_failed_rebuild_keeps_the_previous_index_and_cleans_staging(tmp_path: Path) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    index_dir = tmp_path / "index"
    previous_manifest = (index_dir / "manifest.json").read_bytes()
    _write_snapshot(
        tmp_path,
        "nvd_cve",
        _nvd_page([_record("CVE-0000-00020", matches=[_nvd_match("1.5")])]),
        _NOW + timedelta(days=1),
    )
    latest_nvd = list_snapshots(tmp_path, "nvd_cve")[0]
    raw_path = tmp_path / "nvd_cve" / latest_nvd.sha256 / "raw.bin"
    raw_path.write_bytes(raw_path.read_bytes() + b"corrupt")

    with pytest.raises(PrebuiltIndexError):
        build_vulnerability_index(tmp_path)

    assert (index_dir / "manifest.json").read_bytes() == previous_manifest
    assert not list(tmp_path.glob(".index-stage-*"))


def test_nvd_refresh_rebuilds_nvd_and_full_epss_cache_keeps_new_matchable_score(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    records = [_record("CVE-0000-00018", matches=[_nvd_match("1.5")])]
    _write_snapshot(tmp_path, "nvd_cve", _nvd_page(records), _NOW + timedelta(days=1))
    # The full EPSS cache is keyed only by its own snapshot, so this NVD-only refresh keeps it.
    summary = build_vulnerability_index(tmp_path)
    indexed = _assessment(monkeypatch, tmp_path)
    backup = tmp_path / "index-refresh-backup"
    (tmp_path / "index").rename(backup)
    uncached = _assessment(monkeypatch, tmp_path)
    backup.rename(tmp_path / "index")
    assert not summary.nvd_reused
    assert summary.epss_reused
    assert indexed.coverage["nvd_pages_read"] == 0
    assert _without_index_coverage(indexed) == _without_index_coverage(uncached)
    assert any(
        finding.category == "epss_high" and "cve:CVE-0000-00018" in finding.evidence
        for item in indexed.assessments
        for finding in item.findings
    )


def test_changed_nvd_snapshot_falls_back_until_rebuilt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    _write_snapshot(
        tmp_path,
        "nvd_cve",
        _nvd_page([_record("CVE-0000-00019", matches=[_nvd_match("1.5")])]),
        _NOW + timedelta(days=1),
    )

    result = _assessment(monkeypatch, tmp_path)

    assert result.coverage["index_prebuilt"] == 0
    assert result.coverage["nvd_pages_read"] == 3


def test_digest_change_and_corrupt_shard_fall_back_without_using_nvd_index(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    before = _assessment(monkeypatch, tmp_path)
    index_manifest = json.loads((tmp_path / "index" / "manifest.json").read_text("utf-8"))
    key = index_manifest["nvd"]["key"]
    shard = (
        tmp_path
        / "index"
        / f"nvd-{key}-{nvd_shard_for_name('examplevendor', 'exampled'):03d}.jsonl"
    )
    shard.write_bytes(shard.read_bytes() + b"truncated")

    after_corruption = _assessment(monkeypatch, tmp_path)
    assert after_corruption.coverage["index_prebuilt"] == 0
    assert after_corruption.coverage["nvd_pages_read"] == 2
    assert _without_index_coverage(after_corruption) == _without_index_coverage(before)

    build_vulnerability_index(tmp_path)
    original_digest = prebuilt_index._source_digests
    monkeypatch.setattr(prebuilt_index, "_source_digests", lambda: ("0" * 64, "1" * 64))
    stale = _assessment(monkeypatch, tmp_path)
    assert stale.coverage["index_prebuilt"] == 0
    assert stale.coverage["nvd_pages_read"] == 2
    monkeypatch.setattr(prebuilt_index, "_source_digests", original_digest)


def test_snapshot_loader_and_summary_command_ignore_the_index_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)

    manifests = list_snapshots(tmp_path, "nvd_cve")
    loaded = load_snapshot(tmp_path, "nvd_cve", manifests[0])
    assert len(loaded.parsed.records) == manifests[0].record_count  # type: ignore[union-attr]
    summarize_public_dataset.main(["--root", str(tmp_path)])
    result = json.loads(capsys.readouterr().out)
    assert result["sources"]["nvd_cve"]["latest"]["record_count"] == manifests[0].record_count


def test_only_requested_nvd_shards_are_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    manifest = json.loads((tmp_path / "index" / "manifest.json").read_text("utf-8"))
    key = manifest["nvd"]["key"]
    wanted = frozenset({("examplevendor", "exampled")})
    expected_shard = nvd_shard_for_name(*next(iter(wanted)))
    opened: list[str] = []
    original_open = Path.open

    def tracking_open(path: Path, *args, **kwargs):  # type: ignore[no-untyped-def]
        if path.name.startswith("nvd-"):
            opened.append(path.name)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    data = load_prebuilt_data(
        tmp_path,
        nvd_manifests=list_snapshots(tmp_path, "nvd_cve"),
        kev_manifests=(),
        epss_manifests=(),
        wanted=wanted,
    )
    assert data.nvd_index is not None
    assert set(opened) == {f"nvd-{key}-{expected_shard:03d}.jsonl"}
    assert len(opened) == 2  # integrity pass, followed by the bounded row pass


def test_symlinked_index_directory_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    index_dir = tmp_path / "index"
    original_is_symlink = Path.is_symlink

    def appears_symlink(path: Path) -> bool:
        return path == index_dir or original_is_symlink(path)

    monkeypatch.setattr(Path, "is_symlink", appears_symlink)
    result = _assessment(monkeypatch, tmp_path)
    assert result.coverage["index_prebuilt"] == 0
    assert result.coverage["nvd_pages_read"] == 2


def test_only_the_build_command_imports_the_index_writer() -> None:
    backend = Path(__file__).resolve().parents[4]
    app, scripts = backend / "app", backend / "scripts"
    writer = "app.netobs.assess.prebuilt_index"
    importers: set[Path] = set()
    for path in [*app.rglob("*.py"), *scripts.rglob("*.py")]:
        if path == Path(__file__).resolve():
            continue
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == writer
                and any(alias.name == "build_vulnerability_index" for alias in node.names)
            ):
                importers.add(path.resolve())
    assert importers == {(scripts / "build_vulnerability_index.py").resolve()}


def test_benchmark_largest_generated_fixture_set_reports_time_size_and_peak_memory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The benchmark is generated, synthetic, and deliberately absent from committed fixtures."""
    records_per_page = 200
    for page in range(5):
        records = [
            _record(
                f"CVE-0000-{page * records_per_page + offset + 1000:05d}",
                matches=[_nvd_match("1.5")],
            )
            for offset in range(records_per_page)
        ]
        _write_snapshot(
            tmp_path,
            "nvd_cve",
            _nvd_page(records),
            _NOW + timedelta(minutes=page),
        )
    _write_snapshot(tmp_path, "cisa_kev", _kev_raw(("CVE-0000-01000",)), _NOW)
    _write_snapshot(tmp_path, "epss", _epss_raw("CVE-0000-01000"), _NOW)

    started = time.perf_counter()
    load_latest(tmp_path, "cisa_kev")
    kev_load_seconds = time.perf_counter() - started
    started = time.perf_counter()
    load_latest(tmp_path, "epss")
    epss_load_seconds = time.perf_counter() - started
    started = time.perf_counter()
    uncached = _assessment(monkeypatch, tmp_path)
    uncached_seconds = time.perf_counter() - started
    tracemalloc.start()
    started = time.perf_counter()
    summary = build_vulnerability_index(tmp_path)
    build_seconds = time.perf_counter() - started
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    started = time.perf_counter()
    indexed = _assessment(monkeypatch, tmp_path)
    indexed_seconds = time.perf_counter() - started
    assert indexed.coverage["index_prebuilt"] == 1
    assert uncached.coverage["index_prebuilt"] == 0
    assert _without_index_coverage(indexed) == _without_index_coverage(uncached)
    assert summary.nvd_records_seen == records_per_page * 5
    assert summary.index_bytes > 0
    assert peak_bytes > 0
    print(
        json.dumps(
            {
                "generated_nvd_records": records_per_page * 5,
                "build_seconds": round(build_seconds, 4),
                "index_bytes": summary.index_bytes,
                "kev_snapshot_load_seconds": round(kev_load_seconds, 4),
                "epss_snapshot_load_seconds": round(epss_load_seconds, 4),
                "assessment_uncached_seconds": round(uncached_seconds, 4),
                "assessment_indexed_seconds": round(indexed_seconds, 4),
                "peak_python_bytes": peak_bytes,
            },
            sort_keys=True,
        )
    )


# --- an index this account cannot read must not be silent (found in the first real scan run) ---


def _deny_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    """The file's metadata stays visible (``stat`` works) but opening it is refused, the way a file
    with no read permission behaves; the index loader and the check both open it to read it."""
    real_open: Any = Path.open

    def denied(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name == "manifest.json" and self.parent.name == "index":
            raise PermissionError("access denied")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied)


def test_an_absent_or_readable_index_is_not_reported_as_unreadable(tmp_path: Path) -> None:
    assert prebuilt_index.index_is_unreadable(tmp_path) is False  # no index at all
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    assert prebuilt_index.index_is_unreadable(tmp_path) is False


def test_an_index_this_account_is_denied_is_reported_as_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    _deny_manifest(monkeypatch)
    assert prebuilt_index.index_is_unreadable(tmp_path) is True


def test_the_assessment_says_when_it_could_not_read_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_acceptance_snapshots(tmp_path)
    build_vulnerability_index(tmp_path)
    readable = _assessment(monkeypatch, tmp_path)
    assert readable.coverage["index_prebuilt"] == 1
    assert "index_unreadable" not in readable.coverage

    _deny_manifest(monkeypatch)
    denied = _assessment(monkeypatch, tmp_path)
    assert denied.coverage["index_prebuilt"] == 0 and denied.coverage["index_unreadable"] == 1
    # the slower path still gives the same answer
    assert denied.assessments == readable.assessments


def test_an_assessment_with_no_index_at_all_carries_no_unreadable_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_acceptance_snapshots(tmp_path)
    result = _assessment(monkeypatch, tmp_path)
    assert result.coverage["index_prebuilt"] == 0
    assert "index_unreadable" not in result.coverage


def test_a_build_that_cannot_read_back_its_own_index_fails_with_a_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_acceptance_snapshots(tmp_path)
    monkeypatch.setattr(prebuilt_index, "_manifest_data", lambda _dir: None)
    with pytest.raises(prebuilt_index.IndexUnreadableAfterBuildError) as raised:
        build_vulnerability_index(tmp_path)
    assert "cannot read it back" in str(raised.value)
    assert str(tmp_path) not in str(raised.value)  # fixed text, never a path
