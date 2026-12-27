"""Device-name routes (Phase 19I; ADR-0030 amendment of 2026-11-26, item 4; ADR-0018 amendment).

Imports come from the real CSV importer in a temporary directory outside the repository. MACs are
in the documentation range (RFC 9542) and every name is invented. Nothing here is real network data.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.clock import FixedClock
from app.netobs import labels, reader
from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.records import SnapshotDates
from app.netobs.assess.store import save_assessment
from app.netobs.importer import ENV_OUTPUT_DIR, import_asset_list_file

_CLOCK = FixedClock(datetime(2027, 1, 2, 12, 0, tzinfo=UTC))
A, B = "192.0.2.10", "192.0.2.20"
MAC_A = "00:00:5E:00:53:0A"
MAC_B = "00:00:5E:00:53:0B"
NAME = "Hallway printer"
BASE = "/api/v1/network"


@pytest.fixture
def observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "observations"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    return out


def _spellings(mac: str) -> set[str]:
    colon = mac.upper()
    return {colon, colon.lower(), colon.replace(":", "-"), colon.lower().replace(":", "-")}


_MACS = _spellings(MAC_A) | _spellings(MAC_B) | {MAC_A.replace(":", "").lower()}


def _prepare(out: Path) -> tuple[str, dict[str, str]]:
    source = out.parent / "assets.csv"
    source.write_text(
        f"address,hostname,mac\n{A},printer.example,{MAC_A}\n{B},camera.example,{MAC_B}\n",
        encoding="utf-8",
    )
    sha = import_asset_list_file(
        source, attested=True, clock=_CLOCK, output_root=out
    ).manifest.source_sha256
    imported = reader.load_import(sha, out)
    save_assessment(
        assess_with_rules(
            imported, None, snapshots=SnapshotDates(kev=date(2027, 1, 1), nvd=date(2027, 1, 1))
        ),
        clock=_CLOCK,
        output_root=out,
    )
    return sha, {a.address: a.asset_id for a in imported.assets}


def _body(
    sha: str, asset: str, action: str, *, name: str | None = None, based_on: int = 0, **extra: Any
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "import_id": sha,
        "asset_id": asset,
        "action": action,
        "based_on": based_on,
    }
    if name is not None:
        body["name"] = name
    return {**body, **extra}


def _assert_no_key(text: str, where: str) -> None:
    for spelling in _MACS:
        assert spelling not in text, f"a MAC appears in {where}"


async def test_nothing_is_served_or_written_while_the_mode_is_off(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _prepare(observations)
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "off")

    read = await api_client.get(f"{BASE}/imports/{sha}/labels")
    write = await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME))

    assert (read.status_code, write.status_code) == (404, 404)
    assert read.json()["code"] == write.json()["code"] == "network_discovery_disabled"
    assert not (observations / "labels").exists()


async def test_a_name_is_set_listed_locked_and_unlocked_over_http(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)

    empty = await api_client.get(f"{BASE}/imports/{sha}/labels")
    named = await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME))
    locked = await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "lock", based_on=1))
    refused = await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "set", name="Other", based_on=2)
    )
    unconfirmed = await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "unlock", based_on=2)
    )
    unlocked = await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "unlock", based_on=2, confirm_unlock=True)
    )
    listed = await api_client.get(f"{BASE}/imports/{sha}/labels")

    assert empty.json() == {"labels": [], "unmatched_labels": 0}
    assert named.status_code == 200
    assert named.json()["name"] == NAME and named.json()["identified_by"] == "hardware_address"
    assert (locked.json()["locked"], locked.json()["sequence"]) == (True, 2)
    assert refused.status_code == 409 and refused.json()["code"] == "label_locked"
    assert unconfirmed.status_code == 422 and unconfirmed.json()["code"] == "label_invalid"
    assert unlocked.status_code == 200 and unlocked.json()["locked"] is False
    assert [e["action"] for e in listed.json()["labels"][0]["history"]] == [
        "set",
        "lock",
        "unlock",
    ]
    for response in (empty, named, locked, refused, unconfirmed, unlocked, listed):
        assert response.headers["cache-control"] == "no-store"


async def test_a_stale_write_is_refused_with_the_refreshed_view(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME))

    stale = await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "set", name="From an old tab", based_on=0)
    )

    assert stale.status_code == 409 and stale.json()["code"] == "label_stale"
    current = stale.json()["details"]["current"]
    assert (current["name"], current["sequence"]) == (NAME, 1)
    _assert_no_key(stale.text, "a stale-write response")


@pytest.mark.parametrize(
    "name", ["", "   ", "x" * 81, "Hall\u200bway", "Hall\u202eway", "Hall\nway", " Hallway"]
)
async def test_a_bad_name_is_refused_with_fixed_text_and_saves_nothing(
    api_client: AsyncClient, observations: Path, name: str
) -> None:
    sha, ids = _prepare(observations)

    response = await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=name))

    assert response.status_code == 422 and response.json()["code"] == "label_invalid"
    assert name.strip() == "" or name not in response.text
    assert not (observations / "labels" / "events.jsonl").exists()


async def test_unknown_fields_a_missing_name_and_a_foreign_device_are_refused(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)

    extra = await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME, key=MAC_A)
    )
    no_action = await api_client.post(f"{BASE}/labels", json={"import_id": sha, "asset_id": "x"})
    no_name = await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set"))
    foreign = await api_client.post(f"{BASE}/labels", json=_body(sha, "nobody", "set", name=NAME))
    gone = await api_client.post(f"{BASE}/labels", json=_body("f" * 64, ids[A], "set", name=NAME))
    bad_id = await api_client.get(f"{BASE}/imports/not-a-hash/labels")

    assert extra.status_code == 422 and MAC_A not in extra.text
    assert no_action.status_code == 422
    assert no_name.status_code == 422 and no_name.json()["code"] == "label_invalid"
    assert foreign.status_code == 422 and foreign.json()["code"] == "label_invalid"
    assert gone.status_code == 404 and gone.json()["code"] == "import_not_found"
    assert bad_id.status_code == 404


async def test_the_body_is_checked_before_it_is_read(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    good = json.dumps(_body(sha, ids[A], "set", name=NAME))

    wrong_type = await api_client.post(
        f"{BASE}/labels", content=good, headers={"content-type": "text/plain"}
    )
    too_big = await api_client.post(
        f"{BASE}/labels",
        content=json.dumps(_body(sha, ids[A], "set", name="x", pad="y" * labels.MAX_REQUEST_BYTES)),
        headers={"content-type": "application/json"},
    )

    async def chunks() -> Any:
        for _ in range(8):
            yield b"x" * (labels.MAX_REQUEST_BYTES // 4)

    streamed = await api_client.post(
        f"{BASE}/labels", content=chunks(), headers={"content-type": "application/json"}
    )

    assert (
        wrong_type.status_code == 415
        and wrong_type.json()["code"] == "label_unsupported_media_type"
    )
    assert too_big.status_code == 413 and too_big.json()["code"] == "label_too_large"
    assert streamed.status_code == 413
    assert not (observations / "labels").exists()


async def test_no_label_route_or_log_carries_the_hardware_address_but_the_one_file_does(
    api_client: AsyncClient, observations: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    sha, ids = _prepare(observations)
    pages = [
        await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME)),
        await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "lock", based_on=1)),
        await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "clear", based_on=2)),
        await api_client.post(
            f"{BASE}/labels", json=_body(sha, ids[A], "set", name="x", based_on=0)
        ),
        await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "link", based_on=0)),
        await api_client.get(f"{BASE}/imports/{sha}/labels"),
    ]
    assert [p.status_code for p in pages] == [200, 200, 409, 409, 409, 200]
    for index, response in enumerate(pages):
        _assert_no_key(response.text, f"label response {index}")
        _assert_no_key(json.dumps(dict(response.headers)), f"label response {index} headers")
        assert "192.0.2" not in response.text, f"an address appears in label response {index}"
    _assert_no_key(caplog.text, "a log line")
    assert "192.0.2" not in caplog.text

    carriers = {
        path.relative_to(observations).as_posix()
        for path in observations.rglob("*")
        if path.is_file()
        and any(spelling.encode() in path.read_bytes() for spelling in _spellings(MAC_A))
    }
    assert carriers == {f"{sha}/records.json", "labels/events.jsonl"}  # the import and the store


async def test_a_damaged_store_answers_with_fixed_text_and_names_nothing(
    api_client: AsyncClient, observations: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    sha, ids = _prepare(observations)
    await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME))
    (observations / "labels" / "events.jsonl").write_text(f"{NAME} {MAC_A}\n", encoding="utf-8")

    read = await api_client.get(f"{BASE}/imports/{sha}/labels")
    write = await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "set", name="x", based_on=1)
    )

    for response in (read, write):
        assert response.status_code == 503
        assert response.json()["code"] == "network_data_unavailable"
        for secret in (NAME, "192.0.2", *_MACS):
            assert secret not in response.text
            assert secret not in caplog.text


async def test_a_report_copies_the_name_from_the_store_only_when_asked(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME))
    url = f"{BASE}/imports/{sha}/reports"

    plain = await api_client.post(url, json={"asset_id": ids[A], "note": "seen on site"})
    with_label = await api_client.post(
        url, json={"asset_id": ids[A], "note": "seen on site", "include_label": True}
    )
    unnamed = await api_client.post(
        url, json={"asset_id": ids[B], "note": "seen on site", "include_label": True}
    )
    forged = await api_client.post(
        url, json={"asset_id": ids[A], "note": "x", "label": {"name": "Forged"}}
    )
    markdown = await api_client.get(f"{url}/{with_label.json()['report_id']}?format=markdown")

    assert plain.status_code == with_label.status_code == unnamed.status_code == 201
    assert plain.json()["label"] is None and unnamed.json()["label"] is None
    assert with_label.json()["label"]["name"] == NAME
    assert with_label.json()["report_id"] != plain.json()["report_id"]
    assert forged.status_code == 422  # the browser can't supply a name; the server copies it
    assert "## Your label" in markdown.text and f"\n{NAME}\n" in markdown.text
    for response in (plain, with_label, unnamed, markdown):
        _assert_no_key(response.text, "a report")


async def test_a_report_keeps_the_name_it_copied_after_the_name_changes(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    await api_client.post(f"{BASE}/labels", json=_body(sha, ids[A], "set", name=NAME))
    report = await api_client.post(
        f"{BASE}/imports/{sha}/reports",
        json={"asset_id": ids[A], "note": "n", "include_label": True},
    )
    await api_client.post(
        f"{BASE}/labels", json=_body(sha, ids[A], "set", name="Spare printer", based_on=1)
    )

    again = await api_client.get(f"{BASE}/imports/{sha}/reports/{report.json()['report_id']}")

    assert again.status_code == 200 and again.json()["label"]["name"] == NAME
