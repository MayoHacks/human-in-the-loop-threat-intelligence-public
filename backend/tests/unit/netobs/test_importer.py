"""The import gates and the files it writes (ADR-0030 D4, D5)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs.errors import (
    AttestationRequiredError,
    DiscoveryDisabledError,
    InvalidObservationFileError,
    MacSettingConflictError,
    UnsafeInputError,
    UnsafeOutputDirectoryError,
)
from app.netobs.importer import ENV_OUTPUT_DIR, get_observations_root, import_nmap_file
from app.netobs.mode import ENV_VAR
from app.netobs.nmap_xml import ParseLimits
from app.netobs.records import ATTESTATION_TEXT

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "synthetic_nmap.xml"
CLOCK = FixedClock(datetime(2026, 11, 20, 12, 0, tzinfo=UTC))


@pytest.fixture(autouse=True)
def _passive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")


def test_import_refuses_when_the_mode_is_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    with pytest.raises(DiscoveryDisabledError):
        import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_import_works_in_active_mode_exactly_as_in_passive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "active")
    result = import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path)
    assert result.already_imported is False and result.manifest.host_count > 0


def test_import_requires_the_attestation(tmp_path: Path) -> None:
    with pytest.raises(AttestationRequiredError):
        import_nmap_file(FIXTURE, attested=False, clock=CLOCK, output_root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_import_writes_hashed_local_records(tmp_path: Path) -> None:
    result = import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path)

    assert result.already_imported is False
    assert result.output_dir == tmp_path / result.manifest.source_sha256
    manifest = json.loads((result.output_dir / "manifest.json").read_text("utf-8"))
    assert manifest["data_origin"] == "local_network_observation"
    assert manifest["attestation"] == ATTESTATION_TEXT
    assert manifest["mac_addresses_kept"] is True
    assert (manifest["host_count"], manifest["service_count"], manifest["link_count"]) == (3, 6, 2)
    records = json.loads((result.output_dir / "records.json").read_text("utf-8"))
    assert {a["data_origin"] for a in records["assets"]} == {"local_network_observation"}
    assert any(a["mac_address"] for a in records["assets"])  # kept locally by default
    assert not any(p.name.startswith(".staging") for p in tmp_path.iterdir())


def test_importing_the_same_file_again_reproduces_the_hash_and_leaves_the_import_alone(
    tmp_path: Path,
) -> None:
    first = import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path)
    later = FixedClock(datetime(2027, 1, 1, tzinfo=UTC))
    second = import_nmap_file(FIXTURE, attested=True, clock=later, output_root=tmp_path)

    assert second.already_imported is True
    assert second.manifest.source_sha256 == first.manifest.source_sha256
    assert second.manifest.imported_at == first.manifest.imported_at  # untouched
    assert len(list(tmp_path.iterdir())) == 1


def test_records_are_identical_across_separate_output_roots(tmp_path: Path) -> None:
    one = import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path / "a")
    two = import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path / "b")
    assert (one.output_dir / "records.json").read_bytes() == (
        two.output_dir / "records.json"
    ).read_bytes()


def test_dropping_macs_is_recorded_in_the_manifest(tmp_path: Path) -> None:
    result = import_nmap_file(
        FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path, keep_mac=False
    )
    assert result.manifest.mac_addresses_kept is False
    records = json.loads((result.output_dir / "records.json").read_text("utf-8"))
    assert all(a["mac_address"] is None for a in records["assets"])


@pytest.mark.parametrize("first_keeps", [True, False])
def test_a_repeat_import_with_the_other_mac_setting_is_refused_and_changes_nothing(
    tmp_path: Path, first_keeps: bool
) -> None:
    first = import_nmap_file(
        FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path, keep_mac=first_keeps
    )
    before = (first.output_dir / "records.json").read_bytes()

    with pytest.raises(MacSettingConflictError) as excinfo:
        import_nmap_file(
            FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path, keep_mac=not first_keeps
        )

    assert (first.output_dir / "records.json").read_bytes() == before
    assert excinfo.value.code == "mac_setting_conflict"
    text = str(excinfo.value)
    assert str(tmp_path) not in text and "192.0.2" not in text and "02:00" not in text
    # the same setting again is still the ordinary idempotent repeat
    again = import_nmap_file(
        FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path, keep_mac=first_keeps
    )
    assert again.already_imported is True


def test_a_rejected_file_writes_nothing(tmp_path: Path) -> None:
    bad = tmp_path / "bad.xml"
    bad.write_text('<!DOCTYPE nmaprun [<!ENTITY a "x">]><nmaprun scanner="nmap"/>')
    out = tmp_path / "out"
    with pytest.raises(UnsafeInputError):
        import_nmap_file(bad, attested=True, clock=CLOCK, output_root=out)
    assert not out.exists() or list(out.iterdir()) == []


def test_an_oversized_file_is_rejected_before_it_is_read(tmp_path: Path) -> None:
    with pytest.raises(UnsafeInputError):
        import_nmap_file(
            FIXTURE,
            attested=True,
            clock=CLOCK,
            output_root=tmp_path,
            limits=ParseLimits(max_file_bytes=50),
        )


def test_a_missing_file_and_a_directory_are_not_regular_files(tmp_path: Path) -> None:
    for target in (tmp_path / "absent.xml", tmp_path):
        with pytest.raises(InvalidObservationFileError):
            import_nmap_file(target, attested=True, clock=CLOCK, output_root=tmp_path / "out")


def test_a_symlinked_input_is_rejected(tmp_path: Path) -> None:
    link = tmp_path / "link.xml"
    try:
        link.symlink_to(FIXTURE)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available here")
    with pytest.raises(InvalidObservationFileError):
        import_nmap_file(link, attested=True, clock=CLOCK, output_root=tmp_path / "out")


def test_a_symlinked_output_directory_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "linked-out"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available here")
    with pytest.raises(UnsafeOutputDirectoryError):
        import_nmap_file(FIXTURE, attested=True, clock=CLOCK, output_root=link)


def test_an_output_directory_inside_the_repository_must_be_the_ignored_default(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    with pytest.raises(UnsafeOutputDirectoryError):
        import_nmap_file(
            FIXTURE,
            attested=True,
            clock=CLOCK,
            output_root=repo_root / "backend" / "network-observations",
        )
    assert not (repo_root / "backend" / "network-observations").exists()


def test_the_default_root_is_git_ignored_and_the_env_override_works(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path / "custom"))
    assert get_observations_root() == (tmp_path / "custom").resolve()

    repo_root = Path(__file__).resolve().parents[4]
    gitignore = (repo_root / ".gitignore").read_text("utf-8")
    assert "backend/.local-network-data/" in gitignore
