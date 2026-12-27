"""Injected-transport tests for Phase 16 fetching; no network access."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.publicdata._common import ParseLimits
from app.publicdata_fetch.fetcher import (
    EPSS_URL,
    NVD_URL,
    FetchInvalidDataError,
    FetchTransportError,
    TransportResponse,
    _validate_url,
    fetch_dataset,
    fetch_source,
)
from app.publicdata_fetch.store import FetchRefusedError

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "publicdata"
KEV = (FIX / "kev_format_fixture.json").read_bytes()
EPSS = (FIX / "epss_format_fixture.csv").read_bytes()
NVD_DOC = json.loads((FIX / "nvd_format_fixture.json").read_text("utf-8"))


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.value = start

    def now(self) -> datetime:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.value += timedelta(seconds=seconds)


class FakeTransport:
    def __init__(
        self,
        responses: Sequence[bytes | Exception],
        *,
        final_url: str | None = None,
        clock: FakeClock | None = None,
    ) -> None:
        self.responses = list(responses)
        self.final_url = final_url
        self.clock = clock
        self.calls: list[tuple[str, float]] = []
        self.call_times: list[datetime] = []

    def __call__(self, url: str, timeout: float) -> TransportResponse:
        self.calls.append((url, timeout))
        if self.clock is not None:
            self.call_times.append(self.clock.now())
        body = self.responses.pop(0)
        if isinstance(body, Exception):
            raise body
        return TransportResponse(
            status=200,
            final_url=self.final_url or url,
            chunks=(body[index : index + 7] for index in range(0, len(body), 7)),
        )


def test_fetch_uses_fixed_source_url_and_validates_with_16b_parser() -> None:
    transport = FakeTransport([EPSS])
    result = fetch_source(
        "epss", transport=transport, now=lambda: datetime(2026, 10, 22, tzinfo=UTC)
    )

    assert transport.calls == [(EPSS_URL, 30.0)]
    assert result.raw == EPSS
    assert result.manifest.record_count == 4
    assert result.manifest.sha256


def test_rejects_cross_host_final_response() -> None:
    transport = FakeTransport([KEV], final_url="https://attacker.example/kev.json")
    with pytest.raises(FetchRefusedError, match="source response"):
        fetch_source("cisa_kev", transport=transport, now=lambda: datetime.now(UTC))


@pytest.mark.parametrize(
    "url",
    ["http://www.cisa.gov/feed.json", "https://attacker.example/feed.json"],
)
def test_rejects_non_https_or_non_allowlisted_hosts(url: str) -> None:
    with pytest.raises(FetchRefusedError, match="approved source boundary"):
        _validate_url(url, expected_host="www.cisa.gov")


def test_enforces_size_limit_while_consuming_chunks() -> None:
    transport = FakeTransport([KEV])
    with pytest.raises(FetchRefusedError, match="exceeds the allowed size"):
        fetch_source(
            "cisa_kev",
            transport=transport,
            now=lambda: datetime.now(UTC),
            limits=ParseLimits(max_bytes=20),
        )


def test_timeout_maps_to_fixed_transport_error() -> None:
    transport = FakeTransport([TimeoutError("private detail")])
    with pytest.raises(FetchTransportError) as caught:
        fetch_source("cisa_kev", transport=transport, now=lambda: datetime.now(UTC))
    assert str(caught.value) == "The public data source could not be fetched."


def test_parse_failure_is_fixed_and_stores_nothing(tmp_path: Path) -> None:
    transport = FakeTransport([b"secret invalid payload"])
    with pytest.raises(FetchInvalidDataError):
        fetch_dataset(
            "cisa_kev",
            transport=transport,
            now=lambda: datetime.now(UTC),
            output_root=tmp_path,
        )
    assert list(tmp_path.iterdir()) == []


def test_unsafe_output_root_is_refused_before_network_request() -> None:
    repository_root = Path(__file__).resolve().parents[4]
    transport = FakeTransport([KEV])
    with pytest.raises(FetchRefusedError, match="inside the repository"):
        fetch_dataset(
            "cisa_kev",
            transport=transport,
            now=lambda: datetime.now(UTC),
            output_root=repository_root / "unignored-fetch-test-output",
        )
    assert transport.calls == []


def test_nvd_initial_download_pages_pause_six_seconds_and_keep_each_page(tmp_path: Path) -> None:
    page = dict(NVD_DOC)
    page["resultsPerPage"] = 1
    page["totalResults"] = 2
    first = dict(page, startIndex=0, vulnerabilities=page["vulnerabilities"][:1])
    second = dict(page, startIndex=1, vulnerabilities=page["vulnerabilities"][1:2])
    raw_pages = [json.dumps(first).encode(), json.dumps(second).encode()]
    transport = FakeTransport(raw_pages)
    clock = FakeClock(datetime(2026, 10, 22, tzinfo=UTC))
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        clock.sleep(seconds)

    result = fetch_dataset(
        "nvd_cve",
        transport=transport,
        now=clock.now,
        sleeper=sleeper,
        output_root=tmp_path,
        results_per_page=1,
        max_pages=3,
    )

    assert len(transport.calls) == 2
    assert [url for url, _ in transport.calls] == [
        NVD_URL + "?startIndex=0&resultsPerPage=1",
        NVD_URL + "?startIndex=1&resultsPerPage=1",
    ]
    assert sleeps == [6.0]
    assert len(result.snapshots) == 2
    assert all(
        (tmp_path / "nvd_cve" / item.manifest.sha256 / "raw.bin").is_file()
        for item in result.snapshots
    )
    assert not (tmp_path / "nvd_cve" / "last_update_run.json").exists()


def test_nvd_update_gate_is_between_runs_not_pages(tmp_path: Path) -> None:
    raw = json.dumps(NVD_DOC).encode()
    clock = FakeClock(datetime(2026, 10, 22, tzinfo=UTC))
    modified_since = clock.value - timedelta(days=1)
    first = FakeTransport([raw])
    fetch_dataset(
        "nvd_cve",
        transport=first,
        now=clock.now,
        output_root=tmp_path,
        modified_since=modified_since,
    )
    assert (tmp_path / "nvd_cve" / "last_update_run.json").is_file()

    clock.value += timedelta(hours=1)
    refused = FakeTransport([raw])
    with pytest.raises(FetchRefusedError, match="two hours"):
        fetch_dataset(
            "nvd_cve",
            transport=refused,
            now=clock.now,
            output_root=tmp_path,
            modified_since=modified_since,
        )
    assert refused.calls == []

    clock.value += timedelta(hours=1, seconds=1)
    accepted = FakeTransport([raw])
    result = fetch_dataset(
        "nvd_cve",
        transport=accepted,
        now=clock.now,
        output_root=tmp_path,
        modified_since=modified_since,
    )
    assert accepted.calls
    assert result.snapshots[0].already_stored


def test_nvd_request_window_and_pagination_validation(tmp_path: Path) -> None:
    raw = json.dumps(NVD_DOC).encode()
    page: dict[str, Any] = dict(NVD_DOC, totalResults=100, resultsPerPage=1)
    page["vulnerabilities"] = page["vulnerabilities"][:1]
    clock = FakeClock(datetime(2026, 10, 22, tzinfo=UTC))
    transport = FakeTransport([json.dumps(page).encode() for _ in range(7)], clock=clock)
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        clock.sleep(seconds)

    result = fetch_dataset(
        "nvd_cve",
        transport=transport,
        now=clock.now,
        sleeper=sleeper,
        output_root=tmp_path,
        results_per_page=1,
        max_pages=7,
    )
    assert len(result.snapshots) == 7
    assert all(
        (right - left).total_seconds() >= 6.0
        for left, right in zip(transport.call_times, transport.call_times[1:], strict=False)
    )
    assert all(
        sum(0 <= (instant - started).total_seconds() <= 30.0 for started in transport.call_times)
        <= 5
        for instant in transport.call_times
    )
    assert len(sleeps) >= 6 and all(value >= 6.0 for value in sleeps)
    assert raw


def test_update_request_has_only_approved_nvd_parameters() -> None:
    transport = FakeTransport([json.dumps(NVD_DOC).encode()])
    start = datetime(2026, 10, 1, tzinfo=UTC)
    fetch_source(
        "nvd_cve",
        transport=transport,
        now=lambda: datetime(2026, 10, 22, tzinfo=UTC),
        start_index=10,
        results_per_page=100,
        modified_since=start,
    )
    assert transport.calls[0][0] == (
        NVD_URL
        + "?startIndex=10&resultsPerPage=100&lastModStartDate=2026-10-01T00%3A00%3A00.000"
        + "&lastModEndDate=2026-10-22T00%3A00%3A00.000"
    )


def test_update_run_freezes_the_window_end_across_pages(tmp_path: Path) -> None:
    """Review finding: every page of one update run must query the same lastModEndDate."""
    clock = FakeClock(datetime(2026, 10, 22, 12, 0, tzinfo=UTC))
    doc = dict(NVD_DOC, totalResults=6)
    page = json.dumps(doc).encode()
    transport = FakeTransport([page, page], clock=clock)
    fetch_dataset(
        "nvd_cve",
        transport=transport,
        now=clock.now,
        sleeper=clock.sleep,
        output_root=tmp_path,
        results_per_page=3,
        max_pages=2,
        modified_since=clock.value - timedelta(days=1),
    )
    ends = {url.split("lastModEndDate=")[1] for url, _ in transport.calls}
    assert len(transport.calls) == 2 and len(ends) == 1


def test_invalid_update_arguments_do_not_record_the_gate(tmp_path: Path) -> None:
    """Review finding: an input error must not block a corrected retry for two hours."""
    clock = FakeClock(datetime(2026, 10, 22, 12, 0, tzinfo=UTC))
    raw = json.dumps(NVD_DOC).encode()
    since = clock.value - timedelta(days=1)
    for bad in (
        {"start_index": -1, "modified_since": since},
        {"results_per_page": 0, "modified_since": since},
        {"modified_since": clock.value + timedelta(days=1)},
    ):
        transport = FakeTransport([raw])
        with pytest.raises(FetchRefusedError):
            fetch_dataset(
                "nvd_cve", transport=transport, now=clock.now, output_root=tmp_path, **bad
            )
        assert transport.calls == []
        assert not (tmp_path / "nvd_cve" / "last_update_run.json").exists()

    ok = FakeTransport([raw])
    fetch_dataset(
        "nvd_cve", transport=ok, now=clock.now, output_root=tmp_path, modified_since=since
    )
    assert ok.calls
