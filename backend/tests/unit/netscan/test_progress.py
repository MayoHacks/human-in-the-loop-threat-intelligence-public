"""Reading progress from the XML a running scan is writing (ADR-0032 D7): counts, fixed labels."""

from pathlib import Path

from app.netscan.progress import Progress, read_progress

HEAD = '<?xml version="1.0"?><nmaprun scanner="nmap">'


def _write(path: Path, body: str) -> Path:
    path.write_text(HEAD + body, encoding="utf-8")
    return path


def test_a_missing_file_has_no_progress(tmp_path: Path) -> None:
    assert read_progress(tmp_path / "nope.xml") == Progress()


def test_a_file_without_progress_records_still_counts_hosts(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.xml", '<host starttime="1"><status state="up"/></host><host>')
    assert read_progress(path) == Progress(hosts_found=2)


def test_the_last_progress_record_is_the_one_reported(tmp_path: Path) -> None:
    body = (
        '<taskprogress task="Ping Scan" time="1" percent="100.00"/>'
        '<taskprogress task="SYN Stealth Scan" time="2" percent="42.50" remaining="30" etc="9"/>'
    )
    progress = read_progress(_write(tmp_path / "b.xml", body))
    assert progress.task == "scanning_ports"
    assert progress.task_percent == 42.5
    assert progress.remaining_seconds == 30


def test_each_known_task_has_a_fixed_label(tmp_path: Path) -> None:
    labels = {
        "Ping Scan": "discovering_hosts",
        "ARP Ping Scan": "discovering_hosts",
        "Parallel DNS resolution of 14 hosts.": "resolving_names",
        "Connect Scan": "scanning_ports",
        "Service scan": "detecting_services",
        "Traceroute": "tracing_routes",
    }
    for task, label in labels.items():
        path = _write(tmp_path / "c.xml", f'<taskprogress task="{task}" time="1" percent="5"/>')
        assert read_progress(path).task == label


def test_an_unknown_task_name_is_never_passed_through(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "d.xml", '<taskprogress task="router.example secret" time="1" percent="5"/>'
    )
    progress = read_progress(path)
    assert progress.task is None
    assert progress.task_percent == 5.0


def test_the_percentage_is_clamped_and_garbage_is_ignored(tmp_path: Path) -> None:
    over = _write(tmp_path / "e.xml", '<taskprogress task="Ping Scan" percent="100"/>')
    assert read_progress(over).task_percent == 100.0
    bad = _write(tmp_path / "f.xml", '<taskprogress task="Ping Scan" percent="abc"/>')
    assert read_progress(bad).task_percent is None


def test_a_huge_file_is_read_only_at_the_tail_and_hosts_are_not_counted(tmp_path: Path) -> None:
    path = tmp_path / "g.xml"
    path.write_bytes(
        HEAD.encode() + b"<host>" * 1_500_000 + b'<taskprogress task="Traceroute" percent="9"/>'
    )
    progress = read_progress(path)
    assert progress.hosts_found is None
    assert progress.task == "tracing_routes"
    assert progress.task_percent == 9.0
