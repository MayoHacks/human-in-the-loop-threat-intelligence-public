"""The accepted-baseline store (18D-2): gates, append-only history, and tamper evidence."""

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs.assess.baseline import (
    BaselineHistoryError,
    BaselineNotFoundError,
    accept_baseline,
    current_baseline,
    list_baselines,
)
from app.netobs.assess.records import BASELINE_ATTESTATION_TEXT
from app.netobs.errors import AttestationRequiredError, DiscoveryDisabledError
from app.netobs.importer import ENV_OUTPUT_DIR, import_asset_list_file, import_nmap_file

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "netobs"
CLOCK = FixedClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "observations"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    return out


def _imports(root: Path) -> tuple[str, str]:
    first = import_nmap_file(
        FIXTURES / "synthetic_nmap.xml", attested=True, clock=CLOCK, output_root=root
    )
    second = import_asset_list_file(
        FIXTURES / "synthetic_assets.csv", attested=True, clock=CLOCK, output_root=root
    )
    return first.manifest.source_sha256, second.manifest.source_sha256


def test_accepting_writes_a_numbered_record_with_the_attestation(root: Path) -> None:
    one, _ = _imports(root)

    result = accept_baseline(one, attested=True, clock=CLOCK)

    assert result.already_current is False
    record = result.record
    assert (record.sequence, record.import_sha256, record.previous_record_sha256) == (1, one, None)
    assert record.attestation == BASELINE_ATTESTATION_TEXT
    assert (root / "baselines" / "0001.json").is_file()
    assert current_baseline() == record


def test_a_second_baseline_chains_to_the_first_and_both_are_kept(root: Path) -> None:
    one, two = _imports(root)
    first = accept_baseline(one, attested=True, clock=CLOCK).record
    second = accept_baseline(two, attested=True, clock=CLOCK).record

    assert second.sequence == 2 and second.previous_record_sha256 is not None
    assert [r.sequence for r in list_baselines()] == [1, 2]
    assert current_baseline() == second and first.import_sha256 == one


def test_accepting_the_current_import_again_changes_nothing(root: Path) -> None:
    one, _ = _imports(root)
    accept_baseline(one, attested=True, clock=CLOCK)

    again = accept_baseline(one, attested=True, clock=CLOCK)

    assert again.already_current is True
    assert len(list(root.joinpath("baselines").glob("*.json"))) == 1


def test_gates_in_order_mode_then_attestation_then_the_import(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, _ = _imports(root)
    with pytest.raises(AttestationRequiredError):
        accept_baseline(one, attested=False, clock=CLOCK)
    with pytest.raises(BaselineNotFoundError):
        accept_baseline("c" * 64, attested=True, clock=CLOCK)
    with pytest.raises(BaselineNotFoundError):
        accept_baseline("../" + "a" * 61, attested=True, clock=CLOCK)
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "off")
    with pytest.raises(DiscoveryDisabledError):
        accept_baseline(one, attested=True, clock=CLOCK)
    assert not root.joinpath("baselines").exists()


def test_a_changed_record_breaks_the_chain_and_is_refused(root: Path) -> None:
    one, two = _imports(root)
    accept_baseline(one, attested=True, clock=CLOCK)
    accept_baseline(two, attested=True, clock=CLOCK)
    path = root / "baselines" / "0001.json"
    data = json.loads(path.read_text("utf-8"))
    data["import_sha256"] = "d" * 64
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(BaselineHistoryError):
        list_baselines()
    with pytest.raises(BaselineHistoryError):
        accept_baseline(one, attested=True, clock=CLOCK)


def test_a_removed_record_leaves_a_gap_that_is_refused(root: Path) -> None:
    one, two = _imports(root)
    accept_baseline(one, attested=True, clock=CLOCK)
    accept_baseline(two, attested=True, clock=CLOCK)
    (root / "baselines" / "0001.json").unlink()

    with pytest.raises(BaselineHistoryError):
        current_baseline()


def test_garbage_in_the_baselines_directory_is_refused_with_fixed_text(root: Path) -> None:
    one, _ = _imports(root)
    accept_baseline(one, attested=True, clock=CLOCK)
    (root / "baselines" / "0001.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(BaselineHistoryError) as exc:
        current_baseline()
    assert "not json" not in str(exc.value) and str(root) not in str(exc.value)


def test_no_baseline_yet_is_none_and_reading_creates_nothing(root: Path) -> None:
    assert current_baseline() is None
    assert list_baselines() == ()
    assert not root.exists()


def test_the_record_holds_no_address_host_name_or_path(root: Path) -> None:
    one, _ = _imports(root)
    accept_baseline(one, attested=True, clock=CLOCK)
    text = (root / "baselines" / "0001.json").read_text("utf-8")
    for secret in ("192.0.2", ".example", str(root)):
        assert secret not in text


def test_an_import_that_cannot_be_loaded_is_never_accepted(root: Path) -> None:
    one, two = _imports(root)
    accept_baseline(one, attested=True, clock=CLOCK)

    (root / two / "records.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(BaselineNotFoundError):
        accept_baseline(two, attested=True, clock=CLOCK)

    (root / two / "records.json").unlink()
    with pytest.raises(BaselineNotFoundError):
        accept_baseline(two, attested=True, clock=CLOCK)
    assert current_baseline().import_sha256 == one  # type: ignore[union-attr]


def test_a_manifest_that_does_not_match_its_directory_is_refused(root: Path) -> None:
    one, two = _imports(root)
    shutil.copytree(root / one, root / ("f" * 64))

    with pytest.raises(BaselineNotFoundError):
        accept_baseline("f" * 64, attested=True, clock=CLOCK)
