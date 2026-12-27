"""HTTP tests for the read-only network routes (ADR-0018 amendment 2026-11-22, 18E).

Imports are created with the real importer from the synthetic fixture into a temporary directory
outside the repository; nothing here touches a network or a real scan.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.app import create_app
from app.clock import FixedClock
from app.netobs import reader
from app.netobs.errors import UnknownDiscoveryModeError
from app.netobs.importer import ENV_OUTPUT_DIR, import_asset_list_file, import_nmap_file

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_nmap.xml"
_CLOCK = FixedClock(datetime(2026, 11, 22, 12, 0, tzinfo=UTC))


@pytest.fixture
def observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "observations"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    return out


def _import(monkeypatch: pytest.MonkeyPatch, out: Path) -> str:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    result = import_nmap_file(FIXTURE, attested=True, clock=_CLOCK, output_root=out)
    return result.manifest.source_sha256


async def test_mode_is_off_by_default_and_data_routes_serve_nothing(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NETWORK_DISCOVERY_MODE", raising=False)
    mode = await api_client.get("/api/v1/network/mode")
    assert mode.status_code == 200 and mode.json() == {"mode": "off"}
    assert mode.headers["cache-control"] == "no-store"
    for url in ("/api/v1/network/imports", "/api/v1/network/imports/" + "a" * 64):
        response = await api_client.get(url)
        assert response.status_code == 404
        assert response.json()["code"] == "network_discovery_disabled"
        assert response.headers["cache-control"] == "no-store"


async def test_off_serves_nothing_even_when_an_import_exists(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = _import(monkeypatch, observations)
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "off")
    assert (await api_client.get("/api/v1/network/imports")).status_code == 404
    assert (await api_client.get(f"/api/v1/network/imports/{sha}")).status_code == 404
    assert (await api_client.get("/api/v1/network/mode")).json() == {"mode": "off"}


async def test_passive_lists_and_loads_a_synthetic_import(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = _import(monkeypatch, observations)
    listing = await api_client.get("/api/v1/network/imports")
    assert listing.status_code == 200 and listing.headers["cache-control"] == "no-store"
    body = listing.json()
    assert [m["import_id"] for m in body] == [sha]
    assert body[0]["source_format"] == "nmap_xml" and body[0]["mac_addresses_kept"] is True
    assert "attestation" not in body[0]

    detail = await api_client.get(f"/api/v1/network/imports/{sha}")
    assert detail.status_code == 200 and detail.headers["cache-control"] == "no-store"
    data = detail.json()
    assert data["data_origin"] == "local_network_observation"
    assert data["total_assets"] == len(data["assets"]) and data["truncated"] is False
    # The detail route is the one API route that carries a kept MAC (ADR-0030 MAC amendment).
    assert any(a["mac_address"] is not None for a in data["assets"])
    assert data["services"] and data["links"]
    asset_ids = {a["asset_id"] for a in data["assets"]}
    assert all(s["asset_id"] in asset_ids for s in data["services"])
    text = detail.text
    assert str(observations) not in text and "manifest_sha256" not in text


async def test_passive_with_no_imports_is_an_empty_list(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    response = await api_client.get("/api/v1/network/imports")
    assert response.status_code == 200 and response.json() == []


@pytest.mark.parametrize("bad", ["x", "A" * 64, "a" * 63, "a" * 65, "..%2f..", "a" * 64])
async def test_unknown_or_malformed_import_id_is_404_and_never_a_path(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    response = await api_client.get(f"/api/v1/network/imports/{bad}")
    assert response.status_code == 404
    body = response.json()
    if "code" in body:  # a path that never reaches the route is the router's own 404
        assert body["code"] == "import_not_found"


async def test_assets_are_capped_and_the_response_says_so(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = _import(monkeypatch, observations)
    monkeypatch.setattr(reader, "MAX_ASSETS_PER_IMPORT", 2)
    data = (await api_client.get(f"/api/v1/network/imports/{sha}")).json()
    assert len(data["assets"]) == 2 and data["truncated"] is True and data["total_assets"] > 2
    kept = {a["asset_id"] for a in data["assets"]}
    assert all(s["asset_id"] in kept for s in data["services"])


async def test_in_repository_output_directory_is_refused_with_fixed_text(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_dir = Path(__file__).resolve().parents[2] / "app"  # inside the repository, not the default
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(repo_dir))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    response = await api_client.get("/api/v1/network/imports")
    assert response.status_code == 503
    assert response.json()["code"] == "network_data_unavailable"
    assert str(repo_dir) not in response.text


async def test_a_tampered_import_is_refused_not_served(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = _import(monkeypatch, observations)
    (observations / sha / "records.json").write_text("{not json", encoding="utf-8")
    response = await api_client.get(f"/api/v1/network/imports/{sha}")
    assert response.status_code == 503 and response.json()["code"] == "network_data_unavailable"
    assert "not json" not in response.text


def test_an_unknown_mode_fails_application_startup_and_active_does_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(tmp_path / "observations"))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "bogus")
    with pytest.raises(UnknownDiscoveryModeError):
        create_app()
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "active")
    create_app()  # active is valid (ADR-0032 D3)


async def test_the_network_routes_add_no_write_method(api_client: AsyncClient) -> None:
    for method in ("post", "put", "patch", "delete"):
        response = await getattr(api_client, method)("/api/v1/network/mode")
        assert response.status_code == 405


async def test_a_large_valid_import_written_by_the_importer_can_be_read_back(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regression (review finding): an 80,000-row CSV is accepted by the importer and writes a
    ``records.json`` larger than 64 MiB; the reader must load it and the route must truncate."""
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    rows = ["address,hostname,protocol,port,state,service_name,product,version"]
    for i in range(80_000):
        rows.append(
            f"10.99.{i // 250 % 250}.{i % 250 + 1},host-{i}.lab.example,tcp,{1 + i % 60000},"
            f"open,ssh,Example SSH Server,{i % 9}.{i % 7}"
        )
    csv_path = tmp_path / "big.csv"
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    result = import_asset_list_file(csv_path, attested=True, clock=_CLOCK, output_root=observations)
    records = observations / result.manifest.source_sha256 / "records.json"
    assert records.stat().st_size > 64 * 1024 * 1024

    response = await api_client.get(f"/api/v1/network/imports/{result.manifest.source_sha256}")

    assert response.status_code == 200
    data = response.json()
    assert len(data["assets"]) == reader.MAX_ASSETS_PER_IMPORT
    assert data["truncated"] is True and data["total_assets"] > reader.MAX_ASSETS_PER_IMPORT
