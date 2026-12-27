"""Phase 7 Task 7D/7F -- CLI tests for ``scripts.run_analyst_benchmark``
(ADR-0015 D3, Task 7F Section L).

Mirrors ``test_analyst_cli_commands.py``'s established conventions: each
invocation is in-process via ``main(argv)`` (never a subprocess),
``pytest.raises(SystemExit)`` asserts the exact exit code for an
argparse-level rejection or a typed ``scripts._shared.fail`` skip, and a
structural ``test_cli_exposes_only_seed_argument`` scan confirms the parser
exposes only ``--seed``/``--compare-anthropic``. ``main()`` itself calls
``asyncio.run()`` internally and therefore cannot itself be invoked from
within an already-running event loop -- every test function in this file is
a plain (non-``async``) test, matching
``test_get_review_packet_cli_availability.py``'s own convention for exactly
this reason.

A separate file from ``test_analyst_cli_commands.py`` (non-blocking,
safe-to-decide implementation detail per plan J.20) -- that file is Task
6E-owned and this task should not widen another task's file diff.

**Task 7F additions (``--compare-anthropic``, plan Section L).** Every new
test in this file that exercises ``--compare-anthropic`` monkeypatches
``anthropic.AsyncAnthropic`` itself (never
``AnthropicAnalystProvider``'s own ``client=`` DI seam), reusing
``tests/unit/analyst/test_anthropic_provider_structural.py``'s own
already-established fake-client technique (a small local copy of the
fake-client shape, per plan L.5's "do not import the structural test's
private classes across files" convention) -- no test in this file ever
opens a real network connection or requires a real ``ANTHROPIC_API_KEY``.
"""

import ast
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import anthropic
import pytest

from app.analyst_evaluation import benchmark as benchmark_module
from app.analyst_evaluation.benchmark import AnalystBenchmarkManifest
from app.analyst_evaluation.comparison import AnalystBenchmarkComparison
from app.schemas.analyst import AnalystSegmentKind, AttemptStatus
from scripts import run_analyst_benchmark

_FORBIDDEN_ANTHROPIC_TOKENS = (
    "import anthropic",
    "from anthropic",
    "app.analyst.providers.anthropic",
    "AnthropicAnalystProvider",
    "AnthropicCredentialMissingError",
    "AnthropicModelIdMissingError",
)

# The fixed 13 metric keys ADR-0015 D6/Task 7D's ``benchmark._METRIC_FUNCTIONS``
# declares, in the same order ``test_comparison.py`` uses -- duplicated here
# rather than imported, mirroring this codebase's existing per-file fixture
# convention (test_comparison.py keeps its own identical copy for the same
# reason).
_METRIC_NAMES = (
    "groundedness_rate",
    "unsupported_segment_rate",
    "verifier_pass_rate",
    "verifier_fail_rate",
    "verifier_limitation_rate",
    "abstention_preservation_rate",
    "uncertainty_preservation_rate",
    "generation_latency_ms_mean",
    "generation_latency_ms_median",
    "generation_latency_ms_p95",
    "token_usage_total_mean",
    "token_usage_total_median",
    "token_usage_total_p95",
)

# Fixed, synthetic, clearly-fake fixture values -- mirrors
# ``test_anthropic_provider_structural.py``'s own ``_FIXTURE_API_KEY``/
# ``_FIXTURE_MODEL_ID`` convention exactly (never a real-looking, unlabeled
# key).
_FIXTURE_API_KEY = "sk-ant-fixture-not-a-real-key"
_FIXTURE_MODEL_ID = "fixture-analyst-model"


@pytest.fixture
def _cleanup_reports() -> Iterator[list[Path]]:
    """Every successful CLI invocation writes a real file beneath
    ``backend/.artifacts/analyst_evaluation/`` (the CLI's own fixed, gitignored
    output directory, never a test-isolated tmp path -- there is no
    ``--output`` flag to redirect it, by design). This fixture removes any
    report path a test registers, keeping the real directory tidy across
    repeated local test runs without changing the CLI's own behaviour."""
    created_paths: list[Path] = []
    yield created_paths
    for path in created_paths:
        path.unlink(missing_ok=True)


def _unset_analyst_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    monkeypatch.delenv("ANALYST_PROVIDER", raising=False)


def _artifact_dir() -> Path:
    """The CLI's own fixed output directory, derived the same way
    ``run_analyst_benchmark.py``'s own ``_body()`` derives it (``backend_dir
    = script_path.parents[1]``) -- never a test-isolated tmp path."""
    script_path = Path(run_analyst_benchmark.__file__).resolve()
    return script_path.parents[1] / ".artifacts" / "analyst_evaluation"


