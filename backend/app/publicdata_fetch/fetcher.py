"""Bounded, allowlisted acquisition of the three Phase 16 public data sources."""

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

from app.publicdata._common import ParseLimits
from app.publicdata.epss import ParsedEpss, parse_epss
from app.publicdata.errors import PublicDataError
from app.publicdata.kev import ParsedKev, parse_kev
from app.publicdata.manifest import build_manifest, manifest_to_json, sha256_hex
from app.publicdata.nvd import ParsedNvd, parse_nvd_page
from app.publicdata.records import SnapshotManifest, SourceId
from app.publicdata_fetch.store import (
    FetchError,
    FetchRefusedError,
    StoreResult,
    check_snapshot_root,
    get_snapshot_root,
    read_last_update_run,
    record_update_run_start,
    store_snapshot,
)

__all__ = [
    "FetchError",
    "FetchInvalidDataError",
    "FetchRefusedError",
    "FetchRunResult",
    "FetchSnapshotResult",
    "FetchTransportError",
    "FetchedFile",
    "TransportResponse",
    "fetch_dataset",
    "epss_archive_url",
    "fetch_source",
]

KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
EPSS_URL = "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz"
NVD_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
EPSS_ARCHIVE_HOST = "raw.githubusercontent.com"
EPSS_ARCHIVE_PATH = "/empiricalsec/epss_scores/main/{year:04d}/epss_scores-{day}.csv.gz"
EPSS_ARCHIVE_FIRST_DATE = date(2021, 4, 14)
ALLOWED_HOSTS = frozenset(
    {"www.cisa.gov", "epss.empiricalsecurity.com", "services.nvd.nist.gov", EPSS_ARCHIVE_HOST}
)
_EPSS_ARCHIVE_PATH = re.compile(
    r"/empiricalsec/epss_scores/main/(?P<year>[0-9]{4})/epss_scores-(?P=year)-[0-9]{2}-[0-9]{2}\.csv\.gz"
)
USER_AGENT = "human-in-the-loop-threat-intel-research/0.1"
TIMEOUT_SECONDS = 30.0
MAX_NVD_RESULTS_PER_PAGE = 2000
MAX_NVD_PAGES = 20
NVD_MIN_REQUEST_INTERVAL = 6.0
NVD_MAX_REQUESTS_PER_WINDOW = 5
NVD_WINDOW_SECONDS = 30.0
NVD_UPDATE_INTERVAL = timedelta(hours=2)
_CHUNK_BYTES = 64 * 1024


class FetchTransportError(FetchError):
    code = "fetch_failed"

    def __init__(self) -> None:
        super().__init__("The public data source could not be fetched.")


class FetchInvalidDataError(FetchError):
    code = "invalid_data"

    def __init__(self) -> None:
        super().__init__("The public data source returned data in an unexpected format.")


@dataclass(frozen=True)
class TransportResponse:
    status: int
    final_url: str
    chunks: Iterable[bytes]


type Transport = Callable[[str, float], TransportResponse]
type Clock = Callable[[], datetime]
type Sleeper = Callable[[float], None]
type ParsedSource = ParsedKev | ParsedEpss | ParsedNvd


@dataclass(frozen=True)
class FetchedFile:
    source: SourceId
    url: str
    raw: bytes
    parsed: ParsedSource
    manifest: SnapshotManifest


@dataclass(frozen=True)
class FetchSnapshotResult:
    manifest: SnapshotManifest
    already_stored: bool


@dataclass(frozen=True)
class FetchRunResult:
    source: SourceId
    snapshots: tuple[FetchSnapshotResult, ...]

    @property
    def record_count(self) -> int:
        return sum(item.manifest.record_count for item in self.snapshots)

    @property
    def dropped_count(self) -> int:
        return sum(item.manifest.dropped_record_count for item in self.snapshots)


def _source_url(source: SourceId) -> str:
    return {"cisa_kev": KEV_URL, "epss": EPSS_URL, "nvd_cve": NVD_URL}[source]


