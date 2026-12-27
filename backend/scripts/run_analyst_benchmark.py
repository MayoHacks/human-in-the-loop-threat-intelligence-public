"""Runs the deterministic-provider Phase 7 analyst-evaluation benchmark
(ADR-0015 Task 7D) over the checked-in synthetic case set and writes a
versioned, hashable ``AnalystBenchmarkManifest`` report -- the only CLI
entry point over ``app.analyst_evaluation.benchmark.run_benchmark``.

Credential-free and network-free by construction, not by hoping the
environment is clean: this script binds
``app.analyst.providers.deterministic_template.DeterministicTemplateAnalystProvider``
directly and never calls ``app.config.get_analyst_provider()`` or
``app.services.analyst.resolve_configured_analyst_provider()`` -- so a
stray ``ANALYST_PROVIDER=anthropic`` in the environment has no effect on
this script's mandatory path. It also constructs three purpose-built,
evaluation-only stand-in repositories, seeded 1:1 from
``app.analyst_evaluation.cases.build_case_set()``'s output -- **not** the
real, checksum/ownership-verifying ``app.adapters.memory_retrieval``
adapters, which cannot be seeded from a case seed's already-discarded
``EvidenceChunk``/``RetrievalRun`` data (see ADR-0015's Task 7D design
notes). Zero persistence, zero audit records: ``AnalystAgent.generate()``
is called directly, never ``app.services.analyst.GenerateAnalystNarrative``.

Output path is fixed, not configurable: always
``backend/.artifacts/analyst_evaluation/analyst-benchmark-{run_id}.json``
(created if the parent directory is absent). There is no ``--output``/
``--overwrite`` flag -- every invocation mints a fresh ``run_id``, so no two
runs ever collide; semantic reproducibility is represented by the
manifest's own ``result_hash``, not by the filename.

**Optional ``--compare-anthropic`` (Phase 7 Task 7F, ADR-0015).** With this
opt-in flag, the same checked-in case set and seed are additionally run
through the real ``app.analyst.providers.anthropic.AnthropicAnalystProvider``
(credentials from ``ANTHROPIC_API_KEY``/``ANALYST_MODEL_ID``, exactly as that
provider's own bare constructor already reads by default -- there is no
``--api-key``/``--model`` override flag), and a bounded, provider-neutral
``app.analyst_evaluation.comparison.AnalystBenchmarkComparison`` artifact
(raw values plus signed deltas only, never a winner) is written to
``backend/.artifacts/analyst_evaluation/analyst-comparison-{comparison_id}.json``.
The deterministic manifest is always written first, unconditionally, before
any Anthropic-related code runs; a missing credential/model id fails this
one flag's branch cleanly (exit ``1``, JSON error code
``"anthropic_credential_missing"``/``"anthropic_model_id_missing"``) without
affecting the already-written deterministic manifest. Every ``anthropic``-
related import is local to this one CLI branch -- the default (no-flag)
invocation never imports ``anthropic`` or
``app.analyst.providers.anthropic``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.run_analyst_benchmark [--seed 7000] [--compare-anthropic]
"""

import argparse
import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID, uuid4

from app.analyst.agent import AnalystAgent
from app.analyst.context_builder import CONTEXT_BUILDER_VERSION
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    PROVIDER_MODEL_ID,
    DeterministicTemplateAnalystProvider,
)
from app.analyst.verifier import GROUNDING_VERIFIER_VERSION
from app.analyst_evaluation.benchmark import run_benchmark
from app.analyst_evaluation.cases import (
    DEFAULT_SEED,
    AnalystEvaluationCaseSeed,
    build_case_set,
)
from app.clock import SystemClock
from app.repositories.errors import RecordNotFoundError
from app.schemas.analyst import ANALYST_DISCLOSURE_TEXT
from app.schemas.claims import (
    AnalysisClaim,
    ClaimEvidenceLink,
    EvidenceCitation,
    HumanReviewPacket,
)
from app.schemas.explanation import ExplanationPacket, FeatureContribution, RuleExplanationComponent
from app.schemas.retrieval import EvidenceBundle
from app.services.analyst import (
    DEFAULT_ANALYST_PROMPT_ID,
    DEFAULT_ANALYST_PROMPT_VERSION,
    default_analyst_context_budget,
)
from scripts._shared import fail, print_json_object, run

