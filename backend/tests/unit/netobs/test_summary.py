"""Read-only summaries over the bounded local import store (ADR-0030 D5)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs.errors import DiscoveryDisabledError
from app.netobs.importer import ENV_OUTPUT_DIR, import_asset_list_file, import_nmap_file
from app.netobs.mode import ENV_VAR
from app.netobs.summary import ObservationSummaryError, list_imports, summarize_import

CSV_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "synthetic_assets.csv"
NMAP_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "synthetic_nmap.xml"
CLOCK = FixedClock(datetime(2026, 11, 20, 12, 0, tzinfo=UTC))


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path / "local-store"
    monkeypatch.setenv(ENV_VAR, "passive")
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(root))
    return root


def test_summarizes_the_csv_fixture_without_showing_individual_observations(
    _local_store: Path,
) -> None:
    imported = import_asset_list_file(CSV_FIXTURE, attested=True, clock=CLOCK)
    records_before = (imported.output_dir / "records.json").read_bytes()

    summary = summarize_import(imported.manifest.source_sha256)
    serialized = json.dumps(summary, sort_keys=True)

    assert summary["totals"] == {"hosts": 3, "service_observations": 3, "links": 0}
    assert summary["service_observations_by_state"] == {"open": 3}
    assert summary["top_service_names"] == [
        {"service_name": "dns", "count": 1},
        {"service_name": "https", "count": 1},
        {"service_name": "ssh", "count": 1},
    ]
    assert summary["hosts_by_subnet"] == [
        {"subnet": "192.0.2.0/24", "host_count": 1},
        {"subnet": "198.51.100.0/24", "host_count": 1},
        {"subnet": "203.0.113.0/24", "host_count": 1},
    ]
    for private_value in (
        "192.0.2.10",
        "198.51.100.20",
        "203.0.113.30",
        "asset-alpha.lab.example",
        "02:00:00:00:00:10",
        str(_local_store),
    ):
        assert private_value not in serialized
    assert (imported.output_dir / "records.json").read_bytes() == records_before


def test_summarizes_an_existing_nmap_import_with_states_and_links() -> None:
    imported = import_nmap_file(NMAP_FIXTURE, attested=True, clock=CLOCK)

    summary = summarize_import(imported.manifest.source_sha256)

    assert summary["totals"] == {"hosts": 3, "service_observations": 6, "links": 2}
    assert summary["service_observations_by_state"] == {"closed": 1, "open": 5}
    assert {item["subnet"] for item in summary["hosts_by_subnet"]} == {
        "192.0.2.0/24",
        "2001:db8::/64",
    }


def test_lists_import_hashes_counts_and_times_without_creating_the_store(
    monkeypatch: pytest.MonkeyPatch, _local_store: Path
) -> None:
    assert not _local_store.exists()

    assert list_imports() == []
    assert not _local_store.exists()

    csv_import = import_asset_list_file(CSV_FIXTURE, attested=True, clock=CLOCK)
    nmap_import = import_nmap_file(NMAP_FIXTURE, attested=True, clock=CLOCK)
    entries = list_imports()

    assert entries == sorted(entries, key=lambda entry: entry["source_sha256"])
    assert {entry["source_sha256"] for entry in entries} == {
        csv_import.manifest.source_sha256,
        nmap_import.manifest.source_sha256,
    }
    assert all(entry["imported_at"] == "2026-11-20T12:00:00Z" for entry in entries)
    assert {entry["host_count"] for entry in entries} == {3}


def test_both_summary_operations_need_a_data_mode_and_active_counts(
    monkeypatch: pytest.MonkeyPatch, _local_store: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "off")

    with pytest.raises(DiscoveryDisabledError):
        list_imports()
    with pytest.raises(DiscoveryDisabledError):
        summarize_import("a" * 64)
    assert not _local_store.exists()


@pytest.mark.parametrize("source_sha256", ["../outside", "A" * 64, "a" * 63])
def test_rejects_malformed_or_path_like_hashes_without_echoing_them(
    source_sha256: str,
) -> None:
    with pytest.raises(ObservationSummaryError) as error:
        summarize_import(source_sha256)

    assert str(error.value) == "The source hash is invalid."
    assert source_sha256 not in str(error.value)


def test_missing_and_corrupt_imports_return_fixed_errors(_local_store: Path) -> None:
    with pytest.raises(ObservationSummaryError) as missing:
        summarize_import("b" * 64)
    assert str(missing.value) == "The selected import is missing or unreadable."

    corrupt_dir = _local_store / ("c" * 64)
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "manifest.json").write_text("not-json", encoding="utf-8")

    with pytest.raises(ObservationSummaryError) as corrupt:
        summarize_import("c" * 64)
    assert str(corrupt.value) == "The selected import is missing or unreadable."


def test_active_mode_allows_both_summary_operations_like_passive(
    monkeypatch: pytest.MonkeyPatch, _local_store: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "active")
    list_imports()  # does not raise DiscoveryDisabledError
    with pytest.raises(ObservationSummaryError):
        summarize_import("a" * 64)  # a valid but absent import: refused for that, not for the mode
