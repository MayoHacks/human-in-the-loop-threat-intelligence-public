"""Fetch one approved Phase 16 public dataset snapshot (ADR-0029)."""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import NoReturn
from urllib.parse import urlsplit

from app.publicdata._common import ParseLimits
from app.publicdata.records import SourceId
from app.publicdata_fetch.fetcher import (
    ALLOWED_HOSTS,
    EPSS_ARCHIVE_HOST,
    MAX_NVD_PAGES,
    MAX_NVD_RESULTS_PER_PAGE,
    NVD_MAX_REQUESTS_PER_WINDOW,
    NVD_MIN_REQUEST_INTERVAL,
    NVD_WINDOW_SECONDS,
    TIMEOUT_SECONDS,
    FetchError,
    FetchTransportError,
    TransportResponse,
    fetch_dataset,
)
from app.publicdata_fetch.store import FetchRefusedError, get_snapshot_root

_CHUNK_BYTES = 64 * 1024


class _FixedErrorArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command arguments.\n")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, expected_host: str) -> None:
        super().__init__()
        self.expected_host = expected_host
        self.redirects = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        old_host = urlsplit(req.full_url).hostname
        target = urlsplit(newurl)
        if (
            target.scheme != "https"
            or target.hostname not in ALLOWED_HOSTS
            or target.hostname != self.expected_host
            or target.hostname != old_host
            or target.username is not None
            or target.password is not None
            or target.port not in (None, 443)
        ):
            raise FetchRefusedError("A cross-host or non-HTTPS redirect was refused.")
        if target.hostname == EPSS_ARCHIVE_HOST and (
            target.path != urlsplit(req.full_url).path or target.query or target.fragment
        ):
            # The archive host serves every public GitHub repository: a redirect may only
            # repeat the one approved path, and is refused before the new request is made.
            raise FetchRefusedError("A redirect to another path on the archive host was refused.")
        self.redirects += 1
        if self.redirects > 2:
            raise FetchRefusedError("The source redirected too many times.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _response_chunks(response) -> Iterator[bytes]:  # type: ignore[no-untyped-def]
    try:
        while True:
            chunk = response.read(_CHUNK_BYTES)
            if not chunk:
                break
            yield chunk
    finally:
        response.close()


def _transport(url: str, timeout: float) -> TransportResponse:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    handler = _SafeRedirectHandler(host)
    request = urllib.request.Request(
        url, headers={"User-Agent": "human-in-the-loop-threat-intel-research/0.1"}
    )
    try:
        response = urllib.request.build_opener(handler).open(request, timeout=timeout)
    except FetchError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchTransportError() from exc
    return TransportResponse(
        status=int(response.status),
        final_url=str(response.geturl()),
        chunks=_response_chunks(response),
    )


def _parse_modified_since(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FetchRefusedError("The NVD update date range is invalid.") from exc
    if parsed.tzinfo is None:
        raise FetchRefusedError("The NVD update date range must include a timezone.")
    return parsed.astimezone(UTC)


def _parse_epss_date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise FetchRefusedError("The EPSS archive date is invalid.") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = _FixedErrorArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", required=True, choices=("cisa_kev", "epss", "nvd_cve"))
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--results-per-page", type=int, default=2000)
    parser.add_argument("--max-pages", type=int, default=1)
    parser.add_argument("--modified-since")
    parser.add_argument("--epss-date", help="EPSS only: one dated archive file (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def _dry_run(source: SourceId, args: argparse.Namespace) -> dict[str, object]:
    from app.publicdata_fetch.fetcher import (
        EPSS_URL,
        KEV_URL,
        NVD_URL,
        _nvd_url,
        _validate_archive_date,
        epss_archive_url,
    )

    epss_date = _parse_epss_date(args.epss_date)
    if epss_date is not None and source != "epss":
        raise FetchRefusedError("An archive date is only valid for EPSS.")
    if source != "nvd_cve":
        if (
            args.start_index != 0
            or args.results_per_page != 2000
            or args.max_pages != 1
            or args.modified_since
        ):
            raise FetchRefusedError("NVD pagination and update options are only valid for NVD.")
        if epss_date is not None:
            _validate_archive_date(epss_date, today=datetime.now(UTC).date())
            url = epss_archive_url(epss_date)
        else:
            url = KEV_URL if source == "cisa_kev" else EPSS_URL
    else:
        modified = _parse_modified_since(args.modified_since)
        if args.start_index < 0 or not 1 <= args.results_per_page <= MAX_NVD_RESULTS_PER_PAGE:
            raise FetchRefusedError("The NVD pagination limits are invalid.")
        if not 1 <= args.max_pages <= MAX_NVD_PAGES:
            raise FetchRefusedError("The maximum number of NVD pages must be between 1 and 20.")
        current = datetime.now(UTC)
        if modified is not None and modified > current:
            raise FetchRefusedError("The NVD update date range is invalid.")
        url = _nvd_url(
            start_index=args.start_index,
            results_per_page=args.results_per_page,
            modified_since=modified,
            modified_until=current,
        )
        if urlsplit(NVD_URL).hostname not in ALLOWED_HOSTS:
            raise FetchRefusedError()
    return {
        "source": source,
        "url": url,
        "limits": {
            "timeout_seconds": TIMEOUT_SECONDS,
            "max_bytes": ParseLimits().max_bytes,
            "nvd_max_pages": MAX_NVD_PAGES,
            "nvd_results_per_page_max": MAX_NVD_RESULTS_PER_PAGE,
            "nvd_requests_per_30_seconds": NVD_MAX_REQUESTS_PER_WINDOW,
            "nvd_minimum_seconds_between_requests": NVD_MIN_REQUEST_INTERVAL,
            "nvd_window_seconds": NVD_WINDOW_SECONDS,
        },
        "dry_run": True,
    }


def _result_json(source: SourceId, results) -> dict[str, object]:  # type: ignore[no-untyped-def]
    snapshots = [
        {
            "sha256": item.manifest.sha256,
            "size_bytes": item.manifest.size_bytes,
            "record_count": item.manifest.record_count,
            "dropped_record_count": item.manifest.dropped_record_count,
            "already_stored": item.already_stored,
        }
        for item in results.snapshots
    ]
    output: dict[str, object] = {
        "source": source,
        "sha256": snapshots[0]["sha256"]
        if len(snapshots) == 1
        else [item["sha256"] for item in snapshots],
        "size_bytes": sum(int(item["size_bytes"]) for item in snapshots),
        "record_count": results.record_count,
        "dropped_record_count": results.dropped_count,
        "already_stored": all(bool(item["already_stored"]) for item in snapshots),
    }
    if len(snapshots) > 1:
        output["snapshots"] = snapshots
    return output


def _fail(code: str, message: str, exit_code: int) -> NoReturn:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)
    raise SystemExit(exit_code)


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    source: SourceId = args.source
    try:
        modified = _parse_modified_since(args.modified_since)
        if args.dry_run:
            result = _dry_run(source, args)
        else:
            root = get_snapshot_root(create=False)
            result = _result_json(
                source,
                fetch_dataset(
                    source,
                    transport=_transport,
                    now=lambda: datetime.now(UTC),
                    sleeper=time.sleep,
                    output_root=root,
                    start_index=args.start_index,
                    results_per_page=args.results_per_page,
                    max_pages=args.max_pages,
                    modified_since=modified,
                    epss_date=_parse_epss_date(args.epss_date),
                ),
            )
    except FetchRefusedError as exc:
        _fail(exc.code, str(exc), 2)
    except FetchError as exc:
        _fail(exc.code, str(exc), 3 if exc.code == "invalid_data" else 1)
    except Exception:  # noqa: BLE001 -- fixed text only; response/path data must not escape
        _fail("internal_error", "The fetch failed unexpectedly.", 1)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