# --- evaluation-only stand-in repositories (private to this file) --------
#
# None of these three classes performs any checksum or ownership
# verification of any kind -- unlike the real, checksum/ownership-verifying
# adapters in app.adapters.memory_retrieval, which structurally satisfy the
# same Protocols but cannot be seeded from an AnalystEvaluationCaseSeed's
# already-discarded EvidenceChunk/RetrievalRun data. Deliberately not named
# with an "InMemory<X>Repository" prefix, to avoid textual confusion with
# those real adapters.


class _SeededHumanReviewPacketRepository:
    """Evaluation-only stand-in for
    ``app.repositories.retrieval_interfaces.HumanReviewPacketRepository``,
    seeded 1:1 from ``AnalystEvaluationCaseSeed.human_review_packet``.
    Performs no checksum or ownership verification -- see module docstring.
    """

    def __init__(self, case_seeds: Sequence[AnalystEvaluationCaseSeed]) -> None:
        self._by_packet_id = {
            case_seed.human_review_packet.packet_id: case_seed for case_seed in case_seeds
        }

    async def get(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        try:
            case_seed = self._by_packet_id[packet_id]
        except KeyError:
            raise RecordNotFoundError(f"HumanReviewPacket {packet_id} not found.") from None
        return (
            case_seed.human_review_packet,
            list(case_seed.claims),
            list(case_seed.citations),
            list(case_seed.links),
        )

    async def add(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> None:
        raise NotImplementedError("run_analyst_benchmark.py never writes packets")

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]
    ]:
        raise NotImplementedError("AnalystAgent.generate() never calls this")


