"""Run the aggregate-only offline real-outcome evaluation (ADR-0031 D5-D13).

The leak scan runs against validated raw NVD pages before any feature dataset or ranking is built.
Only the development origins are scored, except by the one closeout run
(`run_holdout_evaluation`, rule L7), which is refused unless a frozen development result
exists for the same inputs and refused a second time.
"""

import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from app.realeval.asof import OriginSplit, select_origins, split_origins
from app.realeval.baselines import (
    BASELINE_NAMES,
    EPSS,
    BaselineRun,
    VendorHistory,
    group_by_model_version,
    run_baselines,
)
from app.realeval.dataset import build_dataset
from app.realeval.diagnostics import coverage_by_label
from app.realeval.leakage import LeakageError, LeakStats, find_leaks, scan_page, unexplained_leaks
from app.realeval.metrics import (
    OriginMetrics,
    evaluate_ranking,
    pooled_average_precision,
    pooled_lift_at_k,
    pooled_precision_at_k,
    pooled_prevalence,
    pooled_recall_at_k,
    time_block_interval,
)
from app.realeval.records import Dataset, Inputs, OriginDataset
from app.realeval.report import write_result
from app.realeval.sources import EpssLibrary, iter_nvd_raw_pages, load_kev, load_nvd

HORIZONS_DAYS: tuple[int, ...] = (30, 90, 180)
SHARED_HOLDOUT_HORIZON_DAYS = 90
HOLDOUT_ORIGIN_COUNT = 6
DEFAULT_SEED = 17031
BOOTSTRAP_RESAMPLES = 1000
GAP_THRESHOLD = 0.10
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[2] / ".local-evaluation"
HARNESS_VERSION = "17D-v1"
HOLDOUT_MARKER_NAME = "holdout-evaluated.json"
_HASH_PATTERN = re.compile(r"[0-9a-f]{64}")

type Scope = Literal["development", "holdout"]