def epss_archive_url(day: date) -> str:
    """The one file of the dated EPSS archive for ``day`` (ADR-0029 amendment, ADR-0031 D9)."""
    path = EPSS_ARCHIVE_PATH.format(year=day.year, day=day.isoformat())
    return f"https://{EPSS_ARCHIVE_HOST}{path}"


def _validate_archive_date(day: date, *, today: date) -> None:
    if not EPSS_ARCHIVE_FIRST_DATE <= day <= today:
        raise FetchRefusedError("The EPSS archive date is outside the published range.")


def _validate_url(url: str, *, expected_host: str) -> None:
    parsed = urlsplit(url)
    if parsed.hostname == EPSS_ARCHIVE_HOST and (
        _EPSS_ARCHIVE_PATH.fullmatch(parsed.path) is None or parsed.query or parsed.fragment
    ):
        # The host serves every public GitHub repository; only the one archive path is approved.
        raise FetchRefusedError("The request URL is outside the approved source boundary.")
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_HOSTS
        or parsed.hostname != expected_host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise FetchRefusedError("The request URL is outside the approved source boundary.")


def _nvd_url(
    *,
    start_index: int,
    results_per_page: int,
    modified_since: datetime | None,
    modified_until: datetime,
) -> str:
    params: list[tuple[str, str]] = [
        ("startIndex", str(start_index)),
        ("resultsPerPage", str(results_per_page)),
    ]
    if modified_since is not None:
        params.extend(
            (
                (
                    "lastModStartDate",
                    modified_since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000"),
                ),
                (
                    "lastModEndDate",
                    modified_until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000"),
                ),
            )
        )
    return urlunsplit((*urlsplit(NVD_URL)[:3], urlencode(params), ""))


def _read_response(response: TransportResponse, *, requested_url: str, max_bytes: int) -> bytes:
    requested = urlsplit(requested_url)
    _validate_url(requested_url, expected_host=requested.hostname or "")
    final = urlsplit(response.final_url)
    if (
        response.status != 200
        or final.scheme != "https"
        or final.hostname != requested.hostname
        or final.hostname not in ALLOWED_HOSTS
        or (final.hostname == EPSS_ARCHIVE_HOST and final.path != requested.path)
        or final.port not in (None, 443)
        or final.username is not None
        or final.password is not None
    ):
        raise FetchRefusedError("The source response was refused by the host or status policy.")
    body = bytearray()
    try:
        for chunk in response.chunks:
            if not isinstance(chunk, bytes):
                raise FetchTransportError()
            if len(body) + len(chunk) > max_bytes:
                raise FetchRefusedError("The source response exceeds the allowed size.")
            body.extend(chunk)
    except FetchRefusedError:
        raise
    except FetchError:
        raise
    except Exception as exc:  # transport exceptions are never reflected to the caller
        raise FetchTransportError() from exc
    return bytes(body)


def _parse(source: SourceId, raw: bytes, limits: ParseLimits) -> ParsedSource:
    digest = sha256_hex(raw)
    try:
        if source == "cisa_kev":
            return parse_kev(raw, snapshot_sha256=digest, limits=limits)
        if source == "epss":
            return parse_epss(raw, snapshot_sha256=digest, limits=limits)
        return parse_nvd_page(raw, snapshot_sha256=digest, limits=limits)
    except PublicDataError as exc:
        raise FetchInvalidDataError() from exc


def _manifest(
    source: SourceId,
    url: str,
    raw: bytes,
    parsed: ParsedSource,
    retrieved_at: datetime,
    *,
    epss_date: date | None = None,
) -> SnapshotManifest:
    version: str | None
    source_date: date | None
    count: int
    dropped: tuple[str, ...]
    if isinstance(parsed, ParsedKev):
        version, source_date = parsed.catalog_version, parsed.released
        count, dropped = len(parsed.entries), ()
        name = "known_exploited_vulnerabilities.json"
    elif isinstance(parsed, ParsedEpss):
        version, source_date = parsed.model_version, parsed.score_date
        count, dropped = len(parsed.scores), ()
        name = (
            "epss_scores-current.csv.gz"
            if epss_date is None
            else f"epss_scores-{epss_date.isoformat()}.csv.gz"
        )
    else:
        version, source_date = None, None
        count, dropped = len(parsed.records), parsed.dropped_reasons
        name = "nvd-cves-page.json"
    return build_manifest(
        source=source,
        source_url=url,
        file_name=name,
        retrieved_at=retrieved_at,
        data=raw,
        record_count=count,
        source_version=version,
        source_date=source_date,
        dropped_reasons=dropped,
    )