class _SeededExplanationRepository:
    """Evaluation-only stand-in for
    ``app.repositories.retrieval_interfaces.ExplanationRepository``, seeded
    1:1 from ``AnalystEvaluationCaseSeed.explanation``. Performs no checksum
    or ownership verification -- see module docstring."""

    def __init__(self, case_seeds: Sequence[AnalystEvaluationCaseSeed]) -> None:
        self._by_explanation_id = {
            case_seed.explanation.explanation_id: case_seed for case_seed in case_seeds
        }

    async def get(
        self, explanation_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        try:
            case_seed = self._by_explanation_id[explanation_id]
        except KeyError:
            raise RecordNotFoundError(f"ExplanationPacket {explanation_id} not found.") from None
        return (
            case_seed.explanation,
            list(case_seed.feature_contributions),
            list(case_seed.rule_explanation_components),
        )

    async def add(
        self,
        packet: ExplanationPacket,
        feature_contributions: list[FeatureContribution],
        rule_components: list[RuleExplanationComponent],
    ) -> None:
        raise NotImplementedError("run_analyst_benchmark.py never writes explanations")

    async def get_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
        raise NotImplementedError("AnalystAgent.generate() never calls this")


class _SeededEvidenceBundleRepository:
    """Evaluation-only stand-in for
    ``app.repositories.retrieval_interfaces.EvidenceBundleRepository``,
    seeded 1:1 from ``AnalystEvaluationCaseSeed.evidence_bundle``. Performs
    no checksum or ownership verification -- see module docstring."""

    def __init__(self, case_seeds: Sequence[AnalystEvaluationCaseSeed]) -> None:
        self._by_bundle_id = {
            case_seed.evidence_bundle.bundle_id: case_seed.evidence_bundle
            for case_seed in case_seeds
        }

    async def get(self, bundle_id: UUID) -> EvidenceBundle:
        try:
            return self._by_bundle_id[bundle_id]
        except KeyError:
            raise RecordNotFoundError(f"EvidenceBundle {bundle_id} not found.") from None

    async def get_for_run(self, retrieval_run_id: UUID) -> EvidenceBundle:
        raise NotImplementedError("AnalystAgent.generate() never calls this")


# --- source-revision resolution: pure filesystem, never subprocess -------


def _read_source_revision(repo_root: Path) -> str | None:
    """Best-effort ``.git/HEAD`` resolution -- reads ``<repo_root>/.git/HEAD``
    and, if it is a symbolic ref, the named file beneath ``<repo_root>/.git/``.
    Returns the resolved 40-hex-character SHA, or ``None`` on any
    ``OSError``, malformed content, or missing ``.git`` directory. Never
    raises, never shells out, never mutates anything."""
    try:
        head_content = (repo_root / ".git" / "HEAD").read_text(encoding="utf-8").strip()
        if head_content.startswith("ref: "):
            ref = head_content[len("ref: ") :].strip()
            revision = (repo_root / ".git" / ref).read_text(encoding="utf-8").strip()
        else:
            revision = head_content
    except OSError:
        return None

    if len(revision) == 40 and all(char in "0123456789abcdef" for char in revision.lower()):
        return revision
    return None


# --- atomic JSON write -------------------------------------------------


def _write_json_atomically(payload: dict[str, object], final_path: Path) -> None:
    """Mirrors ``app.adapters.filesystem_artifact_store``'s atomic-write
    idiom: write to a temp file in the same destination directory, fsync,
    close, then ``os.replace`` onto the final path -- never write directly
    into the final path. Content-agnostic (Task 7F, ADR-0015): reused for
    both the deterministic manifest and the optional comparison artifact."""
    serialized = json.dumps(payload, sort_keys=True, indent=2)
    directory = final_path.parent
    fd, tmp_name = tempfile.mkstemp(
        dir=directory, prefix=".analyst-benchmark.tmp-", suffix=".json"
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, final_path)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


# --- CLI --------------------------------------------------------------------


def _non_negative_seed(raw: str) -> int:
    """``argparse`` ``type=`` callable for ``--seed``: must parse as a
    non-negative integer. Raising ``argparse.ArgumentTypeError`` here makes
    argparse itself reject a malformed/negative value with exit code ``2``."""
    try:
        value = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer value: {raw!r}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"--seed must be a non-negative integer, got {value}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=_non_negative_seed, default=DEFAULT_SEED)
    parser.add_argument("--compare-anthropic", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        clock = SystemClock()
        generated_at = clock.now()

        script_path = Path(__file__).resolve()
        backend_dir = script_path.parents[1]
        repo_root = script_path.parents[2]
        source_revision = _read_source_revision(repo_root)

        case_seeds = build_case_set(seed=args.seed)

        # Shared 1:1 with the (conditionally constructed) Anthropic agent
        # below (Task 7F L.4's same-input guarantee) -- these stand-ins
        # never call .add(), so reusing the same instances across both
        # agents is safe and strictly stronger than re-deriving two
        # separate but equal-by-value repository sets.
        human_review_packets = _SeededHumanReviewPacketRepository(case_seeds)
        explanations = _SeededExplanationRepository(case_seeds)
        evidence_bundles = _SeededEvidenceBundleRepository(case_seeds)

        agent = AnalystAgent(
            human_review_packets=human_review_packets,
            explanations=explanations,
            evidence_bundles=evidence_bundles,
            clock=clock,
            id_factory=uuid4,
            provider_id=PROVIDER_ID,
            provider_adapter_version=PROVIDER_ADAPTER_VERSION,
            provider_factory=lambda: DeterministicTemplateAnalystProvider(),
            context_budget=default_analyst_context_budget(),
            prompt_id=DEFAULT_ANALYST_PROMPT_ID,
            prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
        )

        run_id = uuid4()
        manifest = await run_benchmark(
            agent=agent,
            case_seeds=case_seeds,
            run_id=run_id,
            seed=args.seed,
            provider_id=PROVIDER_ID,
            provider_adapter_version=PROVIDER_ADAPTER_VERSION,
            provider_model_id=PROVIDER_MODEL_ID,
            prompt_id=DEFAULT_ANALYST_PROMPT_ID,
            prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
            context_builder_version=CONTEXT_BUILDER_VERSION,
            verifier_version=GROUNDING_VERIFIER_VERSION,
            generated_at=generated_at,
            source_revision=source_revision,
            disclosure=ANALYST_DISCLOSURE_TEXT,
        )

        output_dir = backend_dir / ".artifacts" / "analyst_evaluation"
        output_dir.mkdir(parents=True, exist_ok=True)
        report_path = output_dir / f"analyst-benchmark-{run_id}.json"
        _write_json_atomically(manifest.model_dump(mode="json"), report_path)

        report_fields: dict[str, object] = {
            "report_path": str(report_path),
            "run_id": str(manifest.run_id),
            "case_set_id": manifest.case_set_id,
            "case_set_version": manifest.case_set_version,
            "seed": manifest.seed,
            "result_hash": manifest.result_hash,
            "case_count": len(manifest.cases),
            "metrics": {
                name: value.model_dump(mode="json") for name, value in manifest.metrics.items()
            },
        }

        # --- Task 7F (ADR-0015): optional deterministic-vs-Anthropic
        # comparison. Every import in this branch is local -- the default
        # (no-flag) invocation never imports `anthropic` or
        # `app.analyst.providers.anthropic`.
        if args.compare_anthropic:
            from app.analyst.errors import (
                AnthropicCredentialMissingError,
                AnthropicModelIdMissingError,
            )
            from app.analyst.providers.anthropic import (
                PROVIDER_ADAPTER_VERSION as ANTHROPIC_PROVIDER_ADAPTER_VERSION,
            )
            from app.analyst.providers.anthropic import PROVIDER_ID as ANTHROPIC_PROVIDER_ID
            from app.analyst.providers.anthropic import AnthropicAnalystProvider
            from app.analyst_evaluation.comparison import compare_benchmark_manifests
            from app.config import get_analyst_model_id

            # Eager, one-time preflight construction -- never a lazy
            # `provider_factory=lambda: AnthropicAnalystProvider()` closure.
            # AnalystAgent.generate() already absorbs every
            # AnalystProviderError raised *inside* a provider_factory it
            # calls into a normal per-case FAILED result; constructing here,
            # outside run_benchmark(), is the only way a missing credential/
            # model id surfaces as this CLI's own distinguishable, typed
            # exit-1 skip rather than a silently-all-FAILED "comparison".
            try:
                anthropic_provider = AnthropicAnalystProvider()
            except AnthropicCredentialMissingError:
                fail(
                    "anthropic_credential_missing",
                    "Anthropic comparison skipped: ANTHROPIC_API_KEY is not set.",
                )
            except AnthropicModelIdMissingError:
                fail(
                    "anthropic_model_id_missing",
                    "Anthropic comparison skipped: ANALYST_MODEL_ID is not set.",
                )

            anthropic_model_id = get_analyst_model_id()
            # AnthropicAnalystProvider() above already validated this is
            # non-empty; re-reading it here only for the manifest's own
            # descriptive provider_model_id provenance field.
            assert anthropic_model_id is not None

            anthropic_agent = AnalystAgent(
                human_review_packets=human_review_packets,
                explanations=explanations,
                evidence_bundles=evidence_bundles,
                clock=clock,
                id_factory=uuid4,
                provider_id=ANTHROPIC_PROVIDER_ID,
                provider_adapter_version=ANTHROPIC_PROVIDER_ADAPTER_VERSION,
                # Returns the ALREADY-CONSTRUCTED single instance above,
                # never re-invokes the constructor -- deliberately NOT
                # `lambda: AnthropicAnalystProvider()`.
                provider_factory=lambda: anthropic_provider,
                context_budget=default_analyst_context_budget(),
                prompt_id=DEFAULT_ANALYST_PROMPT_ID,
                prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
            )

            anthropic_run_id = uuid4()
            anthropic_manifest = await run_benchmark(
                agent=anthropic_agent,
                case_seeds=case_seeds,
                run_id=anthropic_run_id,
                seed=args.seed,
                provider_id=ANTHROPIC_PROVIDER_ID,
                provider_adapter_version=ANTHROPIC_PROVIDER_ADAPTER_VERSION,
                provider_model_id=anthropic_model_id,
                prompt_id=DEFAULT_ANALYST_PROMPT_ID,
                prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
                context_builder_version=CONTEXT_BUILDER_VERSION,
                verifier_version=GROUNDING_VERIFIER_VERSION,
                generated_at=generated_at,
                source_revision=source_revision,
                disclosure=ANALYST_DISCLOSURE_TEXT,
            )

            comparison_id = uuid4()
            comparison = compare_benchmark_manifests(
                deterministic_run=manifest,
                anthropic_run=anthropic_manifest,
                comparison_id=comparison_id,
                generated_at=generated_at,
                disclosure=ANALYST_DISCLOSURE_TEXT,
            )

            comparison_report_path = output_dir / f"analyst-comparison-{comparison_id}.json"
            _write_json_atomically(comparison.model_dump(mode="json"), comparison_report_path)

            report_fields["comparison_report_path"] = str(comparison_report_path)
            report_fields["comparison_id"] = str(comparison_id)
            report_fields["anthropic_run_id"] = str(anthropic_manifest.run_id)
            report_fields["anthropic_result_hash"] = anthropic_manifest.result_hash
            report_fields["anthropic_metrics"] = {
                name: value.model_dump(mode="json")
                for name, value in anthropic_manifest.metrics.items()
            }

        print_json_object(**report_fields)

    run(_body)


if __name__ == "__main__":
    main()
