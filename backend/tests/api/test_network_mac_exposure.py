"""Where a kept MAC address may appear (ADR-0030, the MAC amendment of 2026-11-26, item 3).

MAC addresses are kept locally by default. A kept MAC may appear in the import's detail route (and
the device panel it feeds) and nowhere else: not the import list, the assessment, a local report or
its export, the counts-only output of any command, or any error. The maker Nmap reports for a MAC
follows the same rule (the vendor amendment of the same date, item 2). This is an allow-list: a new
field or route that starts to carry either fails here until it is named on purpose. Imports come
from the real importer on the synthetic fixture, whose MACs are locally administered and invented.
"""

import inspect
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import BaseModel

from app.api.v1.schemas import network as network_schemas
from app.clock import FixedClock
from app.netobs import reader
from app.netobs import reports as reports_module
from app.netobs.assess import classify
from app.netobs.assess import records as assess_records
from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.records import SnapshotDates
from app.netobs.assess.store import save_assessment
from app.netobs.importer import ENV_OUTPUT_DIR, import_nmap_file
from scripts import (
    assess_network_observations,
    import_network_observations,
    summarize_network_observations,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_nmap.xml"
_CLOCK = FixedClock(datetime(2026, 11, 26, 12, 0, tzinfo=UTC))
WEB = "192.0.2.10"
MAKER = "Example Devices"


@pytest.fixture
def observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "observations"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    return out


def _forms(mac: str) -> set[str]:
    colon = mac.upper()
    return {colon, colon.lower(), colon.replace(":", "-"), colon.lower().replace(":", "-")}


def _prepare(out: Path) -> tuple[str, str, set[str]]:
    """Imports the fixture (MACs kept by default), saves an assessment, and returns the import id,
    the web host's asset id, and every spelling of every MAC the import holds."""
    result = import_nmap_file(FIXTURE, attested=True, clock=_CLOCK, output_root=out)
    sha = result.manifest.source_sha256
    imported = reader.load_import(sha, out)
    macs = {a.mac_address for a in imported.assets if a.mac_address}
    assert macs, "the fixture must carry MACs for this test to mean anything"
    assessment = assess_with_rules(
        imported, None, snapshots=SnapshotDates(kev=date(2026, 11, 1), nvd=date(2026, 11, 2))
    )
    save_assessment(assessment, clock=_CLOCK, output_root=out)
    asset_id = next(a.asset_id for a in imported.assets if a.address == WEB)
    spellings: set[str] = set()
    for mac in macs:
        spellings |= _forms(mac)
    assert any(a.mac_vendor == MAKER for a in imported.assets)
    return sha, asset_id, spellings


def _assert_absent(text: str, spellings: set[str], where: str) -> None:
    for spelling in spellings:
        assert spelling not in text, f"a MAC address appears in {where}"
    assert MAKER not in text, f"a maker's name appears in {where}"


async def test_the_detail_route_is_the_one_route_that_carries_a_kept_mac(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, _, spellings = _prepare(observations)

    detail = await api_client.get(f"/api/v1/network/imports/{sha}")

    assert detail.status_code == 200
    assets = detail.json()["assets"]
    assert any(a["mac_address"] in spellings for a in assets)  # positive control
    assert any(a["mac_vendor"] == MAKER for a in assets)


async def test_no_other_route_carries_a_mac(
    api_client: AsyncClient, observations: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    sha, asset_id, spellings = _prepare(observations)
    base = "/api/v1/network"
    created = await api_client.post(
        f"{base}/imports/{sha}/reports",
        json={"asset_id": asset_id, "categories": [], "note": "seen on site"},
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["report_id"]

    pages = {
        "the mode route": await api_client.get(f"{base}/mode"),
        "the import list": await api_client.get(f"{base}/imports"),
        "the assessment": await api_client.get(f"{base}/imports/{sha}/assessment"),
        "the report just created": created,
        "the report list": await api_client.get(f"{base}/imports/{sha}/reports"),
        "one report": await api_client.get(f"{base}/imports/{sha}/reports/{report_id}"),
        "the Markdown export": await api_client.get(
            f"{base}/imports/{sha}/reports/{report_id}?format=markdown"
        ),
        "an unknown import": await api_client.get(f"{base}/imports/{'0' * 64}"),
        "an unknown report": await api_client.get(f"{base}/imports/{sha}/reports/{'0' * 64}"),
    }
    expected = {"the report just created": 201, "an unknown import": 404, "an unknown report": 404}
    for where, response in pages.items():
        assert response.status_code == expected.get(where, 200), (where, response.status_code)
        _assert_absent(response.text, spellings, where)
        _assert_absent(json.dumps(dict(response.headers)), spellings, f"{where} (headers)")
    _assert_absent(caplog.text, spellings, "a log line")


async def test_an_error_while_reading_a_record_that_holds_a_maker_says_nothing_of_it(
    api_client: AsyncClient, observations: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    sha, asset_id, spellings = _prepare(observations)
    records = observations / sha / "records.json"
    broken = json.loads(records.read_text("utf-8"))
    for asset in broken["assets"]:
        if asset["mac_vendor"] == MAKER:
            asset["mac_vendor"] = [MAKER]  # not a string: the record no longer validates
    records.write_text(json.dumps(broken), encoding="utf-8")
    base = f"/api/v1/network/imports/{sha}"

    failures = {
        "the detail route": await api_client.get(base),
        "a refused report": await api_client.post(
            f"{base}/reports", json={"asset_id": asset_id, "categories": ["nope"], "note": ""}
        ),
    }

    assert failures["the detail route"].status_code >= 400
    assert failures["a refused report"].status_code == 422
    for where, response in failures.items():
        _assert_absent(response.text, spellings, where)
    _assert_absent(caplog.text, spellings, "a log line")


async def test_a_maker_hint_reaches_the_assessment_and_report_without_the_name(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        classify, "maker_hint", lambda vendor: "network_device" if vendor == MAKER else None
    )
    sha, asset_id, spellings = _prepare(observations)
    base = f"/api/v1/network/imports/{sha}"
    created = await api_client.post(
        f"{base}/reports", json={"asset_id": asset_id, "categories": [], "note": "seen on site"}
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["report_id"]

    assessment = await api_client.get(f"{base}/assessment")
    export = await api_client.get(f"{base}/reports/{report_id}?format=markdown")

    assert assessment.status_code == 200 and export.status_code == 200
    for where, response in (
        ("the assessment", assessment),
        ("a report", created),
        ("an export", export),
    ):
        assert "maker-hint:network_device" in response.text, where  # positive control
        _assert_absent(response.text, spellings, where)


def test_the_commands_print_no_mac_or_maker_on_either_stream(
    observations: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    sha, _, spellings = _prepare(observations)
    capsys.readouterr()

    summarize_network_observations.main(["--list"])
    summarize_network_observations.main(["--source-sha256", sha])
    assess_network_observations.main(["--import-id", sha])  # the counts-only mode
    assess_network_observations.main(["--import-id", sha, "--assets"])
    import_network_observations.main(["--file", str(FIXTURE), "--attest-own-network"])
    with pytest.raises(SystemExit):  # the refused repeat with the other MAC setting
        import_network_observations.main(
            ["--file", str(FIXTURE), "--attest-own-network", "--drop-mac"]
        )

    captured = capsys.readouterr()
    assert captured.out and captured.err  # both streams were exercised
    _assert_absent(captured.out, spellings, "a command's output")
    _assert_absent(captured.err, spellings, "a command's error output")
    _assert_absent(caplog.text, spellings, "a log line")


def _models(module: object) -> list[type[BaseModel]]:
    return [
        cls
        for _, cls in inspect.getmembers(module, inspect.isclass)
        if issubclass(cls, BaseModel) and cls.__module__ == getattr(module, "__name__", "")
    ]


def test_only_three_schema_fields_may_name_a_mac_or_its_maker() -> None:
    """The allow-list over every response and stored schema the application serves or writes
    after an import: the list's flag that MACs were kept, and the two asset fields. A report, an
    assessment, a finding or a note never gains one without this test being changed on purpose."""
    found = {
        f"{cls.__name__}.{name}"
        for module in (network_schemas, reports_module, assess_records)
        for cls in _models(module)
        for name in cls.model_fields
        if any(word in name.lower() for word in ("mac", "maker", "vendor"))
    }
    assert found == {
        "NetworkImportSummary.mac_addresses_kept",
        "NetworkAsset.mac_address",
        "NetworkAsset.mac_vendor",
    }
