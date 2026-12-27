"""The dated EPSS archive as a fetch source (ADR-0029 amendment, ADR-0031 D9); no network access."""

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.publicdata_fetch.fetcher import (
    EPSS_ARCHIVE_HOST,
    FetchInvalidDataError,
    _validate_url,
    epss_archive_url,
    fetch_dataset,
    fetch_source,
)
from app.publicdata_fetch.store import FetchRefusedError

from .test_fetcher import FakeTransport

NOW = datetime(2026, 11, 25, tzinfo=UTC)


def _file(day: str, *, version: str = "v0000.00.01") -> bytes:
    """An invented file in the archive's layout (rows are not EPSS data)."""
    return (
        f"#model_version:{version},score_date:{day}T00:00:00+0000\n"
        "cve,epss,percentile\n"
        "CVE-0000-00001,0.00500,0.40000\n"
        "CVE-0000-00002,0.97000,0.99900\n"
    ).encode()


def test_the_url_is_built_only_from_a_date() -> None:
    assert epss_archive_url(date(2023, 5, 1)) == (
        "https://raw.githubusercontent.com/empiricalsec/epss_scores/main/2023/"
        "epss_scores-2023-05-01.csv.gz"
    )


def test_a_dated_fetch_stores_the_file_under_its_own_date_and_model_version() -> None:
    transport = FakeTransport([_file("2023-05-01")])
    result = fetch_source("epss", transport=transport, now=lambda: NOW, epss_date=date(2023, 5, 1))
    assert transport.calls == [(epss_archive_url(date(2023, 5, 1)), 30.0)]
    assert result.manifest.source_date == date(2023, 5, 1)
    assert result.manifest.source_version == "v0000.00.01"
    assert result.manifest.file_name == "epss_scores-2023-05-01.csv.gz"
    assert result.manifest.record_count == 2


def test_a_file_dated_differently_from_the_request_is_refused_and_not_stored(
    tmp_path: Path,
) -> None:
    transport = FakeTransport([_file("2023-05-02")])
    with pytest.raises(FetchInvalidDataError):
        fetch_dataset(
            "epss",
            transport=transport,
            now=lambda: NOW,
            output_root=tmp_path,
            epss_date=date(2023, 5, 1),
        )
    assert list(tmp_path.iterdir()) == []


def test_a_dated_fetch_is_stored_as_an_epss_snapshot(tmp_path: Path) -> None:
    transport = FakeTransport([_file("2023-05-01")])
    run = fetch_dataset(
        "epss",
        transport=transport,
        now=lambda: NOW,
        output_root=tmp_path,
        epss_date=date(2023, 5, 1),
    )
    assert run.source == "epss" and run.snapshots[0].already_stored is False


@pytest.mark.parametrize("day", [date(2021, 4, 13), date(2026, 11, 26)])
def test_a_date_outside_the_published_range_is_refused_before_any_request(day: date) -> None:
    transport = FakeTransport([_file("2023-05-01")])
    with pytest.raises(FetchRefusedError, match="published range"):
        fetch_source("epss", transport=transport, now=lambda: NOW, epss_date=day)
    assert transport.calls == []


@pytest.mark.parametrize("source", ["cisa_kev", "nvd_cve"])
def test_a_date_is_refused_for_the_other_sources(source: str) -> None:
    transport = FakeTransport([b"{}"])
    with pytest.raises(FetchRefusedError, match="only valid for EPSS"):
        fetch_source(
            source,  # type: ignore[arg-type]
            transport=transport,
            now=lambda: NOW,
            epss_date=date(2023, 5, 1),
        )
    assert transport.calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/other-owner/other-repo/main/2023/epss_scores-2023-05-01.csv.gz",
        "/empiricalsec/epss_scores/main/2023/other.csv.gz",
        "/empiricalsec/epss_scores/main/2023/../../x/epss_scores-2023-05-01.csv.gz",
        "/empiricalsec/epss_scores/dev/2023/epss_scores-2023-05-01.csv.gz",
        "/empiricalsec/epss_scores/main/2023/epss_scores-2023-05-01.csv.gz/extra",
        "/empiricalsec/epss_scores/main/2021/epss_scores-2024-01-01.csv.gz",
        "/",
    ],
)
def test_the_archive_host_is_approved_for_one_path_shape_only(path: str) -> None:
    with pytest.raises(FetchRefusedError, match="approved source boundary"):
        _validate_url(f"https://{EPSS_ARCHIVE_HOST}{path}", expected_host=EPSS_ARCHIVE_HOST)


@pytest.mark.parametrize("suffix", ["?token=1", "#frag"])
def test_the_archive_url_takes_no_query_or_fragment(suffix: str) -> None:
    url = epss_archive_url(date(2023, 5, 1)) + suffix
    with pytest.raises(FetchRefusedError, match="approved source boundary"):
        _validate_url(url, expected_host=EPSS_ARCHIVE_HOST)


def test_a_redirect_to_another_path_on_the_same_host_is_refused() -> None:
    other = "https://raw.githubusercontent.com/other-owner/other-repo/main/x.csv.gz"
    transport = FakeTransport([_file("2023-05-01")], final_url=other)
    with pytest.raises(FetchRefusedError, match="source response"):
        fetch_source("epss", transport=transport, now=lambda: NOW, epss_date=date(2023, 5, 1))


def test_the_default_epss_fetch_is_unchanged() -> None:
    transport = FakeTransport([_file("2026-11-22")])
    result = fetch_source("epss", transport=transport, now=lambda: NOW)
    assert result.url.startswith("https://epss.empiricalsecurity.com/")
    assert result.manifest.file_name == "epss_scores-current.csv.gz"
