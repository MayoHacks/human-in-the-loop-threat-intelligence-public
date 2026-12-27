"""The runner scans first, uses development origins, and writes aggregate-only results."""

import dataclasses
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from app.realeval import runner
from app.realeval.baselines import BASELINE_NAMES
from app.realeval.leakage import LeakageError
from app.realeval.records import (
    CohortFeatures,
    CveFacts,
    Dataset,
    EpssChoice,
    EpssRef,
    Exclusions,
    Inputs,
    OriginDataset,
    OriginSkip,
)
from app.realeval.sources import KevView, NvdView
from scripts import run_real_evaluation

_SHA_KEV = "a" * 64
_SHA_NVD = "b" * 64
_SHA_EPSS = "c" * 64


class _Epss:
    undated = 0

    def refs(self) -> tuple[EpssRef, ...]:
        return (EpssRef(_SHA_EPSS, date(2023, 1, 1), "v3"),)


def _origin(index: int, horizon_days: int) -> OriginDataset:
    origin = date(2023, 1, 15) + timedelta(days=30 * index)
    first = f"CVE-0000-{index * 10 + 1:05d}"
    second = f"CVE-0000-{index * 10 + 2:05d}"
    third = f"CVE-0000-{index * 10 + 3:05d}"
    has_snapshot = index != 0
    version = None if index == 1 else ("v3" if index % 2 == 0 else "v4")
    ref = EpssRef(_SHA_EPSS, origin - timedelta(days=1), version) if has_snapshot else None
    return OriginDataset(
        origin=origin,
        cohort_start=origin - timedelta(days=30),
        horizon_days=horizon_days,
        features=(
            CohortFeatures(
                first, origin - timedelta(days=10), 9.0, ("example",), 0.9 if has_snapshot else None
            ),
            CohortFeatures(second, origin - timedelta(days=8), None, (), None),
            CohortFeatures(
                third, origin - timedelta(days=4), 1.0, ("example",), 0.1 if has_snapshot else None
            ),
        ),
        positives=frozenset({first}),
        exclusions=Exclusions(rejected=1, already_on_kev=2),
        epss=EpssChoice(
            ref=ref,
            lag_days=1 if has_snapshot else None,
            reason=None if has_snapshot else "no_snapshot_on_or_before_origin",
        ),
    )


def _dataset(horizon_days: int) -> Dataset:
    inputs = Inputs(
        kev_sha256=_SHA_KEV,
        kev_catalog_version="2026.11.20",
        kev_released=date(2026, 11, 20),
        nvd_page_count=1,
        nvd_pages_digest=_SHA_NVD,
        epss_sha256s=(_SHA_EPSS,),
    )
    count = {30: 16, 90: 14, 180: 11}[horizon_days]
    origins = tuple(_origin(index, horizon_days) for index in range(count))
    return Dataset(
        inputs=inputs,
        cohort_days=30,
        horizon_days=horizon_days,
        origins=origins,
        skipped=(OriginSkip(date(2026, 11, 20), "horizon_not_matured"),),
    )


def _kev() -> KevView:
    return KevView(
        added={"CVE-0000-99999": date(2024, 1, 1)},
        sha256=_SHA_KEV,
        catalog_version="2026.11.20",
        released=date(2026, 11, 20),
    )


def _nvd() -> NvdView:
    facts = {
        "CVE-0000-99999": CveFacts(
            "CVE-0000-99999", date(2023, 1, 1), False, 8.0, ("example",)
        ),
        "CVE-0000-99998": CveFacts(
            "CVE-0000-99998", date(2023, 1, 2), False, 4.0, ("example",)
        ),
    }
    return NvdView(facts=facts, page_count=1, pages_digest=_SHA_NVD)


def _page(*, leaking: bool = False) -> bytes:
    positive: dict[str, Any] = {"id": "CVE-0000-99999", "metrics": {}}
    if leaking:
        positive["mysteryMarker"] = True
    document = {
        "vulnerabilities": [
            {"cve": positive},
            {"cve": {"id": "CVE-0000-99998", "metrics": {}}},
        ]
    }
    return json.dumps(document).encode("utf-8")


