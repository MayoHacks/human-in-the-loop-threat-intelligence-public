"""CLI behavior stays fixed-text and dry-run never makes a request."""

import json
import urllib.request
from pathlib import Path

import pytest

from app.publicdata_fetch.store import FetchRefusedError
from scripts import fetch_public_dataset


def test_dry_run_reports_fixed_url_and_limits_without_fetching(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fetch_public_dataset.main(["--source", "cisa_kev", "--dry-run"])

    result = json.loads(capsys.readouterr().out)
    assert result["source"] == "cisa_kev"
    assert result["url"].startswith("https://www.cisa.gov/")
    assert result["limits"]["timeout_seconds"] == 30.0
    assert result["dry_run"] is True


def test_dry_run_rejects_non_nvd_options_with_fixed_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as caught:
        fetch_public_dataset.main(["--source", "epss", "--max-pages", "2", "--dry-run"])

    assert caught.value.code == 2
    captured = capsys.readouterr()
    assert "NVD pagination" in captured.err
    assert "private" not in captured.err


def test_cli_success_output_contains_only_counts_and_hashes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from datetime import UTC, datetime

    from app.publicdata.manifest import build_manifest
    from app.publicdata_fetch.fetcher import FetchRunResult, FetchSnapshotResult

    manifest = build_manifest(
        source="cisa_kev",
        source_url="https://www.cisa.gov/example",
        file_name="fixture.json",
        retrieved_at=datetime(2026, 10, 22, tzinfo=UTC),
        data=b"fixture",
        record_count=1,
    )
    monkeypatch.setattr(
        fetch_public_dataset,
        "fetch_dataset",
        lambda *args, **kwargs: FetchRunResult("cisa_kev", (FetchSnapshotResult(manifest, False),)),
    )
    monkeypatch.setattr(fetch_public_dataset, "get_snapshot_root", lambda *, create: tmp_path)

    fetch_public_dataset.main(["--source", "cisa_kev"])

    output = json.loads(capsys.readouterr().out)
    assert output["record_count"] == 1
    assert output["sha256"] == manifest.sha256
    assert "fixture" not in json.dumps(output)


def test_cli_parse_error_has_fixed_error_shape(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.publicdata_fetch.fetcher import FetchInvalidDataError

    monkeypatch.setattr(fetch_public_dataset, "get_snapshot_root", lambda *, create: Path("/tmp"))
    monkeypatch.setattr(
        fetch_public_dataset,
        "fetch_dataset",
        lambda *args, **kwargs: (_ for _ in ()).throw(FetchInvalidDataError()),
    )
    with pytest.raises(SystemExit) as caught:
        fetch_public_dataset.main(["--source", "cisa_kev"])
    assert caught.value.code == 3
    error = json.loads(capsys.readouterr().err)
    assert error == {
        "error": "invalid_data",
        "message": "The public data source returned data in an unexpected format.",
    }


def test_the_archive_host_redirect_may_only_repeat_the_approved_path() -> None:
    base = "https://raw.githubusercontent.com/empiricalsec/epss_scores/main/2023/"
    approved = base + "epss_scores-2023-05-01.csv.gz"
    handler = fetch_public_dataset._SafeRedirectHandler("raw.githubusercontent.com")
    request = urllib.request.Request(approved)
    other_repo = "https://raw.githubusercontent.com/other-owner/other-repo/main/x.csv.gz"
    for target in (other_repo, approved + "?x=1"):
        with pytest.raises(FetchRefusedError, match="archive host"):
            handler.redirect_request(request, None, 302, "Found", {}, target)  # type: ignore[no-untyped-call]
