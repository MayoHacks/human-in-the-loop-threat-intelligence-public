"""Run Phase 17 evaluation: `uv run --directory backend python -m scripts.run_real_evaluation`."""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

from app.publicdata.loader import PublicDatasetLoadError
from app.realeval.leakage import LeakageError
from app.realeval.runner import (
    DEFAULT_OUTPUT_DIR,
    EvaluationConfig,
    HoldoutRefusedError,
    run_evaluation,
    run_holdout_evaluation,
)


class _FixedErrorArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command arguments.\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _FixedErrorArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshots",
        type=Path,
        required=True,
        help="Root directory containing validated KEV, NVD, and EPSS snapshots.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help=(
            "Results directory (defaults to REAL_EVALUATION_OUTPUT_DIR or "
            "backend/.local-evaluation)."
        ),
    )
    parser.add_argument("--seed", type=int, default=17031, help="Fixed evaluation seed.")
    parser.add_argument(
        "--final-holdout",
        action="store_true",
        help="The single closeout run on the reserved holdout origins (needs --frozen-result).",
    )
    parser.add_argument(
        "--frozen-result",
        help="Reproducibility hash of the development result whose choices are frozen.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.final_holdout != (args.frozen_result is not None):
        print("error: --final-holdout and --frozen-result go together.", file=sys.stderr)
        raise SystemExit(2)
    try:
        if args.final_holdout:
            destination = run_holdout_evaluation(
                args.snapshots,
                args.frozen_result,
                args.output_dir,
                config=EvaluationConfig(seed=args.seed),
            )
        else:
            destination = run_evaluation(
                args.snapshots,
                args.output_dir,
                config=EvaluationConfig(seed=args.seed),
            )
    except HoldoutRefusedError as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}, sort_keys=True), file=sys.stderr)
        raise SystemExit(1) from None
    except LeakageError as exc:
        print(
            json.dumps(
                {"error": "unexplained_label_leak", "message": str(exc)}, sort_keys=True
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except PublicDatasetLoadError as exc:
        print(
            json.dumps({"error": exc.code, "message": str(exc)}, sort_keys=True),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except FileExistsError as exc:
        result_path = Path(exc.filename) if exc.filename else DEFAULT_OUTPUT_DIR
        print(
            json.dumps(
                {
                    "error": "result_already_exists",
                    "message": f"A result already exists at {result_path}.",
                },
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except (OSError, ValueError):
        print(
            json.dumps(
                {"error": "evaluation_failed", "message": "The real evaluation failed."},
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    print(
        json.dumps(
            {"result_file": str(destination), "report_file": str(destination.with_suffix(".md"))},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
