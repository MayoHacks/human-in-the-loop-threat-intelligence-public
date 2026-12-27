"""A fake Nmap for the scan-runner and scan-route tests.

The fake is a small Python script run by the test interpreter, so no real Nmap is ever started and
nothing is ever sent to any network. It understands ``--version``, ``--iflist`` and ``-oX <file>``
(the only arguments the runner passes that matter to it) and behaves as its mode says. All
addresses used by the tests are documentation ranges or the invented private range 10.99.0.0/16.
"""

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "netobs" / "synthetic_nmap.xml"

LISTING = """\
************************INTERFACES************************
DEV   (SHORT)  IP/MASK            TYPE       UP MTU   MAC
lo    (lo)     127.0.0.1/8        loopback   up 65536
eth0  (Wi Fi) 10.99.5.7/24       ethernet   up 1500  02:00:00:00:00:01
eth1  (VPN)    192.0.2.9/24       ethernet   up 1500
eth2  (Down)   10.99.8.2/24       ethernet   down 1500
**************************ROUTES**************************
DST/MASK      DEV  METRIC GATEWAY
10.99.5.0/24  eth0 0
"""

_SCRIPT = """
import shutil, subprocess, sys, time

MODE = {mode!r}
VERSION = {version!r}
FIXTURE = {fixture!r}
LISTING = {listing!r}
args = sys.argv[1:]

if "--version" in args:
    print("Nmap version " + VERSION + " ( https://nmap.org )")
    sys.exit(0)
if "--iflist" in args:
    print(LISTING)
    sys.exit(0)

out = args[args.index("-oX") + 1]
if MODE == "ok":
    shutil.copyfile(FIXTURE, out)
    sys.exit(0)
if MODE == "slow":
    time.sleep(1.0)
    shutil.copyfile(FIXTURE, out)
    sys.exit(0)
if MODE == "fail":
    sys.exit(3)
if MODE == "noxml":
    sys.exit(0)
if MODE == "garbage":
    with open(out, "w", encoding="utf-8") as handle:
        handle.write("<nmaprun")
    sys.exit(0)
if MODE == "hang":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with open(out + ".child", "w", encoding="utf-8") as handle:
        handle.write(str(child.pid))
    with open(out, "w", encoding="utf-8") as handle:
        handle.write(
            '<?xml version="1.0"?><nmaprun><host><status state="up"/></host>'
            '<taskprogress task="SYN Stealth Scan" time="1" percent="42.5" remaining="30" etc="2"/>'
        )
    time.sleep(600)
sys.exit(0)
"""


def write_fake_nmap(
    directory: Path, name: str, mode: str = "ok", version: str = "7.94"
) -> tuple[str, ...]:
    """Writes a fake Nmap script into ``directory`` and returns the program: the test interpreter
    plus the script, usable wherever the runner expects an Nmap program."""
    script = directory / name
    script.write_text(
        _SCRIPT.format(mode=mode, version=version, fixture=str(FIXTURE), listing=LISTING),
        encoding="utf-8",
    )
    return (sys.executable, str(script))


def wait_for(predicate: Callable[[], bool], timeout: float = 15.0) -> bool:
    """Polls ``predicate`` until it is true or ``timeout`` seconds pass."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def pid_alive(pid: int) -> bool:
    """Whether a process with this id exists (tasklist on Windows, signal 0 elsewhere)."""
    if sys.platform == "win32":
        done = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in done.stdout
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
