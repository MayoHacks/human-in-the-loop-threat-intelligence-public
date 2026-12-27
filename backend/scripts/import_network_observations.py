"""Imports one Nmap XML file of your own network's observations into local records (Phase 18,
ADR-0030). Passive only: this command reads the file you name and sends nothing to any host.

It does nothing unless ``NETWORK_DISCOVERY_MODE=passive`` is set, and it requires
``--attest-own-network``: the data must describe a network you own or are authorized to assess.
Records are written under a git-ignored local directory (``NETWORK_OBSERVATIONS_DIR``, default
``backend/.local-network-data``) keyed by the file's SHA-256; they are never committed. MAC
addresses are kept locally by default, and ``--drop-mac`` drops them (``--keep-mac`` is accepted
and does nothing). Importing the same file again with the other MAC setting is refused and changes
nothing. Output is one JSON object of counts and the source hash (no addresses or names).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    NETWORK_DISCOVERY_MODE=passive python -m scripts.import_network_observations \\
        --file scan.xml --attest-own-network [--drop-mac]

See ``docs/local-network-data.md``.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NoReturn

from app.clock import SystemClock
from app.netobs.errors import NetobsError
from app.netobs.importer import import_nmap_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--file", required=True, type=Path, help="An Nmap XML (-oX) file.")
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
        result = import_nmap_file(
            args.file,
            attested=args.attest_own_network,
            clock=SystemClock(),
            keep_mac=not args.drop_mac,
        )
    except NetobsError as exc:
        _fail(exc.code, str(exc))
    except Exception:  # noqa: BLE001 -- a fixed message only: never a path, address, or trace
        _fail("internal_error", "The import failed unexpectedly.")
    manifest = result.manifest
    print(
        json.dumps(
            {
                "already_imported": result.already_imported,
                "host_count": manifest.host_count,
                "link_count": manifest.link_count,
                "mac_addresses_kept": manifest.mac_addresses_kept,
                "service_count": manifest.service_count,
                "source_sha256": manifest.source_sha256,
            },
            sort_keys=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
