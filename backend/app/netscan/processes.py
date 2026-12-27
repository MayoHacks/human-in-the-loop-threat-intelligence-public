"""Starting and stopping the one external program, safely.

The only module that imports ``subprocess``. Every program is started from an argument list with
no shell, with no standard input, and with standard output and error discarded: Nmap's console text
is scan content and is never read, logged, or kept (ADR-0032 D6). The scan's result travels only
through the XML file the server asked Nmap to write. A started scan runs in its own process group
so that its whole tree can be stopped (Windows: ``taskkill /T``; elsewhere: the process group).
"""

import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

Process = subprocess.Popen[bytes]
"""A started program; other modules use this name so that only this one imports ``subprocess``."""

_CAPTURE_LIMIT_BYTES = 256 * 1024
_CAPTURE_TIMEOUT_SECONDS = 20


def capture(program: Sequence[str], arguments: Sequence[str]) -> tuple[int, str] | None:
    """Runs a short, local, informational command (``--version``, ``--iflist``) and returns its
    exit code and at most 256 KiB of text, or ``None`` if it could not be run or timed out.

    Only for commands that send nothing and whose output is this machine's own information; it is
    never used for a scan."""
    command = [*program, *arguments]
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_CAPTURE_TIMEOUT_SECONDS,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = completed.stdout[:_CAPTURE_LIMIT_BYTES].decode("utf-8", errors="replace")
    return completed.returncode, text


def spawn(program: Sequence[str], arguments: Sequence[str]) -> subprocess.Popen[bytes]:
    """Starts ``program`` with ``arguments``: no shell, no input, output discarded, in its own
    process group. Raises ``OSError`` if it cannot be started."""
    command = [*program, *arguments]
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        return subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=flags,
        )
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        shell=False,
        start_new_session=True,
    )


def _taskkill() -> str | None:
    root = os.environ.get("SYSTEMROOT")
    if not root:
        return None
    candidate = Path(root) / "System32" / "taskkill.exe"
    return str(candidate) if candidate.is_file() else None


def stop_tree(process: subprocess.Popen[bytes]) -> bool:
    """Stops ``process`` and everything it started, then waits for it. Returns whether the process
    is gone. Safe to call twice and on a process that has already exited."""
    if process.poll() is not None:
        return True
    if sys.platform == "win32":
        killer = _taskkill()
        if killer is not None:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    [killer, "/PID", str(process.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=_CAPTURE_TIMEOUT_SECONDS,
                    check=False,
                    shell=False,
                )
    else:
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    with contextlib.suppress(OSError):
        process.kill()
    with contextlib.suppress(subprocess.SubprocessError):
        process.wait(timeout=_CAPTURE_TIMEOUT_SECONDS)
    return process.poll() is not None