def _install_sources(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    def load_kev(_root: Path) -> KevView:
        events.append("load_kev")
        return _kev()

    def pages(_root: Path) -> tuple[bytes, ...]:
        events.append("raw_pages")
        return (_page(),)

    def load_nvd(_root: Path) -> NvdView:
        events.append("load_nvd")
        return _nvd()

    def epss_library(_root: Path) -> _Epss:
        events.append("epss")
        return _Epss()

    monkeypatch.setattr(runner, "load_kev", load_kev)
    monkeypatch.setattr(runner, "iter_nvd_raw_pages", pages)
    monkeypatch.setattr(runner, "load_nvd", load_nvd)
    monkeypatch.setattr(runner, "EpssLibrary", epss_library)

    def build(**kwargs: object) -> Dataset:
        horizon = kwargs["horizon_days"]
        assert isinstance(horizon, int)
        events.append(f"build_{horizon}")
        return _dataset(horizon)

    monkeypatch.setattr(runner, "build_dataset", build)


def test_runner_scans_raw_pages_before_loading_features_and_reports_sensitivities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_sources(monkeypatch, events)
    result = runner.evaluate_snapshots(Path("synthetic-snapshots"))

    assert events[:4] == ["load_kev", "raw_pages", "load_nvd", "epss"]
    assert events[4:] == ["build_30", "build_90", "build_180"]
    assert result["leak_scan_status"] == "passed"
    configuration = cast(dict[str, object], result["configuration"])
    assert configuration["development_only"] is True
    shared_holdout = set(cast(list[str], configuration["shared_holdout_origins"]))
    assert configuration["shared_holdout_horizon_days"] == 90

    horizons = cast(list[dict[str, Any]], result["horizons"])
    assert [item["horizon_days"] for item in horizons] == [30, 90, 180]
    expected_development_counts = {30: 8, 90: 6, 180: 3}
    for item in horizons:
        development_block = cast(dict[str, Any], item["development"])
        assert development_block["origin_count"] == expected_development_counts[
            item["horizon_days"]
        ]
        assert development_block["holdout_origin_count"] == 6
        development_dates = {
            row["origin"]
            for row in cast(dict[str, Any], item["baselines"])["cvss"]["by_origin"]
        }
        assert development_dates.isdisjoint(shared_holdout)
    first = horizons[0]
    development = cast(dict[str, Any], first["development"])
    baselines = cast(dict[str, Any], first["baselines"])
    assert development["holdout_origin_count"] == 6
    assert development["origin_count"] == 8
    thirty_day_origins = _dataset(30).origins
    ninety_day_origins = _dataset(90).origins
    assert thirty_day_origins[-1].origin > ninety_day_origins[-1].origin
    assert thirty_day_origins[-1].origin.isoformat() not in {
        row["origin"] for row in baselines["cvss"]["by_origin"]
    }
    assert set(baselines) == set(BASELINE_NAMES)
    epss = baselines["epss"]
    versions = {row["model_version"] for row in epss["by_model_version"]}
    assert versions == {"v3", "v4", None}
    assert all("coverage" in row for row in epss["by_model_version"])
    assert epss["pooled"] is None
    unversioned = [row for row in epss["by_model_version"] if row["model_version"] is None]
    assert len(unversioned) == 2
    assert sorted(row["computed_origin_count"] for row in unversioned) == [0, 1]
    no_snapshot = next(row for row in unversioned if row["computed_origin_count"] == 0)
    assert no_snapshot["not_computed_reasons"] == {"no_snapshot_on_or_before_origin": 1}
    assert all(row["origin"] is not None for row in unversioned)
    cvss = baselines["cvss"]
    pooled = cvss["pooled"]
    assert pooled["whole_cohort"]["positive_count"] == 8
    assert pooled["feature_present"]["cohort_size"] == 16
    assert any(item["gap_over_10pp"] for item in first["coverage"])


def test_unexplained_leak_stops_before_loading_nvd_or_building_dataset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "load_kev", lambda _root: _kev())
    monkeypatch.setattr(runner, "iter_nvd_raw_pages", lambda _root: (_page(leaking=True),))
    monkeypatch.setattr(
        runner,
        "load_nvd",
        lambda _root: pytest.fail("NVD feature loader ran before the leak scan passed"),
    )
    monkeypatch.setattr(
        runner,
        "build_dataset",
        lambda **_kwargs: pytest.fail("Dataset building ran after an unexplained leak"),
    )

    with pytest.raises(LeakageError, match="mysteryMarker"):
        runner.evaluate_snapshots(Path("synthetic-snapshots"))


