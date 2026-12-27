"""CSV asset-list parser safeguards and deterministic record construction (ADR-0030 D5)."""

import csv
import io
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs.csv_assets import parse_asset_csv
from app.netobs.errors import (
    AttestationRequiredError,
    DiscoveryDisabledError,
    InvalidObservationFileError,
    UnsafeInputError,
    UnsafeOutputDirectoryError,
)
from app.netobs.importer import ENV_OUTPUT_DIR, import_asset_list_file
from app.netobs.mode import ENV_VAR
from app.netobs.nmap_xml import ParseLimits
from app.netobs.records import ATTESTATION_TEXT

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "synthetic_assets.csv"
SHA = "a" * 64
HEADER = "address,hostname,mac,protocol,port,state,service_name,product,version,cpe\n"
CLOCK = FixedClock(datetime(2026, 11, 20, 12, 0, tzinfo=UTC))


@pytest.fixture(autouse=True)
def _passive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "passive")


def _csv_bytes(rows: list[list[str]], *, bom: bool = False) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "address",
            "hostname",
            "mac",
            "protocol",
            "port",
            "state",
            "service_name",
            "product",
            "version",
            "cpe",
        ]
    )
    writer.writerows(rows)
    encoded = buffer.getvalue().encode("utf-8")
    return (b"\xef\xbb\xbf" + encoded) if bom else encoded


def test_parses_the_synthetic_fixture_and_unions_hostnames() -> None:
    parsed = parse_asset_csv(FIXTURE.read_bytes(), source_sha256=SHA)

    by_address = {asset.address: asset for asset in parsed.assets}
    assert set(by_address) == {"192.0.2.10", "198.51.100.20", "203.0.113.30"}
    assert by_address["192.0.2.10"].hostnames == (
        "asset-alpha-alt.lab.example",
        "asset-alpha.lab.example",
    )
    assert by_address["203.0.113.30"].address_family == "ipv4"
    assert len(parsed.services) == 3
    https = next(service for service in parsed.services if service.port == 443)
    assert https.service_name == "https"
    assert https.product == "Example Web"
    assert https.cpes == ("cpe:2.3:a:example:web:1.0:*:*:*:*:*:*:*",)
    assert all(asset.data_origin == "local_network_observation" for asset in parsed.assets)


def test_accepts_a_utf8_bom_and_an_ipv6_host_only_row() -> None:
    parsed = parse_asset_csv(
        _csv_bytes(
            [["2001:db8::10", "asset-ipv6.lab.example", "", "", "", "", "", "", "", ""]], bom=True
        ),
        source_sha256=SHA,
    )

    assert parsed.assets[0].address == "2001:db8::10"
    assert parsed.assets[0].address_family == "ipv6"
    assert parsed.services == ()


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (
            _csv_bytes([["not-an-address", "", "", "", "", "", "", "", "", ""]]).decode(),
            "Row 2: invalid column 'address'.",
        ),
        (
            _csv_bytes([["192.0.2.1", "", "", "", "70000", "", "", "", "", ""]]).decode(),
            "Row 2: invalid column 'port'.",
        ),
        (
            _csv_bytes([["192.0.2.1", "", "", "tcp", "", "open", "", "", "", ""]]).decode(),
            "Row 2: invalid column 'port'.",
        ),
        (
            _csv_bytes([["192.0.2.1", "", "", "", "80", "open", "", "", "", ""]]).decode(),
            "Row 2: invalid column 'protocol'.",
        ),
        (
            "address,hostname,unexpected-column\n192.0.2.1,asset.example,secret-value\n",
            "Row 1: unknown column '<unknown>'.",
        ),
        (
            _csv_bytes(
                [["192.0.2.1", "", "", "tcp", "443", "open", "https", "", "", "not-a-cpe"]]
            ).decode(),
            "Row 2: invalid column 'cpe'.",
        ),
    ],
)
def test_rejects_invalid_rows_and_columns_without_echoing_input(data: str, expected: str) -> None:
    with pytest.raises(InvalidObservationFileError) as error:
        parse_asset_csv(data.encode("utf-8"), source_sha256=SHA)

    assert str(error.value) == expected
    assert "secret-value" not in str(error.value)
    assert "not-an-address" not in str(error.value)


