"""Count-only summary of the current local public dataset snapshots (ADR-0029)."""

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from app.publicdata.epss import ParsedEpss
from app.publicdata.kev import ParsedKev
from app.publicdata.loader import LoadedSnapshot, list_snapshots, load_latest, load_snapshot
from app.publicdata.nvd import ParsedNvd
from app.publicdata.records import SnapshotManifest, SourceId


@dataclass(frozen=True)
class LatestSourceSummary:
    source_version: str | None
    source_date: date | None
    retrieved_at: datetime
    record_count: int
    dropped_record_count: int


@dataclass(frozen=True)
class SourceSummary:
    status: str
    latest: LatestSourceSummary | None


@dataclass(frozen=True)
class DateRange:
    earliest: date
    latest: date


@dataclass(frozen=True)
class PublicDataSummary:
    sources: dict[SourceId, SourceSummary]
    kev_date_added_range: DateRange | None
    kev_entries_with_epss_score: int
    kev_entries_with_nvd_record: int

    def to_dict(self) -> dict[str, object]:
        sources: dict[str, object] = {}
        for source, summary in self.sources.items():
            latest = summary.latest
            sources[source] = {
                "status": summary.status,
                "latest": (
                    {
                        "source_version": latest.source_version,
                        "source_date": latest.source_date.isoformat()
                        if latest.source_date
                        else None,
                        "retrieved_at": _iso_datetime(latest.retrieved_at),
                        "record_count": latest.record_count,
                        "dropped_record_count": latest.dropped_record_count,
                    }
                    if latest is not None
                    else None
                ),
            }
        return {
            "sources": sources,
            "kev_date_added_range": (
                {
                    "earliest": self.kev_date_added_range.earliest.isoformat(),
                    "latest": self.kev_date_added_range.latest.isoformat(),
                }
                if self.kev_date_added_range is not None
                else None
            ),
            "kev_entries_with_epss_score": self.kev_entries_with_epss_score,
            "kev_entries_with_nvd_record": self.kev_entries_with_nvd_record,
        }


def _iso_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _source_summary(manifest: SnapshotManifest | None) -> SourceSummary:
    if manifest is None:
        return SourceSummary(status="not present", latest=None)
    return SourceSummary(
        status="present",
        latest=LatestSourceSummary(
            source_version=manifest.source_version,
            source_date=manifest.source_date,
            retrieved_at=manifest.retrieved_at,
            record_count=manifest.record_count,
            dropped_record_count=manifest.dropped_record_count,
        ),
    )


def _latest(root: Path, source: SourceId) -> LoadedSnapshot | None:
    manifests = list_snapshots(root, source)
    if not manifests:
        return None
    return load_latest(root, source)


def summarize(root: Path) -> PublicDataSummary:
    """Summarize counts and source dates; never ranks, scores, writes, or reaches the network."""
    latest: dict[SourceId, LoadedSnapshot | None] = {
        source: _latest(root, source) for source in ("cisa_kev", "epss", "nvd_cve")
    }
    kev = latest["cisa_kev"]
    epss = latest["epss"]
    kev_entries = (
        kev.parsed.entries if kev is not None and isinstance(kev.parsed, ParsedKev) else ()
    )
    epss_ids = (
        {record.cve_id for record in epss.parsed.scores}
        if epss is not None and isinstance(epss.parsed, ParsedEpss)
        else set()
    )
    nvd_ids: set[str] = set()
    for manifest in list_snapshots(root, "nvd_cve"):
        nvd_snapshot = load_snapshot(root, "nvd_cve", manifest)
        if isinstance(nvd_snapshot.parsed, ParsedNvd):
            nvd_ids.update(record.cve_id for record in nvd_snapshot.parsed.records)

    added_dates = [entry.date_added for entry in kev_entries]
    date_range: DateRange | None = None
    if added_dates:
        date_range = DateRange(earliest=min(added_dates), latest=max(added_dates))
    sources: dict[SourceId, SourceSummary] = {}
    for source in ("cisa_kev", "epss", "nvd_cve"):
        latest_snapshot = latest[source]
        sources[source] = _source_summary(
            latest_snapshot.manifest if latest_snapshot is not None else None
        )
    return PublicDataSummary(
        sources=sources,
        kev_date_added_range=date_range,
        kev_entries_with_epss_score=sum(entry.cve_id in epss_ids for entry in kev_entries),
        kev_entries_with_nvd_record=sum(entry.cve_id in nvd_ids for entry in kev_entries),
    )
