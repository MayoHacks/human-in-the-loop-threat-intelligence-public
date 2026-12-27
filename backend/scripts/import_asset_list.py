"""Import a CSV asset list of your own network into local records (Phase 18, ADR-0030).

The command reads only the file you name and sends nothing to any host. It requires
``NETWORK_DISCOVERY_MODE=passive`` and ``--attest-own-network``. MAC addresses are kept locally by
default, and ``--drop-mac`` drops them (``--keep-mac`` is accepted and does nothing). A ``mac`` cell
that is not a MAC address is left out and counted, never a reason to reject the file. Importing the
same file again with the other MAC setting is refused and changes nothing. Output contains only
counts and the source hash.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    NETWORK_DISCOVERY_MODE=passive python -m scripts.import_asset_list \\
        --file assets.csv --attest-own-network [--drop-mac]

See ``docs/local-network-data.md``.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

from app.clock import SystemClock
from app.netobs.errors import NetobsError
from app.netobs.importer import import_asset_list_file


class _FixedErrorArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, "error: invalid command arguments.\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _FixedErrorArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--file", required=True, type=Path, help="A CSV asset-list file.")
    parser.add_argument(
        "--attest-own-network",
        action="store_true",
        help="Attest that the data describes a network you own or are authorized to assess.",
    )
    parser.add_argument(
        "--drop-mac",
        action="store_true",
        help="Drop MAC addresses at import (they are kept locally by default).",
    )
    parser.add_argument(
        "--keep-mac",
        action="store_true",
        help="Accepted for older scripts; does nothing (MAC addresses are kept by default).",
    )
    return parser


def _fail(code: str, message: str) -> NoReturn:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)
    sys.exit(1)


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        result = import_asset_list_file(
            args.file,
            attested=args.attest_own_network,
            clock=SystemClock(),
            keep_mac=not args.drop_mac,
        )
    except NetobsError as exc:
        _fail(exc.code, str(exc))
    except Exception:  # noqa: BLE001 -- fixed message only; never disclose input or paths
        _fail("internal_error", "The import failed unexpectedly.")

    manifest = result.manifest
    print(
        json.dumps(
            {
                "already_imported": result.already_imported,
                "host_count": manifest.host_count,
                "link_count": manifest.link_count,
                "mac_addresses_kept": manifest.mac_addresses_kept,
                "mac_values_dropped": result.mac_values_dropped,
                "service_count": manifest.service_count,
                "source_sha256": manifest.source_sha256,
            },
            sort_keys=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