@pytest.mark.parametrize(
    ("data", "limits", "error_type"),
    [
        (b"", None, InvalidObservationFileError),
        (b"\n", None, InvalidObservationFileError),
        (HEADER.encode("utf-8") + b"192.0.2.1,\xff\n", None, UnsafeInputError),
        (HEADER.encode("utf-8") + b"192.0.2.1,\x00\n", None, UnsafeInputError),
        (
            _csv_bytes([["192.0.2.1", "", "", "", "", "", "", "", "", ""]]),
            ParseLimits(max_file_bytes=8),
            UnsafeInputError,
        ),
        (
            _csv_bytes([["192.0.2.1", "", "", "", "", "", "", "", "", ""]]),
            ParseLimits(max_elements=0),
            UnsafeInputError,
        ),
    ],
)
def test_rejects_empty_unsafe_and_oversized_inputs(
    data: bytes, limits: ParseLimits | None, error_type: type[Exception]
) -> None:
    with pytest.raises(error_type):
        parse_asset_csv(data, source_sha256=SHA, limits=limits)


def test_requires_the_address_header_and_rejects_unknown_or_duplicate_columns() -> None:
    for data in (b"hostname\nasset.example\n", b"address,address\n192.0.2.1,192.0.2.2\n"):
        with pytest.raises(InvalidObservationFileError):
            parse_asset_csv(data, source_sha256=SHA)


def test_keeps_a_valid_mac_by_default_and_drops_it_on_request() -> None:
    data = _csv_bytes(
        [["192.0.2.10", "asset-alpha.example", "02:00:00:00:00:10", "", "", "", "", "", "", ""]]
    )

    kept = parse_asset_csv(data, source_sha256=SHA)
    dropped = parse_asset_csv(data, source_sha256=SHA, keep_mac=False)

    assert kept.assets[0].mac_address == "02:00:00:00:00:10" and kept.mac_values_dropped == 0
    assert dropped.assets[0].mac_address is None and dropped.mac_values_dropped == 0


def test_a_hyphenated_mac_is_kept_in_the_colon_form() -> None:
    data = _csv_bytes(
        [["192.0.2.10", "", "00-00-5e-00-53-01", "", "", "", "", "", "", ""]]
    )

    assert parse_asset_csv(data, source_sha256=SHA).assets[0].mac_address == "00:00:5E:00:53:01"


def test_a_malformed_mac_cell_is_left_out_and_counted_never_a_reason_to_reject_the_file() -> None:
    data = _csv_bytes(
        [
            ["192.0.2.10", "", "not-a-mac", "", "", "", "", "", "", ""],
            ["192.0.2.11", "", "02:00:00:00:00:11", "", "", "", "", "", "", ""],
            ["192.0.2.12", "", "00:00:5E:00:53", "", "", "", "", "", "", ""],
        ]
    )

    parsed = parse_asset_csv(data, source_sha256=SHA)

    assert [a.mac_address for a in parsed.assets] == [None, "02:00:00:00:00:11", None]
    assert parsed.mac_values_dropped == 2