def _list_artifact_filenames() -> set[str]:
    directory = _artifact_dir()
    if not directory.is_dir():
        return set()
    return {entry.name for entry in directory.iterdir() if entry.is_file()}


# --- local fake anthropic.AsyncAnthropic client (duck-typed; no SDK ---------
# subclassing) -- a small local copy of
# ``test_anthropic_provider_structural.py``'s own fake-client shape (L.5:
# "a small local copy in the new CLI test file is appropriate ... do not
# import the structural test's private classes across files").


class _FakeUsage:
    def __init__(self, *, input_tokens: int = 111, output_tokens: int = 222) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class _FakeTextBlock:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _FakeMessage:
    def __init__(
        self,
        *,
        content: list[Any],
        stop_reason: str = "end_turn",
        model: str = "fixture-served-model",
        usage: _FakeUsage | None = None,
        request_id: str | None = "req_fixture0000000000000000",
    ) -> None:
        self.content = content
        self.stop_reason = stop_reason
        self.model = model
        self.usage = usage if usage is not None else _FakeUsage()
        self._request_id = request_id


class _FakeMessagesResource:
    def __init__(self, response_factory: Callable[[], _FakeMessage]) -> None:
        self._response_factory = response_factory
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> _FakeMessage:
        self.calls.append(kwargs)
        # Never performs real I/O -- always returns the fixed, in-process
        # response this test configured, closing the world against any real
        # network call (L.5/L.13).
        return self._response_factory()


def _build_fake_async_anthropic_class(response_factory: Callable[[], _FakeMessage]) -> type:
    """Returns a class suitable for ``monkeypatch.setattr(anthropic,
    'AsyncAnthropic', ...)`` -- the CLI's ``--compare-anthropic`` branch
    always constructs ``AnthropicAnalystProvider()`` bare (no ``client=``
    override, per L.3/L.5), so the mock boundary must be the SDK class
    itself, never the provider's own ``client=`` DI seam."""

    class _BoundFakeAsyncAnthropicClient:
        def __init__(self, **kwargs: Any) -> None:
            self.init_kwargs = kwargs
            self.messages = _FakeMessagesResource(response_factory)

    return _BoundFakeAsyncAnthropicClient


class _UnreachableAsyncAnthropic:
    """Raises if ever constructed -- used as the ``anthropic.AsyncAnthropic``
    patch target for tests where credential/model-id resolution must fail
    *before* any real SDK client is ever built, proving the eager preflight
    construction (L.5/L.9) never reaches the network-capable client
    constructor on this path."""

    def __init__(self, **kwargs: Any) -> None:
        raise AssertionError(
            "anthropic.AsyncAnthropic must not be constructed when a required "
            "credential/model id is missing"
        )


def _valid_response() -> _FakeMessage:
    payload = json.dumps(
        {
            "segments": [
                {
                    "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS.value,
                    "text": "The retrieved evidence supports this assessment.",
                    "cited_citation_ids": [],
                }
            ]
        }
    )
    return _FakeMessage(content=[_FakeTextBlock(payload)])


def _malformed_response() -> _FakeMessage:
    """A structurally invalid response (unparseable JSON) -- every case that
    receives this response fails at ``AnthropicAnalystProvider
    .generate_narrative``'s Stage-3-equivalent call with
    ``AnalystProviderResponseInvalidError``, which ``AnalystAgent.generate()``
    Stage 3 absorbs into a normal ``AttemptStatus.FAILED`` result (L.9) --
    never a raised/propagated exception, never a real SDK-shaped exception
    instance needed to exercise this path."""
    return _FakeMessage(content=[_FakeTextBlock("not valid json {")])


# --- 15: default seed produces a valid, schema-validating report -----------


