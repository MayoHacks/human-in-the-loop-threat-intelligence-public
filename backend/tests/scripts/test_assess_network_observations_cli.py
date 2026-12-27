"""The assess command's output shape (18D-4): counts by default, detail and notice with --assets."""

from datetime import UTC, date, datetime

import pytest

from app.netobs.assess.compose import assess_with_rules
from app.netobs.assess.records import ImportAssessment, SnapshotDates
from scripts import assess_network_observations as cli
from tests.unit.netobs.assess.factories import imported, svc
from tests.unit.netobs.assess.test_matching import _config, _cpe, _cve, _kev, _m


def _assessment() -> ImportAssessment:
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
    record = _cve("CVE-0000-00050", (_config(_m(_cpe("1.5"))),))
    return assess_with_rules(
        current,
        None,
        snapshots=SnapshotDates(kev=date(2026, 11, 1), nvd=date(2026, 11, 2)),
        nvd_records=iter([record]),
        kev=[_kev("CVE-0000-00050")],
    )


def test_the_default_output_is_counts_only_and_has_no_cve_or_address() -> None:
    result = cli.summarize(_assessment(), assets=False, notice=None)
    text = str(result)
    assert result["by_display_status"] == {"bad": 1}
    assert result["findings"] == {"kev_version_match:medium": 1}
    assert "CVE-" not in text and "192.0.2" not in text and "notice" not in result


def test_assets_adds_detail_and_the_whole_notice() -> None:
    notice = cli.read_notice()
    result = cli.summarize(_assessment(), assets=True, notice=notice)
    assert result["notice"] == notice
    assert notice.startswith("Data sources") and "CVE Program license" in notice
    (detail,) = result["asset_details"]
    assert detail["display_status"] == "bad"
    assert any("cve:CVE-0000-00050" in e for f in detail["findings"] for e in f["evidence"])


def test_the_command_refuses_a_missing_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NETWORK_DISCOVERY_MODE", raising=False)
    with pytest.raises(SystemExit) as raised:
        cli.main(["--import-id", "a" * 64])
    assert raised.value.code == 1
    assert "error" in capsys.readouterr().err


def test_save_writes_through_the_store_and_reports_when(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = _assessment()
    saved: list[ImportAssessment] = []

    class _Stored:
        generated_at = datetime(2026, 11, 23, tzinfo=UTC)

    def fake_save(item: ImportAssessment, *, clock: object) -> _Stored:
        saved.append(item)
        return _Stored()

    monkeypatch.setattr(cli, "run_assessment", lambda _id, use_baseline=True: assessment)
    monkeypatch.setattr(cli, "save_assessment", fake_save)
    cli.main(["--import-id", "a" * 64, "--save"])
    assert saved == [assessment]
    assert "2026-11-23" in capsys.readouterr().out
    cli.main(["--import-id", "a" * 64])
    assert saved == [assessment]  # without --save nothing is written
