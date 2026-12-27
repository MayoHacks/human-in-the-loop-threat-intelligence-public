"""Accepts one stored import of your own network as the baseline (Phase 18, 18D; ADR-0030).

A baseline is what "normal" looks like for this network: later imports are compared with it, and a
new host, a new open port, or a changed service version is reported as a deviation. Accepting is a
deliberate act of yours: the command does nothing unless ``NETWORK_DISCOVERY_MODE=passive`` is set,
requires ``--attest-own-network``, and never runs automatically. Each acceptance appends a numbered,
hash-chained record under ``<observations dir>/baselines/`` (earlier ones are kept). Nothing is sent
anywhere. Output is one JSON object (the record's number, the import hash, and the time).

Usage (from ``backend/``)::

    NETWORK_DISCOVERY_MODE=passive python -m scripts.accept_baseline \\
        --import-id <the 64-character source_sha256 printed by the import> --attest-own-network

``--show`` prints the current baseline without changing anything.

See ``docs/local-network-data.md``.
"""

import argparse
import json
import sys
from typing import NoReturn

from app.clock import SystemClock
from app.netobs.assess.baseline import accept_baseline, current_baseline
from app.netobs.errors import NetobsError
from app.netobs.mode import require_data_mode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--import-id", help="The source_sha256 of a stored import.")
    parser.add_argument(
        "--attest-own-network",
        action="store_true",
        help="Attest that you have reviewed this import and accept it as the baseline.",
    )
    parser.add_argument("--show", action="store_true", help="Print the current baseline.")
    return parser


def _fail(code: str, message: str) -> NoReturn:
    print(json.dumps({"error": code, "message": message}, sort_keys=True), file=sys.stderr)
    sys.exit(1)


def _record_json(record: object, *, already_current: bool | None = None) -> str:
    payload = record.model_dump(mode="json")  # type: ignore[attr-defined]
    payload.pop("attestation", None)
    if already_current is not None:
        payload["already_current"] = already_current
    return json.dumps(payload, sort_keys=True, indent=2)


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        if args.show:
            require_data_mode()
            record = current_baseline()
            print(_record_json(record) if record is not None else json.dumps({"baseline": None}))
            return
        if not args.import_id:
            _fail("missing_import_id", "--import-id is required unless --show is used.")
        result = accept_baseline(
            args.import_id, attested=args.attest_own_network, clock=SystemClock()
        )
    except NetobsError as exc:
        _fail(exc.code, str(exc))
    except Exception:  # noqa: BLE001 -- a fixed message only: never a path, address, or trace
        _fail("internal_error", "The baseline could not be accepted.")
    print(_record_json(result.record, already_current=result.already_current))


if __name__ == "__main__":
    main()
