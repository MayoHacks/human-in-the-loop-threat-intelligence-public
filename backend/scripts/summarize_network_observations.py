"""Print a read-only summary of one or more local network-observation imports (Phase 18)."""

import argparse
import json
import sys
from typing import NoReturn

from app.netobs.errors import NetobsError
from app.netobs.summary import list_imports, summarize_import


class _FixedErrorArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command arguments.\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _FixedErrorArgumentParser(description=__doc__.split("\n\n")[0])
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--source-sha256",
        help="Summarize one import selected by its 64-character lowercase SHA-256.",
    )
    selection.add_argument(
        "--list", action="store_true", help="List import hashes, counts, and times."
    )
    return parser


def _fail(code: str, message: str) -> NoReturn:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)
    sys.exit(1)


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        result = {"imports": list_imports()} if args.list else summarize_import(args.source_sha256)
    except NetobsError as exc:
        _fail(exc.code, str(exc))
    except Exception:  # noqa: BLE001 -- fixed message only; never disclose observations or paths
        _fail("internal_error", "The summary failed unexpectedly.")
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
