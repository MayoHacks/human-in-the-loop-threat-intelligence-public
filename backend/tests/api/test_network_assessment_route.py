"""HTTP tests for the saved-assessment route (ADR-0018 amendment 2026-11-23, 18F).

The route only reads a file that ``assess_network_observations --save`` wrote; it computes nothing.
Imports come from the real importer (synthetic fixture) in a temporary directory.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.clock import FixedClock
from app.netobs import reader
from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.store import save_assessment
from app.netobs.importer import ENV_OUTPUT_DIR, import_nmap_file

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_nmap.xml"
_CLOCK = FixedClock(datetime(2026, 11, 23, 12, 0, tzinfo=UTC))


@pytest.fixture
def observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "observations"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    return out


def _import_and_save(out: Path) -> str:
    sha = import_nmap_file(
        FIXTURE, attested=True, clock=_CLOCK, output_root=out
    ).manifest.source_sha256
    assessment = assess_with_rules(reader.load_import(sha, out), None)
    save_assessment(assessment, clock=_CLOCK, output_root=out)
    return sha


async def test_a_saved_assessment_is_served_read_only_and_never_cached(
    api_client: AsyncClient, observations: Path
) -> None:
    sha = _import_and_save(observations)
    response = await api_client.get(f"/api/v1/network/imports/{sha}/assessment")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["import_id"] == sha and data["data_origin"] == "local_network_observation"
    assert data["generated_at"].startswith("2026-11-23")
    assert "baseline" in data["inputs_missing"]  # a missing input is stated, not hidden
    assert data["assessments"] and all(
        item["display_status"] in item["statuses"] for item in data["assessments"]
    )
    assert str(observations) not in response.text


async def test_a_capped_assessment_covers_the_same_devices_as_the_import_detail(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = _import_and_save(observations)
    monkeypatch.setattr(reader, "MAX_ASSETS_PER_IMPORT", 2)
    detail = (await api_client.get(f"/api/v1/network/imports/{sha}")).json()
    served = (await api_client.get(f"/api/v1/network/imports/{sha}/assessment")).json()
    assert len(detail["assets"]) == 2
    assert [a["asset_id"] for a in served["assessments"]] == [
        a["asset_id"] for a in detail["assets"]
    ]


async def test_no_saved_assessment_is_a_404_with_its_own_code(
    api_client: AsyncClient, observations: Path
) -> None:
    sha = import_nmap_file(
        FIXTURE, attested=True, clock=_CLOCK, output_root=observations
    ).manifest.source_sha256
    response = await api_client.get(f"/api/v1/network/imports/{sha}/assessment")
    assert response.status_code == 404 and response.json()["code"] == "assessment_not_found"


async def test_off_serves_no_assessment_even_when_one_is_saved(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = _import_and_save(observations)
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "off")
    response = await api_client.get(f"/api/v1/network/imports/{sha}/assessment")
    assert response.status_code == 404 and response.json()["code"] == "network_discovery_disabled"


async def test_a_malformed_identifier_is_not_a_path(
    api_client: AsyncClient, observations: Path
) -> None:
    response = await api_client.get("/api/v1/network/imports/A" + "a" * 63 + "/assessment")
    assert response.status_code == 404 and response.json()["code"] == "import_not_found"


async def test_a_file_saved_under_another_import_name_is_refused(
    api_client: AsyncClient, observations: Path
) -> None:
    sha = _import_and_save(observations)
    other = "b" * 64
    source = observations / "assessments" / f"{sha}.json"
    (observations / "assessments" / f"{other}.json").write_text(
        source.read_text("utf-8"), encoding="utf-8"
    )
    response = await api_client.get(f"/api/v1/network/imports/{other}/assessment")
    assert response.status_code == 503 and response.json()["code"] == "network_data_unavailable"
    assert other not in response.text.replace("network_data_unavailable", "")


def test_a_newer_save_replaces_the_older_one_and_leaves_the_import_alone(
    observations: Path,
) -> None:
    sha = _import_and_save(observations)
    before = (observations / sha / "records.json").read_bytes()
    save_assessment(
        assess_with_rules(reader.load_import(sha, observations), None),
        clock=FixedClock(datetime(2026, 11, 24, tzinfo=UTC)),
        output_root=observations,
    )
    assert reader.load_assessment(sha, observations).generated_at.day == 24
    assert (observations / sha / "records.json").read_bytes() == before
    assert [p.name for p in (observations / "assessments").iterdir()] == [f"{sha}.json"]
