"""The read-only runner (18D-4): newest NVD copy wins, pages are counted, missing data is said."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from app.netobs.assess import runner
from app.netobs.assess.matching import build_index, kev_name_index, wanted_names
from app.netobs.assess.prebuilt_index import PrebuiltData
from app.netobs.assess.records import ImportAssessment
from app.netobs.errors import NetobsError
from app.publicdata.loader import LoadedSnapshot
from app.publicdata.nvd import ParsedNvd
from app.publicdata.records import SnapshotManifest

from .factories import HASH_A, imported, svc
from .test_matching import _config, _cpe, _cve, _kev, _m


def _manifest(sha: str, day: int, source: str = "nvd_cve") -> SnapshotManifest:
    return SnapshotManifest.model_validate(
        {
            "source": source,
            "source_url": "https://example.invalid/x",
            "file_name": "f",
            "retrieved_at": datetime(2026, 11, day, tzinfo=UTC),
            "sha256": sha,
            "size_bytes": 1,
            "record_count": 1,
            "license_id": "x",
        }
    )


class _FakeKev:
    entries = [_kev("CVE-0000-00040")]


def _install(monkeypatch: pytest.MonkeyPatch, pages: dict[str, Any]) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    current = imported(
        ["192.0.2.10"],
        [
            svc(
                "192.0.2.10",
                "tcp",
                8080,
                name="http",
                product="ExampleD",
                version="1.5",
                cpes=(_cpe("1.5"),),
            )
        ],
    )
    monkeypatch.setattr(runner, "load_import", lambda _id, _root=None: current)
    monkeypatch.setattr(runner, "current_baseline", lambda _root=None: None)
    kev = _manifest("c" * 64, 5, "cisa_kev")

    def fake_list(_root: Path, source: str) -> tuple[SnapshotManifest, ...]:
        if source == "cisa_kev":
            return (kev,)
        if source == "nvd_cve":
            return (_manifest("b" * 64, 9), _manifest("a" * 64, 8))  # newest first
        return ()

    def fake_latest(_root: Path, _source: str) -> Any:
        return LoadedSnapshot(kev, _FakeKev())  # type: ignore[arg-type]

    def fake_load(_root: Path, _source: str, manifest: SnapshotManifest) -> LoadedSnapshot:
        parsed = ParsedNvd(
            records=tuple(pages[manifest.sha256]), dropped_reasons=(), total_results=0
        )
        return LoadedSnapshot(manifest, parsed)

    monkeypatch.setattr(runner, "list_snapshots", fake_list)
    monkeypatch.setattr(runner, "load_latest", fake_latest)
    monkeypatch.setattr(runner, "load_snapshot", fake_load)


def _run(tmp_path: Path) -> ImportAssessment:
    return runner.run_assessment(HASH_A, snapshot_root=tmp_path)


def test_the_newest_copy_of_a_record_wins_and_pages_are_counted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    newer = _cve("CVE-0000-00040", (_config(_m(_cpe("2.0"))),))  # no longer lists 1.5
    older = _cve("CVE-0000-00040", (_config(_m(_cpe("1.5"))),))
    _install(monkeypatch, {"b" * 64: [newer], "a" * 64: [older]})
    result = _run(tmp_path)
    assert result.coverage["nvd_pages_read"] == 2
    assert result.coverage["nvd_records_read"] == 1  # the stale copy was skipped
    assert all(f.category != "kev_version_match" for a in result.assessments for f in a.findings)
    assert result.snapshots.nvd == date(2026, 11, 9)
    assert result.snapshots.kev == date(2026, 11, 5)
    assert "epss_snapshot" in result.inputs_missing


def test_an_older_page_alone_would_match(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    older = _cve("CVE-0000-00040", (_config(_m(_cpe("1.5"))),))
    _install(monkeypatch, {"b" * 64: [], "a" * 64: [older]})
    result = _run(tmp_path)
    assert any(f.category == "kev_version_match" for a in result.assessments for f in a.findings)


def test_it_refuses_to_run_unless_the_mode_is_passive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch, {})
    monkeypatch.delenv("NETWORK_DISCOVERY_MODE")
    with pytest.raises(NetobsError):
        _run(tmp_path)


def test_current_prebuilt_index_skips_nvd_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch, {})
    record = _cve("CVE-0000-00040", (_config(_m(_cpe("1.5"))),))
    current = imported(
        ["192.0.2.10"],
        [
            svc(
                "192.0.2.10",
                "tcp",
                8080,
                name="http",
                product="ExampleD",
                version="1.5",
                cpes=(_cpe("1.5"),),
            )
        ],
    )
    monkeypatch.setattr(runner, "load_import", lambda _id, _root=None: current)
    kev = (_kev("CVE-0000-00040"),)
    prebuilt = PrebuiltData(
        nvd_index=build_index((record,), wanted_names(current.services)),
        kev=kev,
        kev_names=kev_name_index(kev),
    )
    monkeypatch.setattr(runner, "load_prebuilt_data", lambda *args, **kwargs: prebuilt)
    monkeypatch.setattr(
        runner,
        "_nvd_records",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("NVD pages were read")),
    )

    result = _run(tmp_path)

    assert result.coverage["nvd_pages_read"] == 0
    assert result.coverage["index_prebuilt"] == 1
    assert any(
        finding.category == "kev_version_match"
        for item in result.assessments
        for finding in item.findings
    )