def test_first_repeated_service_row_wins_and_all_protocol_values_are_supported() -> None:
    parsed = parse_asset_csv(
        _csv_bytes(
            [
                ["192.0.2.10", "asset.example", "", "tcp", "443", "open", "first", "", "", ""],
                ["192.0.2.10", "", "", "tcp", "443", "closed", "second", "", "", ""],
                ["192.0.2.11", "asset-two.example", "", "udp", "53", "open", "dns", "", "", ""],
                [
                    "192.0.2.12",
                    "asset-three.example",
                    "",
                    "sctp",
                    "9",
                    "open",
                    "sctp-service",
                    "",
                    "",
                    "",
                ],
                [
                    "192.0.2.13",
                    "asset-four.example",
                    "",
                    "ip",
                    "1",
                    "open",
                    "ip-service",
                    "",
                    "",
                    "",
                ],
            ]
        ),
        source_sha256=SHA,
    )

    assert len(parsed.services) == 4
    first = next(service for service in parsed.services if service.port == 443)
    assert (first.service_name, first.state) == ("first", "open")
    assert {service.protocol for service in parsed.services} == {"tcp", "udp", "sctp", "ip"}


def test_same_bytes_produce_identical_records() -> None:
    data = FIXTURE.read_bytes()

    assert parse_asset_csv(data, source_sha256=SHA) == parse_asset_csv(data, source_sha256=SHA)


def test_import_uses_the_shared_manifest_and_atomic_storage_shape(tmp_path: Path) -> None:
    result = import_asset_list_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path)

    assert result.already_imported is False
    assert result.output_dir == tmp_path / result.manifest.source_sha256
    assert result.manifest.source_format == "csv_asset_list"
    assert result.manifest.tool_name == "csv"
    assert result.manifest.tool_version is None
    assert result.manifest.scan_started_at is None
    assert result.manifest.attestation == ATTESTATION_TEXT
    assert (
        result.manifest.host_count,
        result.manifest.service_count,
        result.manifest.link_count,
    ) == (3, 3, 0)
    assert not any(path.name.startswith(".staging") for path in tmp_path.iterdir())


def test_import_requires_passive_mode_and_ownership_attestation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_VAR, "off")
    with pytest.raises(DiscoveryDisabledError):
        import_asset_list_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path / "off")
    assert not (tmp_path / "off").exists()

    monkeypatch.setenv(ENV_VAR, "passive")
    with pytest.raises(AttestationRequiredError):
        import_asset_list_file(
            FIXTURE, attested=False, clock=CLOCK, output_root=tmp_path / "unattested"
        )
    assert not (tmp_path / "unattested").exists()


def test_import_is_idempotent_by_source_hash(tmp_path: Path) -> None:
    first = import_asset_list_file(FIXTURE, attested=True, clock=CLOCK, output_root=tmp_path)
    later_clock = FixedClock(datetime(2027, 1, 1, tzinfo=UTC))
    second = import_asset_list_file(FIXTURE, attested=True, clock=later_clock, output_root=tmp_path)

    assert second.already_imported is True
    assert second.manifest.source_sha256 == first.manifest.source_sha256
    assert second.manifest.imported_at == first.manifest.imported_at
    assert len(list(tmp_path.iterdir())) == 1


def test_rejected_import_writes_nothing(tmp_path: Path) -> None:
    bad_file = tmp_path / "invalid.csv"
    bad_file.write_text(HEADER + "invalid-address,,,,,,,,,\n", encoding="utf-8")
    output = tmp_path / "output"

    with pytest.raises(InvalidObservationFileError):
        import_asset_list_file(bad_file, attested=True, clock=CLOCK, output_root=output)
    assert not output.exists()


def test_import_refuses_an_in_repository_output_directory(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    refused_path = repo_root / "backend" / "network-observations"

    with pytest.raises(UnsafeOutputDirectoryError):
        import_asset_list_file(FIXTURE, attested=True, clock=CLOCK, output_root=refused_path)
    assert not refused_path.exists()


def test_default_output_root_can_be_overridden_without_leaking_it_to_records(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out_dir = tmp_path / "custom"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out_dir))

    result = import_asset_list_file(FIXTURE, attested=True, clock=CLOCK)

    assert result.output_dir == out_dir.resolve() / result.manifest.source_sha256
    assert result.manifest.source_file_name == FIXTURE.name
