"""HTTP tests for the local report routes (ADR-0018 amendment 2026-11-24, 18H).

One ``POST`` creates a report, two ``GET`` routes list and read them. Imports come from the real
importer (synthetic fixture) in a temporary directory; the saved assessment is the real one with
two findings added by hand (a possible known-exploited match on the web host, a baseline deviation
on the database host), so a report has something to copy.
"""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.clock import FixedClock
from app.netobs import reader, reports
from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.records import Finding, SnapshotDates
from app.netobs.assess.store import save_assessment
from app.netobs.data_notice import DATA_NOTICE
from app.netobs.importer import ENV_OUTPUT_DIR, import_nmap_file

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "netobs" / "synthetic_nmap.xml"
_CLOCK = FixedClock(datetime(2026, 11, 24, 12, 0, tzinfo=UTC))
WEB, DB = "192.0.2.10", "192.0.2.20"


@pytest.fixture
def observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "observations"
    monkeypatch.setenv(ENV_OUTPUT_DIR, str(out))
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    return out


def _prepare(out: Path, *, save: bool = True, snapshots: bool = True) -> tuple[str, dict[str, str]]:
    sha = import_nmap_file(
        FIXTURE, attested=True, clock=_CLOCK, output_root=out
    ).manifest.source_sha256
    base = assess_with_rules(
        reader.load_import(sha, out),
        None,
        snapshots=SnapshotDates(kev=date(2026, 11, 1), nvd=date(2026, 11, 2))
        if snapshots
        else SnapshotDates(),
    )
    kev = Finding(
        category="kev_version_match",
        rule="kev-version-match-v1",
        confidence="high",
        evidence=("cve:CVE-0000-00099", "service:tcp/443"),
    )
    deviation = Finding(
        category="baseline_deviation",
        rule="baseline-deviation-v2",
        confidence="high",
        evidence=("new-port:tcp/49152",),
    )
    changed = tuple(
        item.model_copy(update={"findings": (kev,)})
        if item.address == WEB
        else item.model_copy(update={"findings": (deviation,)})
        if item.address == DB
        else item
        for item in base.assessments
    )
    if save:
        save_assessment(
            base.model_copy(update={"assessments": changed}), clock=_CLOCK, output_root=out
        )
    return sha, {item.address: item.asset_id for item in base.assessments}


def _url(sha: str, tail: str = "") -> str:
    return f"/api/v1/network/imports/{sha}/reports{tail}"


async def _create(
    client: AsyncClient, sha: str, asset: str, categories: list[str], note: str = ""
) -> dict[str, object]:
    response = await client.post(
        _url(sha), json={"asset_id": asset, "categories": categories, "note": note}
    )
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


async def test_a_report_is_created_with_the_evidence_copied_from_the_assessment(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)

    response = await api_client.post(
        _url(sha),
        json={"asset_id": ids[WEB], "categories": ["kev_version_match"], "note": " seen on site "},
    )

    assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["import_id"] == sha and data["note"] == "seen on site"
    assert data["asset"]["address"] == WEB and data["asset"]["subnet"] == "192.0.2.0/24"
    assert data["findings"][0]["evidence"][0] == "cve:CVE-0000-00099"
    assert data["data_origin"] == "local_network_observation"
    assert "Contains local network data" in data["data_label"]
    assert "not reviewed by a person" in data["assessment_label"]
    assert data["data_notice"] == DATA_NOTICE  # a KEV finding needs the whole notice
    assert (observations / "reports" / sha / f"{data['report_id']}.json").is_file()
    assert str(observations) not in response.text


async def test_the_notice_follows_the_public_dataset_content_a_report_shows(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations, snapshots=False)
    plain = await _create(api_client, sha, ids[DB], ["baseline_deviation"], "new port")
    assert plain["data_notice"] is None  # no CVE, no snapshot date, no Bad or Good status
    assert str(plain["status_words"]).startswith("Unknown: could not be assessed")