def _validate_nvd_arguments(
    *,
    start_index: int,
    results_per_page: int,
    modified_since: datetime | None,
    window_end: datetime,
) -> None:
    """Refuse bad NVD arguments before any request is made or any update gate is recorded."""
    if start_index < 0 or not 1 <= results_per_page <= MAX_NVD_RESULTS_PER_PAGE:
        raise FetchRefusedError("The NVD pagination limits are invalid.")
    if modified_since is not None and (
        modified_since.tzinfo is None or modified_since > window_end
    ):
        raise FetchRefusedError("The NVD update date range is invalid.")


def fetch_source(
    source: SourceId,
    *,
    transport: Transport,
    now: Clock,
    limits: ParseLimits | None = None,
    start_index: int = 0,
    results_per_page: int = 2000,
    modified_since: datetime | None = None,
    modified_until: datetime | None = None,
    epss_date: date | None = None,
) -> FetchedFile:
    """Fetch one page from one fixed, approved source and validate it with its 16B parser."""
    active_limits = limits or ParseLimits()
    retrieved_at = now()
    if retrieved_at.tzinfo is None:
        raise FetchRefusedError("The fetch clock must return a timezone-aware datetime.")
    if epss_date is not None and source != "epss":
        raise FetchRefusedError("An archive date is only valid for EPSS.")
    if source == "nvd_cve":
        # An update run fixes its window end once and passes it to every page, so successive pages
        # query one stable result set; a lone call uses its own retrieval time.
        window_end = modified_until if modified_until is not None else retrieved_at
        _validate_nvd_arguments(
            start_index=start_index,
            results_per_page=results_per_page,
            modified_since=modified_since,
            window_end=window_end,
        )
        url = _nvd_url(
            start_index=start_index,
            results_per_page=results_per_page,
            modified_since=modified_since,
            modified_until=window_end,
        )
        host = "services.nvd.nist.gov"
    elif epss_date is not None:
        if source != "epss" or start_index != 0 or modified_since is not None:
            raise FetchRefusedError("An archive date is only valid for EPSS.")
        _validate_archive_date(epss_date, today=retrieved_at.astimezone(UTC).date())
        url = epss_archive_url(epss_date)
        host = EPSS_ARCHIVE_HOST
    else:
        if start_index != 0 or modified_since is not None:
            raise FetchRefusedError("Pagination and update dates are only valid for NVD.")
        url = _source_url(source)
        host = urlsplit(url).hostname or ""
    _validate_url(url, expected_host=host)
    try:
        response = transport(url, TIMEOUT_SECONDS)
    except FetchRefusedError:
        raise
    except FetchError:
        raise
    except Exception as exc:
        raise FetchTransportError() from exc
    raw = _read_response(response, requested_url=url, max_bytes=active_limits.max_bytes)
    parsed = _parse(source, raw, active_limits)
    if epss_date is not None and isinstance(parsed, ParsedEpss) and parsed.score_date != epss_date:
        # A file whose own date is not the date asked for would be filed under the wrong day.
        raise FetchInvalidDataError()
    manifest = _manifest(source, url, raw, parsed, retrieved_at, epss_date=epss_date)
    return FetchedFile(source=source, url=url, raw=raw, parsed=parsed, manifest=manifest)