def test_cli_default_seed_produces_a_report(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    _unset_analyst_env(monkeypatch)

    run_analyst_benchmark.main([])

    body = json.loads(capsys.readouterr().out)
    report_path = Path(body["report_path"])
    _cleanup_reports.append(report_path)

    assert report_path.is_file()
    manifest = AnalystBenchmarkManifest.model_validate_json(
        report_path.read_text(encoding="utf-8")
    )
    assert str(manifest.run_id) == body["run_id"]
    assert manifest.result_hash == body["result_hash"]
    assert manifest.case_set_id == body["case_set_id"]
    assert manifest.case_set_version == body["case_set_version"]
    assert manifest.seed == body["seed"]
    assert len(manifest.cases) == body["case_count"]


# --- 16: requires no environment variables ----------------------------------


def test_cli_requires_no_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    _unset_analyst_env(monkeypatch)

    run_analyst_benchmark.main([])

    body = json.loads(capsys.readouterr().out)
    _cleanup_reports.append(Path(body["report_path"]))
    assert body["case_count"] > 0


# --- 17: ANALYST_PROVIDER=anthropic is set but ignored ----------------------


def test_cli_ignores_analyst_provider_env_var(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    monkeypatch.setenv("ANALYST_PROVIDER", "anthropic")

    run_analyst_benchmark.main([])

    body = json.loads(capsys.readouterr().out)
    report_path = Path(body["report_path"])
    _cleanup_reports.append(report_path)
    manifest = AnalystBenchmarkManifest.model_validate_json(
        report_path.read_text(encoding="utf-8")
    )
    assert manifest.provider_id == "deterministic"


# --- 18: bounded-argument-set structural scan (Task 7F: extended) -----------


def test_cli_exposes_only_seed_argument() -> None:
    parser = run_analyst_benchmark.build_parser()
    dest_names = {action.dest for action in parser._actions if action.dest != "help"}
    assert dest_names == {"seed", "compare_anthropic"}


# --- 19: invalid/negative seed rejected at argparse level -------------------


def test_cli_rejects_negative_or_non_integer_seed() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_analyst_benchmark.build_parser().parse_args(["--seed", "-5"])
    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as exc_info:
        run_analyst_benchmark.build_parser().parse_args(["--seed", "not-an-integer"])
    assert exc_info.value.code == 2


# --- 20: exit zero on success ------------------------------------------------


def test_cli_exit_zero_on_success(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    """``main()`` never calls ``sys.exit`` on a successful run (only
    ``scripts._shared.fail`` -- an error path -- does); a plain, non-raising
    return from ``main()`` is this script's own exit-0 behaviour, mirroring
    ``test_get_review_packet_cli_availability.py``'s identical convention."""
    _unset_analyst_env(monkeypatch)

    run_analyst_benchmark.main([])

    body = json.loads(capsys.readouterr().out)
    _cleanup_reports.append(Path(body["report_path"]))


# --- 21: no subprocess/pickle/joblib in this script -------------------------


def test_no_subprocess_pickle_or_joblib_in_benchmark_scripts() -> None:
    source_path = run_analyst_benchmark.__file__
    assert source_path is not None
    with open(source_path, encoding="utf-8") as handle:  # noqa: PTH123
        source = handle.read()
    for forbidden in ("import pickle", "import joblib", "import subprocess", "os.system"):
        assert forbidden not in source, f"run_analyst_benchmark.py imports/uses {forbidden!r}"


# --- 22: no raw narrative text in stdout ------------------------------------


def test_cli_never_prints_full_narrative_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    _unset_analyst_env(monkeypatch)

    run_analyst_benchmark.main([])

    raw_output = capsys.readouterr().out
    body = json.loads(raw_output)
    _cleanup_reports.append(Path(body["report_path"]))

    for forbidden in (
        "see cited references for detail",
        "No grounded citation was available in scope",
    ):
        assert forbidden not in raw_output


# --- 23 (Task 7F, L.2): benchmark.py remains permanently Anthropic-free ----


def test_benchmark_module_never_references_anthropic() -> None:
    """Unchanged assertion from Task 7D's original blanket test, now scoped
    to ``benchmark.py`` only (L.2 item 1) -- ``benchmark.py`` is never
    touched by Task 7F (L.6) and must remain permanently Anthropic-free."""
    source_path = benchmark_module.__file__
    assert source_path is not None
    with open(source_path, encoding="utf-8") as handle:  # noqa: PTH123
        source = handle.read()
    for forbidden in _FORBIDDEN_ANTHROPIC_TOKENS:
        assert forbidden not in source, f"{benchmark_module.__name__} references {forbidden!r}"


# --- 24 (Task 7F, L.2): default invocation imports anthropic only lazily ---


def test_default_invocation_imports_anthropic_only_lazily() -> None:
    """AST-based replacement (L.2 item 2) for the source-text scan that no
    longer works for ``run_analyst_benchmark.py`` specifically, now that the
    file legitimately contains ``anthropic``-related tokens inside the
    ``--compare-anthropic`` branch. Parses the module and asserts zero
    ``ast.Import``/``ast.ImportFrom`` node whose module name is
    ``"anthropic"``, starts with ``"anthropic."``, or is
    ``"app.analyst.providers.anthropic"`` **at module (top) scope** -- i.e.
    only among the module's direct top-level ``body`` statements, never
    inside any nested ``ast.FunctionDef``/``ast.AsyncFunctionDef``. This
    proves the default (no-flag) invocation structurally cannot import
    ``anthropic``, while permitting the legitimate function-local imports
    inside ``_body()``'s ``if args.compare_anthropic:`` branch."""
    source_path = run_analyst_benchmark.__file__
    assert source_path is not None
    tree = ast.parse(Path(source_path).read_text(encoding="utf-8"))

    def _is_forbidden(module_name: str) -> bool:
        return (
            module_name == "anthropic"
            or module_name.startswith("anthropic.")
            or module_name == "app.analyst.providers.anthropic"
        )

    offenders: list[str] = []
    for node in tree.body:  # only direct top-level statements, never nested
        if isinstance(node, ast.Import):
            offenders.extend(alias.name for alias in node.names if _is_forbidden(alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module is not None and _is_forbidden(
            node.module
        ):
            offenders.append(node.module)
    assert offenders == []


# --- Task 7F, L.12: --compare-anthropic success (fixed, valid fake response)


def test_compare_anthropic_success_writes_two_files_and_valid_comparison(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", _FIXTURE_API_KEY)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)
    monkeypatch.setattr(
        anthropic, "AsyncAnthropic", _build_fake_async_anthropic_class(_valid_response)
    )

    run_analyst_benchmark.main(["--compare-anthropic"])

    raw_output = capsys.readouterr().out
    body = json.loads(raw_output)
    report_path = Path(body["report_path"])
    comparison_report_path = Path(body["comparison_report_path"])
    _cleanup_reports.append(report_path)
    _cleanup_reports.append(comparison_report_path)

    assert report_path.is_file()
    assert comparison_report_path.is_file()

    comparison = AnalystBenchmarkComparison.model_validate_json(
        comparison_report_path.read_text(encoding="utf-8")
    )
    assert comparison.anthropic_run.provider_id == "anthropic"
    assert str(comparison.anthropic_run.run_id) == body["anthropic_run_id"]
    assert comparison.anthropic_run.result_hash == body["anthropic_result_hash"]
    assert comparison.anthropic_run.case_set_id == comparison.deterministic_run.case_set_id
    assert (
        comparison.anthropic_run.case_set_version == comparison.deterministic_run.case_set_version
    )
    assert comparison.anthropic_run.seed == comparison.deterministic_run.seed

    assert {m.metric_name for m in comparison.metric_comparisons} == set(_METRIC_NAMES)
    assert len(comparison.metric_comparisons) == len(_METRIC_NAMES)

    deterministic_case_ids = {case.case_id for case in comparison.deterministic_run.cases}
    anthropic_case_ids = {case.case_id for case in comparison.anthropic_run.cases}
    comparison_case_ids = {case.case_id for case in comparison.case_comparisons}
    assert comparison_case_ids == deterministic_case_ids == anthropic_case_ids

    # Extends test_cli_never_prints_full_narrative_text's pattern to the
    # --compare-anthropic success path (L.12): stdout is still only the
    # bounded report_fields JSON, never raw narrative text from either
    # provider.
    for forbidden in (
        "see cited references for detail",
        "No grounded citation was available in scope",
        "The retrieved evidence supports this assessment.",
    ):
        assert forbidden not in raw_output


# --- Task 7F, L.9/L.12: all-Anthropic-cases-FAILED still exits 0 -----------


def test_compare_anthropic_all_cases_failed_still_exits_zero(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    """Proves L.9's central, previously-untested claim: a fully-failed
    Anthropic side (every case's ``.messages.create()`` call returns a
    structurally invalid response) is still a valid, honestly-reported
    comparison outcome, never a comparison-command failure -- construction
    itself succeeded, only per-case generation failed, which
    ``AnalystAgent.generate()`` already absorbs into a normal
    ``AttemptStatus.FAILED`` result per case."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", _FIXTURE_API_KEY)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)
    monkeypatch.setattr(
        anthropic, "AsyncAnthropic", _build_fake_async_anthropic_class(_malformed_response)
    )

    run_analyst_benchmark.main(["--compare-anthropic"])  # must not raise/exit nonzero

    body = json.loads(capsys.readouterr().out)
    report_path = Path(body["report_path"])
    comparison_report_path = Path(body["comparison_report_path"])
    _cleanup_reports.append(report_path)
    _cleanup_reports.append(comparison_report_path)

    assert report_path.is_file()
    assert comparison_report_path.is_file()

    comparison = AnalystBenchmarkComparison.model_validate_json(
        comparison_report_path.read_text(encoding="utf-8")
    )

    # NOTE on a corrected assertion relative to plan Section L.12's literal
    # text: L.12 states this metric should read `== 0.0`. Tracing
    # `app.analyst_evaluation.metrics.verifier_pass_rate` /`_eligible_
    # verifications` /`_rate` directly shows `verifier_pass_rate` is the
    # fraction of cases with a non-`None` `VerificationResult` (i.e. cases
    # that reached Stage 5 of `AnalystAgent.generate()`) whose
    # `overall_status == PASSED`; when every case fails at Stage 3 (this
    # test's scenario -- provider-call failure, before verification ever
    # runs), the eligible population is empty, so `_rate(0, 0, ...)` returns
    # `MetricValue(value=None, undefined_reason="no successful generation
    # attempts in this run")`, never a fabricated `0.0` (this is
    # `MetricValue`'s own documented, tested zero-denominator convention,
    # `app.analyst_evaluation.metrics` module docstring: "a mathematically
    # undefined case ... always reports `MetricValue(value=None,
    # undefined_reason=...)`, never a fabricated `0.0`"). This assertion
    # reflects the actually-observed, correct behavior; see the delegating
    # agent's final report for this discrepancy flagged against the plan
    # text rather than silently resolved.
    verifier_pass_rate = comparison.anthropic_run.metrics["verifier_pass_rate"]
    assert verifier_pass_rate.value is None
    assert verifier_pass_rate.undefined_reason == "no successful generation attempts in this run"

    assert len(comparison.case_comparisons) > 0
    for case_comparison in comparison.case_comparisons:
        assert case_comparison.anthropic.attempt_status == AttemptStatus.FAILED


# --- Task 7F, L.9/L.12: missing ANTHROPIC_API_KEY is a clean, typed skip ---


def test_compare_anthropic_missing_api_key_exits_one_with_credential_missing_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)
    monkeypatch.delenv("ANALYST_PROVIDER", raising=False)
    monkeypatch.setattr(anthropic, "AsyncAnthropic", _UnreachableAsyncAnthropic)

    before = _list_artifact_filenames()
    with pytest.raises(SystemExit) as exc_info:
        run_analyst_benchmark.main(["--compare-anthropic"])
    assert exc_info.value.code == 1

    stderr_body = json.loads(capsys.readouterr().err)
    assert stderr_body["error"] == "anthropic_credential_missing"
    assert stderr_body["message"] == (
        "Anthropic comparison skipped: ANTHROPIC_API_KEY is not set."
    )

    after = _list_artifact_filenames()
    new_files = after - before
    # fail() writes only to stderr and calls sys.exit(1) before
    # print_json_object ever runs, so there is no partial stdout to derive a
    # path from -- the only viable check is this before/after directory
    # listing diff (L.12's corrected wording).
    assert len(new_files) == 1
    (new_file,) = new_files
    assert new_file.startswith("analyst-benchmark-")
    assert not new_file.startswith("analyst-comparison-")
    _cleanup_reports.append(_artifact_dir() / new_file)


# --- Task 7F, L.9/L.12: missing ANALYST_MODEL_ID is a clean, typed skip ----


def test_compare_anthropic_missing_model_id_exits_one_with_model_id_missing_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _cleanup_reports: list[Path],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", _FIXTURE_API_KEY)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    monkeypatch.delenv("ANALYST_PROVIDER", raising=False)
    monkeypatch.setattr(anthropic, "AsyncAnthropic", _UnreachableAsyncAnthropic)

    before = _list_artifact_filenames()
    with pytest.raises(SystemExit) as exc_info:
        run_analyst_benchmark.main(["--compare-anthropic"])
    assert exc_info.value.code == 1

    stderr_body = json.loads(capsys.readouterr().err)
    assert stderr_body["error"] == "anthropic_model_id_missing"
    assert stderr_body["message"] == (
        "Anthropic comparison skipped: ANALYST_MODEL_ID is not set."
    )

    after = _list_artifact_filenames()
    new_files = after - before
    assert len(new_files) == 1
    (new_file,) = new_files
    assert new_file.startswith("analyst-benchmark-")
    assert not new_file.startswith("analyst-comparison-")
    _cleanup_reports.append(_artifact_dir() / new_file)