@pytest.mark.parametrize("failure", ["no_raw_pages", "no_kev_matches", "zero_loader_pages"])
def test_leak_scan_fails_closed_when_it_cannot_be_evaluated(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    monkeypatch.setattr(runner, "load_kev", lambda _root: _kev())
    monkeypatch.setattr(
        runner,
        "iter_nvd_raw_pages",
        lambda _root: () if failure == "no_raw_pages" else (_page(),),
    )
    load_nvd_calls: list[str] = []

    def load_nvd(_root: Path) -> NvdView:
        load_nvd_calls.append("load_nvd")
        if failure == "zero_loader_pages":
            return NvdView(facts={}, page_count=0, pages_digest=_SHA_NVD)
        return _nvd()

    monkeypatch.setattr(runner, "load_nvd", load_nvd)
    if failure == "no_kev_matches":
        kev_without_match = KevView(
            added={"CVE-0000-00001": date(2024, 1, 1)},
            sha256=_SHA_KEV,
            catalog_version="2026.11.20",
            released=date(2026, 11, 20),
        )
        monkeypatch.setattr(runner, "load_kev", lambda _root: kev_without_match)
    monkeypatch.setattr(
        runner,
        "build_dataset",
        lambda **_kwargs: pytest.fail("Dataset building ran after an unevaluable scan"),
    )

    with pytest.raises(LeakageError, match="Label-leak scan could not be evaluated"):
        runner.evaluate_snapshots(Path("synthetic-snapshots"))
    assert load_nvd_calls == (["load_nvd"] if failure == "zero_loader_pages" else [])


def test_written_result_contains_aggregates_and_refuses_to_replace_prior_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", tmp_path)
    events: list[str] = []
    _install_sources(monkeypatch, events)
    destination = runner.run_evaluation(
        Path("synthetic-snapshots"), tmp_path, config=runner.EvaluationConfig(seed=19)
    )
    text = destination.read_text(encoding="utf-8")
    assert "CVE-0000-" not in text
    report = destination.with_suffix(".md")
    assert report.is_file()
    assert "CVE-0000-" not in report.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        runner.run_evaluation(
            Path("synthetic-snapshots"), tmp_path, config=runner.EvaluationConfig(seed=19)
        )


def test_output_directory_can_be_overridden_by_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    allowed_root = tmp_path / "allowed"
    destination = allowed_root / "custom"
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", allowed_root)
    monkeypatch.setenv("REAL_EVALUATION_OUTPUT_DIR", str(destination))
    monkeypatch.setattr(
        runner,
        "evaluate_snapshots",
        lambda _root, *, config=None: {
            "reproducibility_hash": "d" * 64,
            "leak_scan_status": "passed",
            "inputs": {"epss_sha256s": []},
            "horizons": [],
        },
    )
    path = runner.run_evaluation(Path("synthetic-snapshots"))
    assert path.parent == destination


@pytest.mark.parametrize("via_environment", [False, True])
def test_output_directory_outside_local_results_is_refused_before_reading_inputs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    via_environment: bool,
) -> None:
    allowed_root = tmp_path / "allowed"
    outside = tmp_path / "outside"
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", allowed_root)
    monkeypatch.setattr(
        runner,
        "evaluate_snapshots",
        lambda *_args, **_kwargs: pytest.fail("Inputs were read before output path validation"),
    )
    if via_environment:
        monkeypatch.setenv("REAL_EVALUATION_OUTPUT_DIR", str(outside))
        output_dir = None
    else:
        monkeypatch.delenv("REAL_EVALUATION_OUTPUT_DIR", raising=False)
        output_dir = outside

    with pytest.raises(ValueError, match="inside the local results directory"):
        runner.run_evaluation(Path("must-not-be-read"), output_dir)


