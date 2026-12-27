"""Shared fixtures for the scan-runner tests. The fake Nmap itself lives in ``tests.netscan_fakes``
so the scan-route tests can use it too; nothing here ever starts a real Nmap."""

from collections.abc import Callable
from pathlib import Path

import pytest

from tests.netscan_fakes import FIXTURE, LISTING, pid_alive, wait_for, write_fake_nmap

__all__ = ["FIXTURE", "LISTING", "fake_nmap", "pid_alive", "wait_for"]


@pytest.fixture
def fake_nmap(tmp_path: Path) -> Callable[..., tuple[str, ...]]:
    """Returns a factory ``(mode, version) -> program`` where ``program`` is the interpreter plus a
    generated script, usable wherever the runner expects an Nmap program."""
    counter = [0]

    def make(mode: str = "ok", version: str = "7.94") -> tuple[str, ...]:
        counter[0] += 1
        return write_fake_nmap(tmp_path, f"fake_nmap_{counter[0]}.py", mode, version)

    return make