class HoldoutRefusedError(Exception):
    """The one holdout run was refused (fixed code and text, rule L7)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class EvaluationConfig:
    """Fixed evaluation choices, with a seed override for reproducibility checks."""

    seed: int = DEFAULT_SEED


def _coverage_rows(origins: Sequence[OriginDataset]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for coverage in coverage_by_label(origins):
        gap = coverage.gap
        rows.append(
            {
                "feature": coverage.feature,
                "positives_present": coverage.positives_present,
                "positives_total": coverage.positives_total,
                "positive_rate": coverage.positive_rate,
                "negatives_present": coverage.negatives_present,
                "negatives_total": coverage.negatives_total,
                "negative_rate": coverage.negative_rate,
                "gap": gap,
                "gap_over_10pp": gap is not None and abs(gap) > GAP_THRESHOLD,
            }
        )
    return rows


def _origin_metrics(origin: OriginDataset, run: BaselineRun, *, present: bool) -> OriginMetrics:
    ranking = run.ranking_present if present else run.ranking
    positives = origin.positives & (run.present if present else frozenset(origin.positives))
    return evaluate_ranking(origin.origin, ranking, positives)


def _interval_payload(
    metrics: Sequence[OriginMetrics],
    statistic: Callable[[Sequence[OriginMetrics]], float | None],
    seed: int,
) -> dict[str, object]:
    interval = time_block_interval(metrics, statistic, seed=seed, resamples=BOOTSTRAP_RESAMPLES)
    return {
        "low": interval.low,
        "high": interval.high,
        "blocks": interval.blocks,
        "valid_resamples": interval.valid,
        "resamples": interval.resamples,
        "level": interval.level,
        "note": interval.note,
    }


def _metric_payload(
    metrics: Sequence[OriginMetrics], *, include_intervals: bool, seed: int
) -> dict[str, object]:
    values: dict[str, float | None] = {
        "precision_at_100": pooled_precision_at_k(metrics, 100),
        "recall_at_100": pooled_recall_at_k(metrics, 100),
        "lift_at_100": pooled_lift_at_k(metrics, 100),
        "precision_at_500": pooled_precision_at_k(metrics, 500),
        "recall_at_500": pooled_recall_at_k(metrics, 500),
        "lift_at_500": pooled_lift_at_k(metrics, 500),
        "prevalence": pooled_prevalence(metrics),
        "pr_auc": pooled_average_precision(metrics),
    }
    result: dict[str, object] = {
        "cohort_size": sum(item.cohort_size for item in metrics),
        "positive_count": sum(item.positives for item in metrics),
        **values,
    }
    if include_intervals:
        statistics: dict[str, Callable[[Sequence[OriginMetrics]], float | None]] = {
            "precision_at_100": lambda items: pooled_precision_at_k(items, 100),
            "recall_at_100": lambda items: pooled_recall_at_k(items, 100),
            "lift_at_100": lambda items: pooled_lift_at_k(items, 100),
            "precision_at_500": lambda items: pooled_precision_at_k(items, 500),
            "recall_at_500": lambda items: pooled_recall_at_k(items, 500),
            "lift_at_500": lambda items: pooled_lift_at_k(items, 500),
            "pr_auc": pooled_average_precision,
        }
        result["intervals_95"] = {
            name: _interval_payload(metrics, statistic, seed)
            for name, statistic in statistics.items()
        }
    return result


def _per_origin_payload(
    origin: OriginDataset, run: BaselineRun, coverage: list[dict[str, object]], seed: int
) -> dict[str, object]:
    base: dict[str, object] = {
        "origin": origin.origin.isoformat(),
        "status": "computed" if run.computed else "not computed",
        "reason": run.reason,
        "model_version": run.model_version,
        "missing_feature_count": run.missing,
        "coverage": coverage,
    }
    if not run.computed:
        base["whole_cohort"] = None
        base["feature_present"] = None
        return base
    base["whole_cohort"] = _metric_payload(
        [_origin_metrics(origin, run, present=False)], include_intervals=False, seed=seed
    )
    base["feature_present"] = _metric_payload(
        [_origin_metrics(origin, run, present=True)], include_intervals=False, seed=seed
    )
    return base


def _aggregate_payload(
    pairs: Sequence[tuple[OriginDataset, BaselineRun]],
    coverage_origins: Sequence[OriginDataset],
    *,
    seed: int,
) -> dict[str, object]:
    computed = [(origin, run) for origin, run in pairs if run.computed]
    whole = [_origin_metrics(origin, run, present=False) for origin, run in computed]
    present = [_origin_metrics(origin, run, present=True) for origin, run in computed]
    reasons = Counter(run.reason or "unknown" for _, run in pairs if not run.computed)
    return {
        "computed_origin_count": len(computed),
        "not_computed_origin_count": len(pairs) - len(computed),
        "not_computed_reasons": dict(sorted(reasons.items())),
        "whole_cohort": _metric_payload(whole, include_intervals=True, seed=seed),
        "feature_present": _metric_payload(present, include_intervals=True, seed=seed),
        "coverage": _coverage_rows(coverage_origins),
    }


def _quarter(origin: date) -> str:
    return f"{origin.year}-Q{(origin.month - 1) // 3 + 1}"


def _vendor_grouped_ranking(origin: OriginDataset, run: BaselineRun) -> tuple[str, ...]:
    """Keep CVEs connected by shared vendors adjacent, ordered by their best baseline rank."""
    ranking = run.ranking
    parent = {cve_id: cve_id for cve_id in ranking}

    def root(cve_id: str) -> str:
        while parent[cve_id] != cve_id:
            parent[cve_id] = parent[parent[cve_id]]
            cve_id = parent[cve_id]
        return cve_id

    def join(left: str, right: str) -> None:
        left_root, right_root = root(left), root(right)
        if left_root != right_root:
            first, second = sorted((left_root, right_root))
            parent[second] = first

    vendor_members: dict[str, list[str]] = defaultdict(list)
    for features in origin.features:
        for vendor in features.vendors:
            vendor_members[vendor].append(features.cve_id)
    for members in vendor_members.values():
        for member in members[1:]:
            join(members[0], member)
    groups: dict[str, list[str]] = defaultdict(list)
    rank_index = {cve_id: index for index, cve_id in enumerate(ranking)}
    for cve_id in ranking:
        groups[root(cve_id)].append(cve_id)
    ordered_groups = sorted(
        groups.values(), key=lambda members: min(rank_index[item] for item in members)
    )
    return tuple(cve_id for members in ordered_groups for cve_id in members)


def _vendor_grouped_run(origin: OriginDataset, run: BaselineRun) -> BaselineRun:
    if not run.computed:
        return run
    ranking = _vendor_grouped_ranking(origin, run)
    return BaselineRun(
        name=run.name,
        origin=run.origin,
        computed=run.computed,
        reason=run.reason,
        ranking=ranking,
        present=run.present,
        neutral=run.neutral,
        missing=run.missing,
        model_version=run.model_version,
    )


def _dataset_results(
    dataset: Dataset,
    history: VendorHistory,
    seed: int,
    *,
    shared_holdout: tuple[date, ...],
    scope: Scope = "development",
) -> dict[str, object]:
    origins = list(dataset.origins)
    if len(shared_holdout) != HOLDOUT_ORIGIN_COUNT:
        raise ValueError(
            f"The shared {SHARED_HOLDOUT_HORIZON_DAYS}-day holdout must contain "
            f"{HOLDOUT_ORIGIN_COUNT} origins."
        )
    first_holdout = shared_holdout[0]
    origin_dates = {origin.origin for origin in origins}
    development_dates = {
        origin_date
        for origin_date in origin_dates
        if origin_date < first_holdout
        and origin_date + timedelta(days=dataset.horizon_days) <= first_holdout
    }
    if scope == "holdout":
        # The only place the holdout is selected: the closeout run, through the guard of L7.
        held = select_origins(
            OriginSplit(development=(), holdout=shared_holdout, purged=()),
            "holdout",
            final=True,
        )
        development_dates = set(held)
    development = [origin for origin in origins if origin.origin in development_dates]
    if not development:
        raise ValueError(
            f"The {dataset.horizon_days}-day horizon has no development origins after the "
            f"{HOLDOUT_ORIGIN_COUNT}-origin holdout and purge."
        )

    runs_by_name: dict[str, list[BaselineRun]] = {name: [] for name in BASELINE_NAMES}
    origin_by_date = {origin.origin: origin for origin in development}
    for origin in development:
        for run in run_baselines(origin, history, random_seed=seed):
            runs_by_name[run.name].append(run)

    coverage_by_date = {origin.origin: _coverage_rows([origin]) for origin in development}
    baseline_results: dict[str, object] = {}
    for name in BASELINE_NAMES:
        runs = runs_by_name[name]
        pairs = [(origin_by_date[run.origin], run) for run in runs]
        grouped_pairs = [
            (origin, _vendor_grouped_run(origin, run)) for origin, run in pairs
        ]
        by_origin = [
            _per_origin_payload(origin, run, coverage_by_date[origin.origin], seed)
            for origin, run in pairs
        ]
        if name == EPSS:
            version_groups = group_by_model_version(runs)
            by_version: list[dict[str, object]] = []
            for version, version_runs in sorted(
                version_groups.items(), key=lambda item: (item[0] is None, item[0] or "")
            ):
                # A missing version cannot safely group distinct snapshots. Keep each such run
                # separate; only named, matching model versions may be pooled.
                grouped_runs = (
                    [[run] for run in version_runs]
                    if version is None
                    else [version_runs]
                )
                for same_version_runs in grouped_runs:
                    version_pairs = [
                        (origin_by_date[run.origin], run) for run in same_version_runs
                    ]
                    version_quarters: dict[
                        str, list[tuple[OriginDataset, BaselineRun]]
                    ] = defaultdict(list)
                    for pair in version_pairs:
                        version_quarters[_quarter(pair[0].origin)].append(pair)
                    version_periods = [
                        {
                            "period": period,
                            **_aggregate_payload(
                                quarter_pairs,
                                [pair[0] for pair in quarter_pairs],
                                seed=seed,
                            ),
                        }
                        for period, quarter_pairs in sorted(version_quarters.items())
                    ]
                    version_grouped = [
                        (origin, _vendor_grouped_run(origin, run))
                        for origin, run in version_pairs
                    ]
                    version_row: dict[str, object] = {
                        "model_version": version,
                        "status": "pooled within named model version"
                        if version is not None
                        else "unversioned per-origin only",
                        **_aggregate_payload(
                            version_pairs,
                            [pair[0] for pair in version_pairs],
                            seed=seed,
                        ),
                        "by_period": version_periods,
                        "vendor_grouped": _aggregate_payload(
                            version_grouped,
                            [pair[0] for pair in version_pairs],
                            seed=seed,
                        ),
                    }
                    if version is None:
                        version_row["origin"] = same_version_runs[0].origin.isoformat()
                    by_version.append(version_row)
            baseline: dict[str, object] = {
                "by_origin": by_origin,
                "pooled": None,
                "pooled_status": "EPSS metrics are never pooled across model versions",
                "by_period": None,
                "vendor_grouped": None,
                "by_model_version": by_version,
            }
        else:
            quarters: dict[str, list[tuple[OriginDataset, BaselineRun]]] = defaultdict(list)
            for pair in pairs:
                quarters[_quarter(pair[0].origin)].append(pair)
            by_period = [
                {
                    "period": period,
                    **_aggregate_payload(
                        quarter_pairs,
                        [pair[0] for pair in quarter_pairs],
                        seed=seed,
                    ),
                }
                for period, quarter_pairs in sorted(quarters.items())
            ]
            baseline = {
                "by_origin": by_origin,
                "pooled": _aggregate_payload(pairs, development, seed=seed),
                "by_period": by_period,
                "vendor_grouped": _aggregate_payload(grouped_pairs, development, seed=seed),
            }
        baseline_results[name] = baseline

    skipped = Counter(item.reason for item in dataset.skipped)
    exclusion_counts = {
        "rejected": sum(item.exclusions.rejected for item in development),
        "already_on_kev": sum(item.exclusions.already_on_kev for item in development),
    }
    development_block: dict[str, object] = {
            "origin_count": len(development),
            "first_origin": development[0].origin.isoformat(),
            "last_origin": development[-1].origin.isoformat(),
            "cohort_size": sum(origin.cohort_size for origin in development),
            "positive_count": sum(origin.positive_count for origin in development),
            "holdout_origin_count": len(shared_holdout),
            "shared_holdout_origins": [item.isoformat() for item in shared_holdout],
            "reserved_origin_count": sum(
                origin.origin >= first_holdout for origin in origins
            ),
            "purged_origin_count": sum(
                origin.origin < first_holdout and origin.origin not in development_dates
                for origin in origins
            ),
    }
    if scope == "holdout":
        development_block["scope"] = "holdout"
    return {
        "horizon_days": dataset.horizon_days,
        "development": development_block,
        "skipped": dict(sorted(skipped.items())),
        "exclusions": exclusion_counts,
        "coverage": _coverage_rows(development),
        "baselines": baseline_results,
    }


def _require_frozen_inputs(
    frozen: Mapping[str, object], inputs: Inputs, config: EvaluationConfig
) -> None:
    """The holdout may only be scored on the inputs and choices the development run froze."""
    frozen_inputs = frozen.get("inputs")
    frozen_config = frozen.get("configuration")
    if not isinstance(frozen_inputs, dict) or not isinstance(frozen_config, dict):
        raise HoldoutRefusedError("frozen_result_invalid", "The frozen result is malformed.")
    same = (
        frozen_config.get("development_only") is True
        and "scope" not in frozen_config
        and frozen_config.get("harness_version") == HARNESS_VERSION
        and frozen_config.get("random_seed") == config.seed
        and frozen_inputs.get("kev_sha256") == inputs.kev_sha256
        and frozen_inputs.get("kev_catalog_version") == inputs.kev_catalog_version
        and frozen_inputs.get("nvd_page_count") == inputs.nvd_page_count
        and frozen_inputs.get("nvd_pages_digest") == inputs.nvd_pages_digest
        and frozen_inputs.get("epss_sha256s") == list(inputs.epss_sha256s)
    )
    if not same:
        raise HoldoutRefusedError(
            "frozen_inputs_changed",
            "The snapshots, seed, or harness differ from the frozen development result; "
            "re-run the development evaluation first.",
        )


def evaluate_snapshots(
    snapshot_root: Path, *, config: EvaluationConfig | None = None
) -> dict[str, object]:
    """Validate inputs, scan for label leakage, then evaluate development origins only."""
    return _evaluate(snapshot_root, config=config, scope="development")


def _evaluate(
    snapshot_root: Path,
    *,
    config: EvaluationConfig | None,
    scope: Scope,
    frozen: Mapping[str, object] | None = None,
    before_holdout_scoring: Callable[[], None] | None = None,
) -> dict[str, object]:
    """The evaluation behind both public entry points.

    ``scope="holdout"`` is private to ``run_holdout_evaluation`` (rule L7): it needs the frozen
    development result and runs ``before_holdout_scoring`` just before any holdout label is
    used, so the once-only guard cannot be skipped from outside this module."""
    if config is None:
        config = EvaluationConfig()
    kev = load_kev(snapshot_root)
    scan = LeakStats()
    pages_scanned = 0
    for raw_page in iter_nvd_raw_pages(snapshot_root):
        pages_scanned += 1
        scan_page(raw_page, frozenset(kev.added), scan)
    if pages_scanned == 0:
        raise LeakageError("Label-leak scan could not be evaluated: no NVD pages were scanned.")
    if scan.kev_total == 0:
        raise LeakageError("Label-leak scan could not be evaluated: no KEV CVEs were scanned.")
    findings = find_leaks(scan)
    unexplained = unexplained_leaks(scan)
    if unexplained:
        paths = ", ".join(finding.path for finding in unexplained)
        raise LeakageError(f"Unexplained NVD label-leak finding(s); evaluation stopped: {paths}")

    nvd = load_nvd(snapshot_root)
    if nvd.page_count == 0:
        raise LeakageError("Label-leak scan could not be evaluated: the NVD loader found no pages.")
    if nvd.page_count != pages_scanned:
        raise LeakageError(
            "Label-leak scan could not be evaluated: the raw scan and NVD loader page counts "
            "do not match."
        )
    epss = EpssLibrary(snapshot_root)
    history = VendorHistory(nvd.facts, kev.added)
    epss_refs = tuple(epss.refs())
    inputs = Inputs(
        kev_sha256=kev.sha256,
        kev_catalog_version=kev.catalog_version,
        kev_released=kev.released,
        nvd_page_count=nvd.page_count,
        nvd_pages_digest=nvd.pages_digest,
        epss_sha256s=tuple(sorted(ref.sha256 for ref in epss_refs)),
    )

    if scope == "holdout":
        if frozen is None:
            raise HoldoutRefusedError(
                "frozen_result_missing", "The holdout run needs the frozen development result."
            )
        _require_frozen_inputs(frozen, inputs, config)
    horizons_run = HORIZONS_DAYS if scope == "development" else (SHARED_HOLDOUT_HORIZON_DAYS,)
    datasets: dict[int, Dataset] = {}
    for horizon_days in horizons_run:
        datasets[horizon_days] = build_dataset(
            facts=nvd.facts,
            kev_added=kev.added,
            kev_released=kev.released,
            inputs=inputs,
            epss=epss,
            horizon_days=horizon_days,
        )

    shared_holdout_source = datasets[SHARED_HOLDOUT_HORIZON_DAYS]
    shared_holdout_split = split_origins(
        [origin.origin for origin in shared_holdout_source.origins],
        holdout_count=HOLDOUT_ORIGIN_COUNT,
        horizon_days=SHARED_HOLDOUT_HORIZON_DAYS,
    )
    shared_holdout = shared_holdout_split.holdout
    if len(shared_holdout) != HOLDOUT_ORIGIN_COUNT:
        raise ValueError(
            f"The {SHARED_HOLDOUT_HORIZON_DAYS}-day dataset has fewer than "
            f"{HOLDOUT_ORIGIN_COUNT} origins for the shared holdout."
        )
    if scope == "holdout":
        if before_holdout_scoring is None:
            raise HoldoutRefusedError(
                "holdout_guard_missing", "The holdout cannot be scored without its once-only guard."
            )
        before_holdout_scoring()
    horizon_results = [
        _dataset_results(
            datasets[horizon_days],
            history,
            config.seed,
            shared_holdout=shared_holdout,
            scope=scope,
        )
        for horizon_days in horizons_run
    ]

    payload: dict[str, object] = {
        "schema_version": 1,
        "configuration": {
            "cohort_days": 30,
            "harness_version": HARNESS_VERSION,
            "horizons_days": list(horizons_run),
            "development_only": scope == "development",
            "holdout_origin_count": HOLDOUT_ORIGIN_COUNT,
            "shared_holdout_horizon_days": SHARED_HOLDOUT_HORIZON_DAYS,
            "shared_holdout_origins": [item.isoformat() for item in shared_holdout],
            "random_seed": config.seed,
            "bootstrap_seed": config.seed,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
            "bootstrap_level": 0.95,
            "baseline_names": list(BASELINE_NAMES),
            "missing_value_rule": "median present-feature score; ties by CVE id",
            "epss_pooling": "separate by model version",
            "vendor_grouping": "connected components of shared vendors, kept adjacent",
        },
        "inputs": {
            "kev_sha256": inputs.kev_sha256,
            "kev_catalog_version": inputs.kev_catalog_version,
            "kev_released": inputs.kev_released.isoformat(),
            "nvd_page_count": inputs.nvd_page_count,
            "nvd_pages_digest": inputs.nvd_pages_digest,
            "epss_sha256s": list(inputs.epss_sha256s),
            "epss_undated_snapshot_count": epss.undated,
        },
        "leak_scan_status": "passed",
        "leak_scan": {
            "kev_cve_count": scan.kev_total,
            "other_cve_count": scan.other_total,
            "finding_count": len(findings),
            "unexplained_finding_count": 0,
            "findings": [
                {
                    "field_path": finding.path,
                    "kev_fraction": finding.kev_fraction,
                    "other_fraction": finding.other_fraction,
                    "denied_field": finding.denied,
                }
                for finding in findings
            ],
        },
        "horizons": horizon_results,
    }
    if scope == "holdout":
        cast_config = payload["configuration"]
        assert isinstance(cast_config, dict)
        cast_config["scope"] = "holdout"
    payload["reproducibility_hash"] = _payload_hash(payload)
    return payload


def _payload_hash(payload: Mapping[str, object]) -> str:
    body = {key: value for key, value in payload.items() if key != "reproducibility_hash"}
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def run_evaluation(
    snapshot_root: Path,
    output_dir: Path | None = None,
    *,
    config: EvaluationConfig | None = None,
) -> Path:
    """Run the evaluation and write one aggregate JSON result in the results directory."""
    resolved_destination = _results_directory(output_dir)
    result = evaluate_snapshots(snapshot_root, config=config)
    return write_result(resolved_destination, result)


def _results_directory(output_dir: Path | None) -> Path:
    configured_output = os.environ.get("REAL_EVALUATION_OUTPUT_DIR")
    destination = (
        output_dir
        if output_dir is not None
        else (Path(configured_output) if configured_output else DEFAULT_OUTPUT_DIR)
    )
    allowed_root = DEFAULT_OUTPUT_DIR.resolve()
    resolved_destination = destination.resolve()
    try:
        resolved_destination.relative_to(allowed_root)
    except ValueError:
        raise ValueError(
            f"Output directory must be inside the local results directory: {allowed_root}"
        ) from None
    return resolved_destination


def run_holdout_evaluation(
    snapshot_root: Path,
    frozen_hash: str,
    output_dir: Path | None = None,
    *,
    config: EvaluationConfig | None = None,
) -> Path:
    """The single closeout evaluation of the reserved origins (ADR-0031 D4, rule L7).

    Refused unless a development result with ``frozen_hash`` exists in the results directory,
    its content matches that hash, the snapshots and choices are unchanged, and no holdout run
    has been recorded. A marker file is created just before the first holdout label is used, so
    a second run is refused whether or not the first one finished.
    """
    active = config if config is not None else EvaluationConfig()
    if _HASH_PATTERN.fullmatch(frozen_hash) is None:
        raise HoldoutRefusedError(
            "frozen_result_invalid", "The frozen result hash must be 64 hex digits."
        )
    directory = _results_directory(output_dir)
    # The marker lives at the root of the local results area, not in the chosen subfolder, so
    # organizing results differently cannot hand out a second run.
    marker = DEFAULT_OUTPUT_DIR.resolve() / HOLDOUT_MARKER_NAME
    if marker.exists():
        raise HoldoutRefusedError(
            "holdout_already_evaluated", "The holdout has already been evaluated once."
        )
    frozen_path = directory / f"evaluation-{frozen_hash}.json"
    if not frozen_path.is_file():
        raise HoldoutRefusedError(
            "frozen_result_missing", "No development result with that hash was found."
        )
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    if (
        not isinstance(frozen, dict)
        or frozen.get("reproducibility_hash") != frozen_hash
        or _payload_hash(frozen) != frozen_hash
    ):
        raise HoldoutRefusedError(
            "frozen_result_invalid", "The frozen result does not match its own hash."
        )

    def record_the_single_run() -> None:
        try:
            with marker.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump({"frozen_result": frozen_hash}, stream, sort_keys=True)
                stream.write("\n")
        except FileExistsError:
            raise HoldoutRefusedError(
                "holdout_already_evaluated", "The holdout has already been evaluated once."
            ) from None

    result = _evaluate(
        snapshot_root,
        config=active,
        scope="holdout",
        frozen=frozen,
        before_holdout_scoring=record_the_single_run,
    )
    return write_result(directory, result, prefix="holdout")