def _pace_nvd_request(
    request_times: list[datetime], *, now: Clock, sleeper: Sleeper, previous: datetime | None
) -> datetime:
    current = now()
    wait = (
        max(0.0, NVD_MIN_REQUEST_INTERVAL - (current - previous).total_seconds())
        if previous is not None
        else 0.0
    )
    while True:
        candidate = current + timedelta(seconds=wait)
        request_times[:] = [
            started
            for started in request_times
            if (candidate - started).total_seconds() <= NVD_WINDOW_SECONDS
        ]
        if len(request_times) < NVD_MAX_REQUESTS_PER_WINDOW:
            if wait > 0:
                sleeper(wait)
            current = now()
            request_times.append(current)
            return current
        rate_wait = (
            request_times[0] + timedelta(seconds=NVD_WINDOW_SECONDS + 0.001) - current
        ).total_seconds()
        wait = max(wait, rate_wait, 0.001)
        sleeper(wait)
        current = now()
        wait = 0.0


def fetch_dataset(
    source: SourceId,
    *,
    transport: Transport,
    now: Clock,
    sleeper: Sleeper = time.sleep,
    limits: ParseLimits | None = None,
    output_root: Path | None = None,
    start_index: int = 0,
    results_per_page: int = 2000,
    max_pages: int = 1,
    modified_since: datetime | None = None,
    epss_date: date | None = None,
) -> FetchRunResult:
    """Fetch, validate, and persist one source run; each NVD page is a separate snapshot."""
    if not 1 <= max_pages <= MAX_NVD_PAGES:
        raise FetchRefusedError("The maximum number of NVD pages must be between 1 and 20.")
    if source != "nvd_cve" and (max_pages != 1 or start_index != 0 or modified_since is not None):
        raise FetchRefusedError("NVD pagination and update options are only valid for NVD.")
    if epss_date is not None and source != "epss":
        raise FetchRefusedError("An archive date is only valid for EPSS.")
    root = check_snapshot_root(
        output_root if output_root is not None else get_snapshot_root(create=False)
    )
    results: list[FetchSnapshotResult] = []
    request_times: list[datetime] = []
    previous: datetime | None = None
    window_end: datetime | None = None
    if source == "nvd_cve":
        _validate_nvd_arguments(
            start_index=start_index,
            results_per_page=results_per_page,
            modified_since=modified_since,
            window_end=now(),
        )
    if source == "nvd_cve" and modified_since is not None:
        started = now()
        if started.tzinfo is None:
            raise FetchRefusedError("The fetch clock must return a timezone-aware datetime.")
        window_end = started
        _validate_nvd_arguments(
            start_index=start_index,
            results_per_page=results_per_page,
            modified_since=modified_since,
            window_end=started,
        )
        last_started = read_last_update_run(root)
        if (
            last_started is not None
            and started.astimezone(UTC) - last_started < NVD_UPDATE_INTERVAL
        ):
            raise FetchRefusedError("NVD update runs must be at least two hours apart.")
        record_update_run_start(root, started)

    page_start = start_index
    for _ in range(max_pages if source == "nvd_cve" else 1):
        if source == "nvd_cve":
            previous = _pace_nvd_request(request_times, now=now, sleeper=sleeper, previous=previous)
        fetched = fetch_source(
            source,
            transport=transport,
            now=now,
            limits=limits,
            start_index=page_start,
            results_per_page=results_per_page,
            modified_since=modified_since,
            modified_until=window_end,
            epss_date=epss_date,
        )
        if fetched.manifest.sha256 != sha256_hex(fetched.raw):
            raise FetchInvalidDataError()
        if output_root is None:
            root = get_snapshot_root()
        stored: StoreResult = store_snapshot(
            root,
            source=source,
            sha256=fetched.manifest.sha256,
            raw=fetched.raw,
            manifest_json=manifest_to_json(fetched.manifest),
        )
        results.append(FetchSnapshotResult(fetched.manifest, stored.already_stored))
        if source != "nvd_cve" or not isinstance(fetched.parsed, ParsedNvd):
            break
        page_count = len(fetched.parsed.records) + len(fetched.parsed.dropped_reasons)
        if page_count < results_per_page:
            break
        if (
            fetched.parsed.total_results is not None
            and page_start + page_count >= fetched.parsed.total_results
        ):
            break
        page_start += results_per_page
    return FetchRunResult(source=source, snapshots=tuple(results))