def test_cli_explains_when_the_result_already_exists(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    result_path = tmp_path / "evaluation-existing.json"

    def existing_result(*_args: object, **_kwargs: object) -> Path:
        raise FileExistsError(17, "File exists", str(result_path))

    monkeypatch.setattr(run_real_evaluation, "run_evaluation", existing_result)
    with pytest.raises(SystemExit) as raised:
        run_real_evaluation.main(["--snapshots", "synthetic-snapshots"])

    assert raised.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error == {
        "error": "result_already_exists",
        "message": f"A result already exists at {result_path}.",
    }


def test_vendor_grouped_sensitivity_keeps_shared_vendor_cves_adjacent() -> None:
    from app.realeval.baselines import BaselineRun

    origin = _origin(0, 90)
    features = (
        origin.features[0],
        CohortFeatures("CVE-0000-00004", origin.origin, 5.0, ("other",), 0.5),
        CohortFeatures("CVE-0000-00005", origin.origin, 4.0, ("example",), 0.4),
        CohortFeatures("CVE-0000-00006", origin.origin, 3.0, (), 0.3),
    )
    origin = OriginDataset(
        origin=origin.origin,
        cohort_start=origin.cohort_start,
        horizon_days=origin.horizon_days,
        features=features,
        positives=origin.positives,
        exclusions=origin.exclusions,
        epss=origin.epss,
    )
    run = BaselineRun(
        name="random",
        origin=origin.origin,
        computed=True,
        reason=None,
        ranking=(
            "CVE-0000-00001",
            "CVE-0000-00004",
            "CVE-0000-00005",
            "CVE-0000-00006",
        ),
        present=frozenset(feature.cve_id for feature in features),
        neutral=None,
        missing=0,
    )
    assert runner._vendor_grouped_ranking(origin, run) == (
        "CVE-0000-00001",
        "CVE-0000-00005",
        "CVE-0000-00004",
        "CVE-0000-00006",
    )


# ---- the single closeout run on the holdout (rule L7) -----------------------------------------


def _frozen_development_result(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", tmp_path)
    _install_sources(monkeypatch, [])
    path = runner.run_evaluation(Path("synthetic-snapshots"), tmp_path)
    return str(json.loads(path.read_text(encoding="utf-8"))["reproducibility_hash"])


def test_the_holdout_runs_once_on_only_the_reserved_origins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frozen = _frozen_development_result(monkeypatch, tmp_path)
    development = json.loads((tmp_path / f"evaluation-{frozen}.json").read_text("utf-8"))
    reserved = set(development["configuration"]["shared_holdout_origins"])

    path = runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)

    assert path.name.startswith("holdout-") and path.with_suffix(".md").is_file()
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["configuration"]["scope"] == "holdout"
    assert result["configuration"]["development_only"] is False
    (horizon,) = result["horizons"]
    assert horizon["horizon_days"] == 90 and horizon["development"]["scope"] == "holdout"
    scored = {row["origin"] for row in horizon["baselines"]["cvss"]["by_origin"]}
    assert scored == reserved
    assert (tmp_path / runner.HOLDOUT_MARKER_NAME).is_file()
    assert "CVE-0000-" not in path.read_text(encoding="utf-8")
    assert "the reserved holdout origins" in path.with_suffix(".md").read_text("utf-8")


def test_a_second_holdout_run_is_refused_before_any_input_is_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frozen = _frozen_development_result(monkeypatch, tmp_path)
    runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    monkeypatch.setattr(
        runner,
        "load_kev",
        lambda _root: pytest.fail("Inputs were read for a second holdout run"),
    )
    with pytest.raises(runner.HoldoutRefusedError) as caught:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    assert caught.value.code == "holdout_already_evaluated"


def test_the_holdout_needs_a_frozen_development_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(
        runner, "load_kev", lambda _root: pytest.fail("Inputs were read without a frozen result")
    )
    with pytest.raises(runner.HoldoutRefusedError) as missing:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), "e" * 64, tmp_path)
    assert missing.value.code == "frozen_result_missing"
    with pytest.raises(runner.HoldoutRefusedError) as malformed:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), "not-a-hash", tmp_path)
    assert malformed.value.code == "frozen_result_invalid"
    assert not (tmp_path / runner.HOLDOUT_MARKER_NAME).exists()


def test_an_edited_frozen_result_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frozen = _frozen_development_result(monkeypatch, tmp_path)
    path = tmp_path / f"evaluation-{frozen}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["configuration"]["random_seed"] = 1
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(runner.HoldoutRefusedError) as caught:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    assert caught.value.code == "frozen_result_invalid"
    assert not (tmp_path / runner.HOLDOUT_MARKER_NAME).exists()


def test_changed_snapshots_or_seed_refuse_the_holdout_without_using_it_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frozen = _frozen_development_result(monkeypatch, tmp_path)
    with pytest.raises(runner.HoldoutRefusedError) as other_seed:
        runner.run_holdout_evaluation(
            Path("synthetic-snapshots"), frozen, tmp_path, config=runner.EvaluationConfig(seed=5)
        )
    assert other_seed.value.code == "frozen_inputs_changed"

    changed = KevView(
        added={"CVE-0000-99999": date(2024, 1, 1)},
        sha256="f" * 64,
        catalog_version="2026.11.20",
        released=date(2026, 11, 20),
    )
    monkeypatch.setattr(runner, "load_kev", lambda _root: changed)
    monkeypatch.setattr(
        runner,
        "build_dataset",
        lambda **_kwargs: pytest.fail("A dataset was built on changed snapshots"),
    )
    with pytest.raises(runner.HoldoutRefusedError) as other_snapshot:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    assert other_snapshot.value.code == "frozen_inputs_changed"
    assert not (tmp_path / runner.HOLDOUT_MARKER_NAME).exists()