async def test_a_report_that_shows_snapshot_dates_carries_the_notice(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    data = await _create(api_client, sha, ids[DB], ["baseline_deviation"], "new port")
    assert data["data_notice"] == DATA_NOTICE


async def test_reports_are_listed_newest_first_and_read_one_at_a_time(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    first = await _create(api_client, sha, ids[WEB], ["kev_version_match"])
    second = await _create(api_client, sha, ids[DB], [], "only a note")

    listed = await api_client.get(_url(sha))
    assert listed.status_code == 200 and listed.headers["cache-control"] == "no-store"
    rows = listed.json()
    assert {row["report_id"] for row in rows} == {first["report_id"], second["report_id"]}
    assert all(
        set(row) == {"report_id", "created_at", "asset_id", "categories", "has_note"}
        for row in rows
    )
    one = await api_client.get(_url(sha, f"/{first['report_id']}"))
    assert one.status_code == 200 and one.json() == first
    assert one.headers["cache-control"] == "no-store"


async def test_the_markdown_export_is_a_labeled_download(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    hostile = "```\n## Injected\n"
    report = await _create(api_client, sha, ids[WEB], ["kev_version_match"], hostile)

    response = await api_client.get(_url(sha, f"/{report['report_id']}?format=markdown"))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"] == (
        f'attachment; filename="report-{str(report["report_id"])[:12]}.md"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    text = response.text
    assert "Contains local network data" in text and "not reviewed by a person" in text
    assert DATA_NOTICE in text and "CVE-0000-00099" in text
    assert "````text\n" + hostile.strip("\n") in text  # the note cannot close its fence


async def test_an_unknown_export_format_is_refused(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    report = await _create(api_client, sha, ids[WEB], [], "n")
    response = await api_client.get(_url(sha, f"/{report['report_id']}?format=pdf"))
    assert response.status_code == 422


async def test_with_the_mode_off_every_report_route_is_a_404(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _prepare(observations)
    report = await _create(api_client, sha, ids[WEB], [], "n")
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "off")

    calls = [
        await api_client.post(_url(sha), json={"asset_id": ids[WEB], "note": "n"}),
        await api_client.post(
            _url(sha), content="not json", headers={"content-type": "text/plain"}
        ),
        await api_client.get(_url(sha)),
        await api_client.get(_url(sha, f"/{report['report_id']}")),
        await api_client.get(_url(sha, f"/{report['report_id']}?format=markdown")),
    ]
    for response in calls:
        assert response.status_code == 404, response.text
        assert response.json()["code"] == "network_discovery_disabled"


async def test_a_malformed_identifier_is_not_a_path(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    body = {"asset_id": ids[WEB], "note": "n"}
    assert (await api_client.post(_url("A" * 64), json=body)).status_code == 404
    assert (await api_client.post(_url("a" * 63), json=body)).status_code == 404
    assert (await api_client.get(_url("..%2Fx"))).status_code == 404
    assert (await api_client.get(_url(sha, "/..%2F..%2Fx"))).status_code == 404
    unknown = await api_client.get(_url(sha, f"/{'f' * 64}"))
    assert unknown.status_code == 404 and unknown.json()["code"] == "report_not_found"
    no_import = await api_client.get(_url("f" * 64))
    assert no_import.status_code == 404 and no_import.json()["code"] == "import_not_found"


async def test_no_saved_assessment_is_a_404_and_nothing_is_written(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations, save=False)
    response = await api_client.post(_url(sha), json={"asset_id": ids[WEB], "note": "n"})
    assert response.status_code == 404 and response.json()["code"] == "assessment_not_found"
    assert not (observations / "reports").exists()


async def test_a_forged_field_is_refused_and_never_stored(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    for extra in (
        {"evidence": ["cve:CVE-2099-0001"]},
        {"status": "good"},
        {"findings": [{"category": "kev_version_match"}]},
        {"report_id": "0" * 64},
    ):
        response = await api_client.post(
            _url(sha), json={"asset_id": ids[WEB], "note": "SECRET-NOTE-TEXT", **extra}
        )
        assert response.status_code == 422, extra
        assert response.json()["code"] == "validation_error"
        assert "SECRET-NOTE-TEXT" not in response.text  # a rejected body is never echoed
    assert not (observations / "reports").exists()


async def test_a_bad_choice_is_a_422_and_nothing_is_written(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    cases = [
        {"asset_id": "not-an-asset", "note": "n"},  # a device that is not in the import
        {"asset_id": ids[WEB], "categories": ["baseline_deviation"]},  # that device lacks it
        {"asset_id": ids[WEB]},  # nothing chosen and no note
        {"asset_id": ids[WEB], "note": "   "},
    ]
    for body in cases:
        response = await api_client.post(_url(sha), json=body)
        assert response.status_code == 422, body
        assert response.json()["code"] == "report_invalid"
    assert not (observations / "reports").exists()


async def test_the_size_limits_are_enforced(api_client: AsyncClient, observations: Path) -> None:
    sha, ids = _prepare(observations)
    too_long = await api_client.post(
        _url(sha), json={"asset_id": ids[WEB], "note": "x" * (reports.MAX_NOTE_CHARS + 1)}
    )
    assert too_long.status_code == 422 and too_long.json()["code"] == "validation_error"
    exactly = await api_client.post(
        _url(sha), json={"asset_id": ids[WEB], "note": "y" * reports.MAX_NOTE_CHARS}
    )
    assert exactly.status_code == 201
    seven = await api_client.post(
        _url(sha), json={"asset_id": ids[WEB], "categories": ["epss_high"] * 7}
    )
    assert seven.status_code == 422
    huge = await api_client.post(
        _url(sha),
        json={"asset_id": ids[WEB], "note": "n", "pad": "z" * (reports.MAX_REQUEST_BYTES + 1)},
    )
    assert huge.status_code == 413 and huge.json()["code"] == "report_too_large"
    assert len(list((observations / "reports" / sha).glob("*.json"))) == 1


async def test_only_a_json_body_is_accepted(api_client: AsyncClient, observations: Path) -> None:
    sha, ids = _prepare(observations)
    form = await api_client.post(_url(sha), data={"asset_id": ids[WEB], "note": "n"})
    assert form.status_code == 415 and form.json()["code"] == "report_unsupported_media_type"
    plain = await api_client.post(
        _url(sha),
        content=json.dumps({"asset_id": ids[WEB], "note": "n"}),
        headers={"content-type": "text/plain"},
    )
    assert plain.status_code == 415
    assert not (observations / "reports").exists()


async def test_the_per_import_cap_is_a_409(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _prepare(observations)
    monkeypatch.setattr(reports, "MAX_REPORTS_PER_IMPORT", 1)
    await _create(api_client, sha, ids[WEB], [], "first")
    response = await api_client.post(_url(sha), json={"asset_id": ids[WEB], "note": "second"})
    assert response.status_code == 409 and response.json()["code"] == "report_limit_reached"


async def test_there_is_no_route_to_change_or_remove_a_report(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    report = await _create(api_client, sha, ids[WEB], [], "keep me")
    url = _url(sha, f"/{report['report_id']}")
    for method in ("put", "patch", "delete"):
        assert (await api_client.request(method.upper(), url)).status_code == 405
    assert (await api_client.get(url)).status_code == 200


async def test_a_report_file_that_was_altered_is_a_503_with_fixed_text(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, ids = _prepare(observations)
    report = await _create(api_client, sha, ids[WEB], [], "original")
    path = observations / "reports" / sha / f"{report['report_id']}.json"
    altered = json.loads(path.read_text("utf-8"))
    altered["note"] = "changed after the fact"
    path.write_text(json.dumps(altered), encoding="utf-8")

    response = await api_client.get(_url(sha, f"/{report['report_id']}"))

    assert response.status_code == 503 and response.json()["code"] == "network_data_unavailable"
    assert str(observations) not in response.text and "changed after" not in response.text
    listed = await api_client.get(_url(sha))
    assert listed.status_code == 200 and listed.json() == []  # skipped, never reported


async def test_a_streamed_body_with_no_declared_length_is_cut_off_at_the_limit(
    api_client: AsyncClient, observations: Path
) -> None:
    sha, _ids = _prepare(observations)
    chunks_read: list[int] = []

    async def chunks() -> AsyncIterator[bytes]:
        for index in range(6):  # six 8 KiB pieces: far over the 16 KiB limit
            chunks_read.append(index)
            yield b"x" * 8192

    response = await api_client.post(
        _url(sha), content=chunks(), headers={"content-type": "application/json"}
    )

    assert response.status_code == 413 and response.json()["code"] == "report_too_large"
    assert not (observations / "reports").exists()


async def test_the_body_checks_run_before_the_body_is_validated(
    api_client: AsyncClient, observations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _prepare(observations)
    # An invalid-JSON body that is over the limit is a 413, not a parse error: it is never parsed.
    huge_invalid = b"{" + b"z" * (reports.MAX_REQUEST_BYTES + 10)
    response = await api_client.post(
        _url(sha), content=huge_invalid, headers={"content-type": "application/json"}
    )
    assert response.status_code == 413
    # With the mode off, a wrong content type is still a 404: the mode is checked first.
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "off")
    off = await api_client.post(_url(sha), content="x", headers={"content-type": "text/plain"})
    assert off.status_code == 404
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")
    ok = await api_client.post(_url(sha), json={"asset_id": ids[WEB], "note": "n"})
    assert ok.status_code == 201  # a body within the limit still reaches validation and the writer
