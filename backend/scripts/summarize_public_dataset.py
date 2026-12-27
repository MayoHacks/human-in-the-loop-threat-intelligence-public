"""Print count-only metadata for local Phase 16 public-data snapshots."""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

from app.publicdata.loader import PublicDatasetLoadError, get_default_snapshot_root
from app.publicdata.summary import summarize


class _FixedErrorArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        del message
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command arguments.\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _FixedErrorArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--root", type=Path, help="Snapshot directory (defaults to the local data root)."
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    root = args.root if args.root is not None else get_default_snapshot_root()
    try:
        result = summarize(root)
    except PublicDatasetLoadError as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}, sort_keys=True), file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:  # noqa: BLE001 -- fixed text only; do not disclose local paths or data
        print(
            json.dumps(
                {"error": "summary_failed", "message": "The public data summary failed."},
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    print(json.dumps(result.to_dict(), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