def test_the_development_run_cannot_reach_the_holdout_and_has_no_scope_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_sources(monkeypatch, [])
    result = runner.evaluate_snapshots(Path("synthetic-snapshots"))
    configuration = cast(dict[str, object], result["configuration"])
    assert "scope" not in configuration and configuration["development_only"] is True


def test_the_command_runs_the_holdout_only_with_a_frozen_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as incomplete:
        run_real_evaluation.main(["--snapshots", str(tmp_path), "--final-holdout"])
    assert incomplete.value.code == 2
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", tmp_path)
    with pytest.raises(SystemExit) as refused:
        run_real_evaluation.main(
            [
                "--snapshots",
                str(tmp_path),
                "--output-dir",
                str(tmp_path),
                "--final-holdout",
                "--frozen-result",
                "e" * 64,
            ]
        )
    assert refused.value.code == 1
    assert "frozen_result_missing" in capsys.readouterr().err


def test_the_marker_is_at_the_results_root_so_another_subfolder_cannot_hand_out_a_second_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runner, "DEFAULT_OUTPUT_DIR", tmp_path)
    _install_sources(monkeypatch, [])
    first_folder, second_folder = tmp_path / "first", tmp_path / "second"
    one = runner.run_evaluation(Path("synthetic-snapshots"), first_folder)
    frozen_one = json.loads(one.read_text(encoding="utf-8"))["reproducibility_hash"]
    runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen_one, first_folder)
    assert (tmp_path / runner.HOLDOUT_MARKER_NAME).is_file()
    assert not (first_folder / runner.HOLDOUT_MARKER_NAME).exists()

    two = runner.run_evaluation(Path("synthetic-snapshots"), second_folder)
    frozen_two = json.loads(two.read_text(encoding="utf-8"))["reproducibility_hash"]
    with pytest.raises(runner.HoldoutRefusedError) as caught:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen_two, second_folder)
    assert caught.value.code == "holdout_already_evaluated"


def test_holdout_scoring_is_not_reachable_through_the_public_evaluator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import inspect

    _install_sources(monkeypatch, [])
    assert "scope" not in inspect.signature(runner.evaluate_snapshots).parameters
    with pytest.raises(runner.HoldoutRefusedError) as caught:
        runner._evaluate(Path("synthetic-snapshots"), config=None, scope="holdout")
    assert caught.value.code in {"frozen_result_missing", "holdout_guard_missing"}


def test_the_holdout_is_used_up_before_it_is_scored_even_if_scoring_then_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frozen = _frozen_development_result(monkeypatch, tmp_path)

    def failing(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("scoring failed after the labels were opened")

    monkeypatch.setattr(runner, "_dataset_results", failing)
    with pytest.raises(RuntimeError, match="scoring failed"):
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    assert (tmp_path / runner.HOLDOUT_MARKER_NAME).is_file()
    with pytest.raises(runner.HoldoutRefusedError) as caught:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    assert caught.value.code == "holdout_already_evaluated"


def test_a_marker_created_between_the_check_and_the_run_still_refuses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frozen = _frozen_development_result(monkeypatch, tmp_path)

    def racing(*_args: object, **kwargs: Any) -> dict[str, object]:
        guard = kwargs["before_holdout_scoring"]
        guard()  # the first caller takes the marker
        guard()  # a second caller that passed the earlier check must be refused
        return {}

    monkeypatch.setattr(runner, "_evaluate", racing)
    with pytest.raises(runner.HoldoutRefusedError) as caught:
        runner.run_holdout_evaluation(Path("synthetic-snapshots"), frozen, tmp_path)
    assert caught.value.code == "holdout_already_evaluated"


def test_the_development_result_does_not_depend_on_the_holdout_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule L8: every choice is made without the reserved labels; changing them changes nothing."""
    _install_sources(monkeypatch, [])
    before = runner.evaluate_snapshots(Path("synthetic-snapshots"))
    first_reserved = _dataset(90).origins[-runner.HOLDOUT_ORIGIN_COUNT].origin

    def build_with_other_holdout_labels(**kwargs: object) -> Dataset:
        horizon = kwargs["horizon_days"]
        assert isinstance(horizon, int)
        dataset = _dataset(horizon)
        origins = tuple(
            dataclasses.replace(origin, positives=frozenset())
            if origin.origin >= first_reserved
            else origin
            for origin in dataset.origins
        )
        return dataclasses.replace(dataset, origins=origins)

    monkeypatch.setattr(runner, "build_dataset", build_with_other_holdout_labels)
    after = runner.evaluate_snapshots(Path("synthetic-snapshots"))
    assert after["reproducibility_hash"] == before["reproducibility_hash"]
