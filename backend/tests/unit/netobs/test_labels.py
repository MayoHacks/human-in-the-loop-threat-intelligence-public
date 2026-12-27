"""Device names the person controls (Phase 19I; ADR-0030 amendment of 2026-11-26, item 4).

Imports come from the real CSV importer in a temporary directory. Addresses are in a documentation
range, host names end in ``.example``, MACs are in the documentation range (RFC 9542) or locally
administered, and every name is invented. Nothing here is real network data.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.clock import FixedClock
from app.netobs import labels, reader
from app.netobs.importer import import_asset_list_file

_START = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
A, B, C = "192.0.2.10", "192.0.2.20", "192.0.2.30"
MAC_A, MAC_B = "00:00:5E:00:53:0A", "00:00:5E:00:53:0B"
PRIVATE_MAC = "02:00:00:00:00:30"


@pytest.fixture(autouse=True)
def _passive_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETWORK_DISCOVERY_MODE", "passive")


def _clock(minutes: int = 0) -> FixedClock:
    return FixedClock(_START + timedelta(minutes=minutes))


def _import(
    out: Path, rows: list[tuple[str, str]], *, keep_mac: bool = True, tag: str = "host"
) -> tuple[str, dict[str, str]]:
    """Imports ``rows`` of (address, mac) and returns the import id and asset ids by address."""
    lines = ["address,hostname,mac"] + [
        f"{address},{tag}-{index}.example,{mac}" for index, (address, mac) in enumerate(rows)
    ]
    source = out.parent / f"assets-{abs(hash((tuple(rows), tag)))}-{int(keep_mac)}.csv"
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sha = import_asset_list_file(
        source, attested=True, clock=_clock(), output_root=out, keep_mac=keep_mac
    ).manifest.source_sha256
    imported = reader.load_import(sha, out)
    return sha, {a.address: a.asset_id for a in imported.assets}


def _do(
    out: Path,
    sha: str,
    asset: str,
    action: labels.LabelAction,
    *,
    name: str | None = None,
    based_on: int = 0,
    confirm: bool = False,
    minute: int = 0,
) -> labels.DeviceLabel:
    return labels.apply_action(
        sha,
        asset,
        action,
        name=name,
        based_on=based_on,
        confirm_unlock=confirm,
        clock=_clock(minute),
        root=out,
    )


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "observations"


def test_a_name_can_be_set_changed_and_cleared_and_the_history_keeps_every_step(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])

    first = _do(out, sha, ids[A], "set", name="Hallway printer")
    changed = _do(out, sha, ids[A], "set", name="Spare printer", based_on=1, minute=1)
    cleared = _do(out, sha, ids[A], "clear", based_on=2, minute=2)
    again = _do(out, sha, ids[A], "set", name="Hallway printer", based_on=3, minute=3)

    assert (first.name, first.sequence, first.identified_by) == (
        "Hallway printer",
        1,
        "hardware_address",
    )
    assert (changed.name, changed.sequence) == ("Spare printer", 2)
    assert (cleared.name, cleared.sequence, cleared.set_at) == (None, 3, None)
    assert [(e.sequence, e.action, e.name) for e in again.history] == [
        (1, "set", "Hallway printer"),
        (2, "change", "Spare printer"),
        (3, "clear", "Spare printer"),  # clearing keeps the old name in the history
        (4, "set", "Hallway printer"),
    ]


def test_a_locked_name_cannot_be_changed_or_cleared_until_it_is_unlocked_with_confirmation(
    out: Path,
) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    _do(out, sha, ids[A], "set", name="Hallway printer")
    locked = _do(out, sha, ids[A], "lock", based_on=1, minute=1)

    assert locked.locked and locked.locked_at == _clock(1).now()
    with pytest.raises(labels.LabelLockedError):
        _do(out, sha, ids[A], "set", name="Other", based_on=2)
    with pytest.raises(labels.LabelLockedError):
        _do(out, sha, ids[A], "clear", based_on=2)
    with pytest.raises(labels.LabelInvalidError, match="confirmation"):
        _do(out, sha, ids[A], "unlock", based_on=2)

    unlocked = _do(out, sha, ids[A], "unlock", based_on=2, confirm=True, minute=2)
    changed = _do(out, sha, ids[A], "set", name="Other", based_on=3, minute=3)

    assert not unlocked.locked and unlocked.locked_at is None
    assert (changed.name, changed.locked) == ("Other", False)


@pytest.mark.parametrize(
    ("action", "message"),
    [
        ("lock", "no name to lock"),
        ("unlock", "isn't locked"),
        ("clear", "no name to clear"),
        ("link", "no name to link"),
    ],
)
def test_actions_that_the_state_does_not_allow_are_refused(
    out: Path, action: labels.LabelAction, message: str
) -> None:
    sha, ids = _import(out, [(A, MAC_A)])

    with pytest.raises(labels.LabelInvalidError, match=message):
        _do(out, sha, ids[A], action, confirm=True)


def test_locking_twice_and_naming_with_another_action_are_refused(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    _do(out, sha, ids[A], "set", name="Hallway printer")
    _do(out, sha, ids[A], "lock", based_on=1)

    with pytest.raises(labels.LabelInvalidError, match="already locked"):
        _do(out, sha, ids[A], "lock", based_on=2)
    with pytest.raises(labels.LabelInvalidError, match="Only setting"):
        _do(out, sha, ids[A], "clear", name="x", based_on=2)


def test_a_stale_write_is_refused_with_the_current_view_and_changes_nothing(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    _do(out, sha, ids[A], "set", name="Hallway printer")
    _do(out, sha, ids[A], "lock", based_on=1)
    before = (out / "labels" / "events.jsonl").read_bytes()

    with pytest.raises(labels.LabelStaleError) as stale:
        _do(out, sha, ids[A], "set", name="Other", based_on=1)

    assert (stale.value.current.name, stale.value.current.locked) == ("Hallway printer", True)
    assert stale.value.current.sequence == 2
    assert (out / "labels" / "events.jsonl").read_bytes() == before


def test_order_is_the_sequence_number_not_the_clock(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    _do(out, sha, ids[A], "set", name="First", minute=10)

    later = _do(out, sha, ids[A], "set", name="Second", based_on=1, minute=0)  # the clock went back

    assert (later.name, later.sequence) == ("Second", 2)


@pytest.mark.parametrize(
    ("name", "message"),
    [
        (None, "empty"),
        ("", "empty"),
        ("   ", "empty"),
        (" Hallway", "start or end"),
        ("Hallway ", "start or end"),
        ("x" * 81, "at most 80"),
        ("\U0001f5a8" * 81, "at most 80"),  # code points, not UTF-16 units
        ("Hall\u0000way", "control"),
        ("Hall\tway", "control"),
        ("Hall\nway", "control"),
        ("Hall\u200bway", "invisible"),  # zero-width space
        ("\ufeffHallway", "invisible"),  # byte-order mark
        ("Hall\u202eway", "text-direction"),  # right-to-left override
        ("Hall\u2066way", "text-direction"),  # isolate
        ("Hall\u034fway", "invisible"),  # combining grapheme joiner
        ("Hall\u2028way", "control"),  # line separator
    ],
)
def test_a_bad_name_is_rejected_and_never_altered(
    out: Path, name: str | None, message: str
) -> None:
    sha, ids = _import(out, [(A, MAC_A)])

    with pytest.raises(labels.LabelInvalidError):
        _do(out, sha, ids[A], "set", name=name)

    assert not (out / "labels" / "events.jsonl").exists()
    del message


def test_eighty_code_points_are_allowed_and_names_are_normalized_to_nfc(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A), (B, MAC_B)])

    longest = _do(out, sha, ids[A], "set", name="\U0001f5a8" * 80)
    composed = _do(out, sha, ids[B], "set", name="Cafe\u0301 printer")

    assert longest.name == "\U0001f5a8" * 80
    assert composed.name == "Caf\u00e9 printer"


def test_a_usable_mac_names_the_device_and_follows_it_to_a_new_address(out: Path) -> None:
    sha1, ids1 = _import(out, [(A, MAC_A)])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")
    sha2, ids2 = _import(out, [(B, MAC_A)])  # the router gave it a new address

    shown = labels.list_labels(sha2, out)

    assert [(v.asset_id, v.name, v.identified_by) for v in shown.labels] == [
        (ids2[B], "Hallway printer", "hardware_address")
    ]


@pytest.mark.parametrize(
    "rows",
    [
        [(A, PRIVATE_MAC)],  # locally administered: it can change per network
        [(A, "")],  # no MAC at all
        [(A, MAC_A), (B, MAC_A)],  # the same MAC on two devices
    ],
)
def test_a_device_without_a_usable_mac_is_named_by_its_address(
    out: Path, rows: list[tuple[str, str]]
) -> None:
    sha, ids = _import(out, rows)

    view = _do(out, sha, ids[A], "set", name="Spare camera")
    sha2, ids2 = _import(out, [(C, rows[0][1])])

    assert view.identified_by == "address"
    assert labels.list_labels(sha2, out).labels == ()  # a different address: the name stays behind
    assert ids2[C] not in {v.asset_id for v in labels.list_labels(sha, out).labels} - {ids[A]}


def test_a_name_set_by_address_is_offered_a_link_and_the_link_carries_the_lock(
    out: Path,
) -> None:
    sha1, ids1 = _import(out, [(A, "")])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")
    _do(out, sha1, ids1[A], "lock", based_on=1)
    sha2, ids2 = _import(out, [(A, MAC_A)])  # the same address, now with a usable MAC

    offered = labels.list_labels(sha2, out).labels[0]
    assert (offered.name, offered.identified_by, offered.link_available) == (
        "Hallway printer",
        "address",
        True,
    )
    linked = _do(out, sha2, ids2[A], "link", based_on=offered.sequence, minute=5)

    assert (linked.name, linked.locked, linked.identified_by) == (
        "Hallway printer",
        True,
        "hardware_address",
    )
    assert not linked.link_available
    assert [e.action for e in linked.history] == ["set", "lock", "link", "moved"]
    sha3, ids3 = _import(out, [(B, MAC_A)])  # and now it follows the device to a new address
    assert labels.list_labels(sha3, out).labels[0].name == "Hallway printer"
    assert labels.list_labels(sha3, out).labels[0].asset_id == ids3[B]


def test_a_name_is_never_moved_to_a_hardware_address_automatically(out: Path) -> None:
    sha1, ids1 = _import(out, [(A, "")])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")
    sha2, ids2 = _import(out, [(A, MAC_A)])

    renamed = _do(out, sha2, ids2[A], "set", name="Renamed", based_on=1)

    assert renamed.identified_by == "address"  # still by address until the person links it
    assert labels.list_labels(sha1, out).labels[0].name == "Renamed"


def test_importing_without_macs_leaves_hardware_names_unmatched_but_saved(out: Path) -> None:
    sha1, ids1 = _import(out, [(A, MAC_A), (B, MAC_B)])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")
    sha2, _ = _import(out, [(A, MAC_A), (B, MAC_B)], keep_mac=False, tag="later")

    shown = labels.list_labels(sha2, out)

    assert shown.labels == ()
    assert shown.unmatched_labels == 1
    assert labels.list_labels(sha1, out).unmatched_labels == 0


def test_a_view_carries_neither_the_mac_nor_the_address(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    _do(out, sha, ids[A], "set", name="Hallway printer")

    shown = labels.list_labels(sha, out)
    text = shown.model_dump_json()

    assert MAC_A not in text and MAC_A.lower() not in text and A not in text
    assert (out / "labels" / "events.jsonl").read_text("utf-8").count(MAC_A) == 1  # the one carrier


def test_current_label_is_the_name_or_none(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A), (B, MAC_B)])
    assert labels.current_label(sha, ids[A], out) is None
    _do(out, sha, ids[A], "set", name="Hallway printer")
    _do(out, sha, ids[B], "set", name="Spare camera")
    _do(out, sha, ids[B], "clear", based_on=2)  # the sequence counts the whole file

    current = labels.current_label(sha, ids[A], out)

    assert current is not None and current.name == "Hallway printer"
    assert labels.current_label(sha, ids[B], out) is None
    assert labels.current_label(sha, "not-an-asset", out) is None


def test_unknown_import_and_unknown_device_are_refused(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])

    with pytest.raises(reader.ImportNotFoundError):
        _do(out, "f" * 64, ids[A], "set", name="x")
    with pytest.raises(reader.ImportNotFoundError):
        _do(out, "not-a-hash", ids[A], "set", name="x")
    with pytest.raises(labels.LabelInvalidError, match="not in this import"):
        _do(out, sha, "nobody", "set", name="x")


def test_the_limits_are_enforced_and_refuse_without_writing(
    out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _import(out, [(A, MAC_A), (B, MAC_B)])
    monkeypatch.setattr(labels, "MAX_EVENTS_PER_DEVICE", 2)
    monkeypatch.setattr(labels, "MAX_DEVICES_PER_NETWORK", 1)
    _do(out, sha, ids[A], "set", name="One")
    _do(out, sha, ids[A], "set", name="Two", based_on=1)
    before = (out / "labels" / "events.jsonl").read_bytes()

    with pytest.raises(labels.LabelLimitError):
        _do(out, sha, ids[A], "set", name="Three", based_on=2)  # a third event for one device
    with pytest.raises(labels.LabelLimitError):
        _do(out, sha, ids[B], "set", name="Other")  # a second device on a one-device network

    assert (out / "labels" / "events.jsonl").read_bytes() == before


def test_a_write_that_would_pass_the_file_size_limit_is_refused(
    out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    monkeypatch.setattr(labels, "_MAX_FILE_BYTES", 100)

    with pytest.raises(labels.LabelLimitError):
        _do(out, sha, ids[A], "set", name="Hallway printer")

    assert not (out / "labels" / "events.jsonl").exists()


@pytest.mark.parametrize(
    "content",
    [
        "not json\n",
        '{"seq":2,"at":"2027-01-01T12:00:00Z","key_kind":"address","key":"192.0.2.10",'
        '"action":"set","name":"x","locked":false}\n',  # the first event of a device is not 1
        '{"seq":1,"at":"2027-01-01T12:00:00Z","key_kind":"address","key":"192.0.2.10",'
        '"action":"set","name":"x","locked":false,"extra":1}\n',  # an unknown field
    ],
)
def test_a_damaged_store_is_refused_whole_with_fixed_text(out: Path, content: str) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    (out / "labels").mkdir()
    (out / "labels" / "events.jsonl").write_text(content, encoding="utf-8")

    for call in (
        lambda: labels.list_labels(sha, out),
        lambda: _do(out, sha, ids[A], "set", name="x"),
    ):
        with pytest.raises(reader.UnreadableImportError) as error:
            call()
        assert "192.0.2" not in str(error.value) and "x" not in str(error.value).split()


def test_a_symlinked_labels_directory_is_refused(out: Path, tmp_path: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    try:
        (out / "labels").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("this system cannot create symbolic links")

    with pytest.raises(labels.LabelNotSavedError):
        _do(out, sha, ids[A], "set", name="x")
    assert list(elsewhere.iterdir()) == []


def test_two_tabs_acting_at_once_cannot_both_win(out: Path) -> None:
    sha, ids = _import(out, [(A, MAC_A)])
    barrier = threading.Barrier(8)

    def attempt(index: int) -> str:
        barrier.wait()
        try:
            _do(out, sha, ids[A], "set", name=f"Name {index}", based_on=0, minute=index)
        except labels.LabelStaleError:
            return "stale"
        return "saved"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))

    assert results.count("saved") == 1 and results.count("stale") == 7
    assert labels.list_labels(sha, out).labels[0].sequence == 1


def test_devices_named_at_the_same_time_are_all_kept(out: Path) -> None:
    rows = [(f"192.0.2.{n}", f"00:00:5E:00:53:{n:02X}") for n in range(40, 48)]
    sha, ids = _import(out, rows)
    barrier = threading.Barrier(len(rows))

    def name_one(address: str) -> None:
        barrier.wait()
        _do(out, sha, ids[address], "set", name=f"Device {address}")

    with ThreadPoolExecutor(max_workers=len(rows)) as pool:
        list(pool.map(name_one, [address for address, _ in rows]))

    shown = labels.list_labels(sha, out)
    assert sorted(v.name or "" for v in shown.labels) == sorted(f"Device {a}" for a, _ in rows)


def test_a_tab_that_read_the_name_before_it_was_linked_is_refused_afterwards(out: Path) -> None:
    """Codex review of 0d9082d, finding 1: a link must not hand the hardware address a sequence
    number that an earlier view of the address-keyed name could still match."""
    sha1, ids1 = _import(out, [(A, "")])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")  # a tab reads: sequence 1
    sha2, ids2 = _import(out, [(A, MAC_A)])
    _do(out, sha2, ids2[A], "link", based_on=1)

    with pytest.raises(labels.LabelStaleError) as stale:
        _do(out, sha2, ids2[A], "set", name="From the old tab", based_on=1)
    with pytest.raises(labels.LabelStaleError):
        _do(out, sha2, ids2[A], "clear", based_on=1)

    assert stale.value.current.name == "Hallway printer"
    assert stale.value.current.sequence > 1
    fresh = _do(out, sha2, ids2[A], "set", name="Renamed", based_on=stale.value.current.sequence)
    assert fresh.name == "Renamed"


def test_linked_history_follows_the_hardware_address_not_the_old_address(out: Path) -> None:
    """Codex review of 0d9082d, finding 2: after a link, the history goes with the device when it
    gets a new address, and a different device that uses the old address starts fresh."""
    sha1, ids1 = _import(out, [(A, "")])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")
    sha2, ids2 = _import(out, [(A, MAC_A)])
    _do(out, sha2, ids2[A], "link", based_on=1)

    moved_on, ids3 = _import(out, [(B, MAC_A), (A, MAC_B)])  # the printer moved; a camera took A
    shown = {v.asset_id: v for v in labels.list_labels(moved_on, out).labels}

    printer = shown[ids3[B]]
    assert (printer.name, printer.identified_by) == ("Hallway printer", "hardware_address")
    assert [e.action for e in printer.history] == ["set", "link", "moved"]
    assert ids3[A] not in shown  # nothing was said about the camera, so it has no entry
    camera = labels.current_label(moved_on, ids3[A], out)
    assert camera is None
    named = _do(out, moved_on, ids3[A], "set", name="Spare camera")  # a brand new start
    assert (named.name, named.identified_by) == ("Spare camera", "hardware_address")
    assert [e.action for e in named.history] == ["set"]


def test_a_different_device_at_a_moved_address_starts_from_zero(out: Path) -> None:
    sha1, ids1 = _import(out, [(A, "")])
    _do(out, sha1, ids1[A], "set", name="Hallway printer")
    sha2, ids2 = _import(out, [(A, MAC_A)])
    _do(out, sha2, ids2[A], "link", based_on=1)
    sha3, ids3 = _import(out, [(A, PRIVATE_MAC)])  # the address now belongs to another device

    assert labels.list_labels(sha3, out).labels == ()
    named = _do(out, sha3, ids3[A], "set", name="Spare camera", based_on=0)

    assert (named.name, named.identified_by, named.sequence) == ("Spare camera", "address", 4)
    assert [e.name for e in named.history] == ["Spare camera"]
