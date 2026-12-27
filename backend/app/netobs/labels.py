"""Device names the person controls (ADR-0030 amendment of 2026-11-26, item 4; Phase 19I).

A person can name a device, lock the name so it holds across scans, and unlock it later (a device
that is broken, sold, or given away). A name is the person's own plain text and **never** influences
a device type, a status, a finding, or any rule: nothing under ``app.netobs.assess`` imports this
module (an architecture test asserts it).

**Which device a name belongs to.** The device's usable MAC address when the import has one for it
(universally administered, unicast, on exactly one device in that import: the same rule as
``baseline-deviation-v3``), otherwise its address. Names are kept **per local network**: the
observations directory, the same unit that scopes the accepted baseline. The key never leaves this
module: responses carry the name, its lock state, a sequence number and times, never the MAC or the
address that identifies it.

**Stored as events, never edited.** ``<observations dir>/labels/events.jsonl`` is a log of
actions (set, change, lock, unlock, clear, link, moved). The current name is the state after the
latest event of a device, and the order is the **sequence number** (one counter for the whole file:
1, 2, 3, ...), not the clock. A write carries the sequence number it was based on (the device's
latest, or 0 for a device with no name history), and a stale one is refused, so two browser tabs
cannot silently overwrite each other. Because the counter is shared, linking a name to a hardware
address gives the new identity a number no earlier view can hold, so a tab that read the name before
the link is refused afterwards. Clearing a name does not erase it: the old name stays in the
history. A person who wants everything gone deletes the file by hand; the application never deletes.

**State machine.** ``set`` (a first name, or a change) needs the name unlocked; ``lock`` needs a
name; ``unlock`` needs a locked name and an explicit confirmation, checked inside the file lock;
``clear`` needs an unlocked name; a locked name cannot be changed or cleared (``LabelLockedError``).
``link`` moves a name that was set by address onto the device's hardware address (never done
automatically); ``moved`` is the matching event on the old address.

The lock is a guard against accidents, a stale tab and a mistaken click. It is **not** protection
against a person or program with local access: the application has no login.

This module imports only the standard library, ``pydantic``, and ``app.netobs`` modules that read
imports and write nothing else. It is the only module that knows the labels directory; the API
imports it only through the label routes (and the report writer to copy a name into a report).
"""

import contextlib
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.clock import Clock
from app.netobs import filelock, reader
from app.netobs.errors import NetobsError
from app.netobs.importer import get_observations_root
from app.netobs.mac import is_usable_identity, normalize_mac
from app.netobs.records import ImportedObservations
from app.netobs.text_filter import has_hidden_character
from app.schemas.validators import UtcDatetime

__all__ = [
    "MAX_DEVICES_PER_NETWORK",
    "MAX_EVENTS_PER_DEVICE",
    "MAX_NAME_CODE_POINTS",
    "MAX_REQUEST_BYTES",
    "DeviceLabel",
    "LabelAction",
    "LabelHistoryEntry",
    "LabelInvalidError",
    "LabelLimitError",
    "LabelLockedError",
    "LabelMediaTypeError",
    "LabelNotSavedError",
    "LabelSet",
    "LabelStaleError",
    "LabelTooLargeError",
    "apply_action",
    "current_label",
    "list_labels",
]

LABELS_DIR = "labels"
EVENTS_FILE = "events.jsonl"
MAX_NAME_CODE_POINTS = 80
MAX_EVENTS_PER_DEVICE = 200
MAX_DEVICES_PER_NETWORK = 500
MAX_REQUEST_BYTES = 16 * 1024
_MAX_FILE_BYTES = 2 * 1024 * 1024
"""The most the event file may hold. A write that would pass it is refused, so every file the
application writes can be read back."""
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

LabelAction = Literal["set", "lock", "unlock", "clear", "link"]
KeyKind = Literal["hardware_address", "address"]
_EventAction = Literal["set", "change", "lock", "unlock", "clear", "link", "moved"]


class LabelInvalidError(NetobsError):
    code = "label_invalid"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)


class LabelLockedError(NetobsError):
    code = "label_locked"

    def __init__(self) -> None:
        super().__init__("This name is locked. Unlock it first to change or clear it.")


class LabelStaleError(NetobsError):
    """The write was based on an older view. ``current`` is the refreshed view (never a key)."""

    code = "label_stale"

    def __init__(self, current: "DeviceLabel") -> None:
        super().__init__("This name changed since you last looked. Nothing was saved.")
        self.current = current


class LabelLimitError(NetobsError):
    code = "label_limit_reached"

    def __init__(self) -> None:
        super().__init__("This network already has the most names and changes it can hold.")


class LabelTooLargeError(NetobsError):
    code = "label_too_large"

    def __init__(self) -> None:
        super().__init__("The request is larger than a name request can be.")


class LabelMediaTypeError(NetobsError):
    code = "label_unsupported_media_type"

    def __init__(self) -> None:
        super().__init__("A name request must be sent as application/json.")


class LabelNotSavedError(NetobsError):
    code = "label_not_saved"

    def __init__(self) -> None:
        super().__init__("The name could not be saved.")


class _Event(BaseModel):
    """One line of the log. ``name`` is the name the action concerns (for ``clear`` and ``moved``,
    the name that was cleared or moved); ``locked`` is the lock state after the action."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int = Field(ge=1)
    at: UtcDatetime
    key_kind: KeyKind
    key: str = Field(min_length=1, max_length=64)
    action: _EventAction
    name: str | None = Field(default=None, max_length=MAX_NAME_CODE_POINTS)
    locked: bool = False
    from_address: str | None = Field(default=None, min_length=1, max_length=64)
    """Only for ``link``: the address the name was kept under, so its history follows the name to
    the hardware address (and to no other device that later uses that address)."""


class LabelHistoryEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    sequence: int
    action: _EventAction
    name: str | None
    at: UtcDatetime


class DeviceLabel(BaseModel):
    """One device's current name and its history. Never carries the key."""

    model_config = ConfigDict(frozen=True)

    asset_id: str
    name: str | None
    locked: bool
    sequence: int
    set_at: UtcDatetime | None
    locked_at: UtcDatetime | None
    identified_by: KeyKind
    link_available: bool
    history: tuple[LabelHistoryEntry, ...]


class LabelSet(BaseModel):
    model_config = ConfigDict(frozen=True)

    labels: tuple[DeviceLabel, ...]
    unmatched_labels: int
    """Names kept by hardware address that match no device in this import."""


@dataclass(frozen=True)
class _State:
    name: str | None = None
    locked: bool = False
    seq: int = 0
    set_at: datetime | None = None
    locked_at: datetime | None = None
    moved: bool = False
    """The name was linked away to a hardware address: whoever uses this key next starts fresh."""

    @property
    def revision(self) -> int:
        """What a person's view must be based on to write: 0 once the name has moved away."""
        return 0 if self.moved else self.seq


@dataclass(frozen=True)
class _Identity:
    address: str
    mac: str | None
    """The device's usable MAC in this import, or ``None``."""


_Key = tuple[KeyKind, str]


def validate_name(name: str | None) -> str:
    """The NFC form of ``name``, or ``LabelInvalidError``. A name is rejected, never silently
    altered: empty or blank, an edge space, more than 80 code points, or a control, invisible, or
    text-direction character."""
    if name is None or not name.strip():
        raise LabelInvalidError("A name can't be empty.")
    if name != name.strip():
        raise LabelInvalidError("A name can't start or end with a space.")
    if has_hidden_character(name):
        raise LabelInvalidError(
            "A name can't contain control, invisible, or text-direction characters."
        )
    normalized = unicodedata.normalize("NFC", name)
    if len(normalized) > MAX_NAME_CODE_POINTS:
        raise LabelInvalidError(f"A name can be at most {MAX_NAME_CODE_POINTS} characters.")
    return normalized


def _directory(root: Path | None, *, create: bool) -> Path:
    base = root if root is not None else get_observations_root(create=create)
    directory = base / LABELS_DIR
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise LabelNotSavedError
    return directory


def _read_events(directory: Path) -> tuple[_Event, ...]:
    """Every event, in file order. The store is refused whole (fail closed) if anything in it does
    not validate or the sequence numbers are not 1, 2, 3, ... through the whole file."""
    path = directory / EVENTS_FILE
    if not path.exists():
        return ()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_FILE_BYTES:
        raise reader.UnreadableImportError
    try:
        lines = path.read_text("utf-8").splitlines()
        events = tuple(_Event.model_validate_json(line) for line in lines if line.strip())
    except (OSError, ValueError, ValidationError, UnicodeDecodeError) as exc:
        raise reader.UnreadableImportError from exc
    if any(event.seq != index for index, event in enumerate(events, start=1)):
        raise reader.UnreadableImportError
    return events


def _states(events: tuple[_Event, ...]) -> dict[_Key, _State]:
    states: dict[_Key, _State] = {}
    for event in events:
        key = (event.key_kind, event.key)
        before = states.get(key, _State())
        gone = event.action in ("clear", "moved")
        name = None if gone else event.name
        set_at = before.set_at
        if event.action in ("set", "change", "link"):
            set_at = event.at
        elif gone:
            set_at = None
        locked_at = event.at if event.locked and not before.locked else before.locked_at
        if not event.locked:
            locked_at = None
        states[key] = _State(
            name=name,
            locked=event.locked,
            seq=event.seq,
            set_at=set_at,
            locked_at=locked_at,
            moved=event.action == "moved",
        )
    return states


def _usable_macs(imported: ImportedObservations) -> dict[str, str]:
    """asset_id -> MAC, for devices whose MAC is a usable identity and is on only one device (the
    rule of ``baseline-deviation-v3``)."""
    normalized = {a.asset_id: normalize_mac(a.mac_address) for a in imported.assets}
    held_by = Counter(mac for mac in normalized.values() if mac is not None)
    return {
        asset_id: mac
        for asset_id, mac in normalized.items()
        if mac is not None and held_by[mac] == 1 and is_usable_identity(mac)
    }


def _identities(imported: ImportedObservations) -> dict[str, _Identity]:
    macs = _usable_macs(imported)
    return {
        a.asset_id: _Identity(address=a.address, mac=macs.get(a.asset_id)) for a in imported.assets
    }


def _resolve(identity: _Identity, states: dict[_Key, _State]) -> tuple[_Key, bool]:
    """The key a device's name lives under, and whether a name set by address could be linked to
    its hardware address. A device with a usable MAC uses it once the MAC has any history; until
    then an active name set by its address keeps showing (and can be linked)."""
    by_address: _Key = ("address", identity.address)
    if identity.mac is None:
        return by_address, False
    by_mac: _Key = ("hardware_address", identity.mac)
    if by_mac in states:
        return by_mac, False
    if states.get(by_address, _State()).name is not None:
        return by_address, True
    return by_mac, False


def _history(events: tuple[_Event, ...], key: _Key) -> tuple[LabelHistoryEntry, ...]:
    """The steps that belong to this device's name. For an address, only what happened since the
    name last moved away (a different device that reuses the address starts fresh); for a hardware
    address, its own steps plus, for every link into it, the steps of the name's time under the
    address it came from (each link records that address, so no other device inherits them)."""
    own = [e for e in events if (e.key_kind, e.key) == key]
    chosen: dict[int, _Event] = {}
    if key[0] == "address":
        last_moved = max((e.seq for e in own if e.action == "moved"), default=0)
        chosen.update({e.seq: e for e in own if e.seq > last_moved})
    else:
        chosen.update({e.seq: e for e in own})
        for link in (e for e in own if e.action == "link" and e.from_address is not None):
            source = [e for e in events if (e.key_kind, e.key) == ("address", link.from_address)]
            moved = next((e for e in source if e.action == "moved" and e.seq > link.seq), None)
            if moved is None:
                continue
            earlier = max(
                (e.seq for e in source if e.action == "moved" and e.seq < moved.seq), default=0
            )
            chosen.update({e.seq: e for e in source if earlier < e.seq <= moved.seq})
    return tuple(
        LabelHistoryEntry(sequence=e.seq, action=e.action, name=e.name, at=e.at)
        for _, e in sorted(chosen.items())
    )


def _view(
    asset_id: str,
    identity: _Identity,
    events: tuple[_Event, ...],
    states: dict[_Key, _State],
) -> DeviceLabel:
    key, link_available = _resolve(identity, states)
    state = states.get(key, _State())
    return DeviceLabel(
        asset_id=asset_id,
        name=state.name,
        locked=state.locked,
        sequence=state.revision,
        set_at=state.set_at,
        locked_at=state.locked_at,
        identified_by=key[0],
        link_available=link_available,
        history=_history(events, key),
    )


def list_labels(import_id: str, root: Path | None = None) -> LabelSet:
    """The names that apply to the devices of one import (a device with any history, including a
    cleared name), and how many names kept by hardware address match no device in it."""
    imported = reader.load_import(import_id, root)
    directory = _directory(root, create=False)
    events = _read_events(directory)
    states = _states(events)
    identities = _identities(imported)
    labels: list[DeviceLabel] = []
    for asset in sorted(imported.assets, key=lambda a: a.asset_id):
        view = _view(asset.asset_id, identities[asset.asset_id], events, states)
        if view.history:
            labels.append(view)
    present = {identity.mac for identity in identities.values() if identity.mac is not None}
    unmatched = sum(
        1
        for (kind, key), state in states.items()
        if kind == "hardware_address" and state.name is not None and key not in present
    )
    return LabelSet(labels=tuple(labels), unmatched_labels=unmatched)


def current_label(import_id: str, asset_id: str, root: Path | None = None) -> DeviceLabel | None:
    """The device's name, or ``None`` when it has none. Used by the report writer, which copies the
    name from here and never takes it from a browser."""
    imported = reader.load_import(import_id, root)
    identities = _identities(imported)
    identity = identities.get(asset_id)
    if identity is None:
        return None
    events = _read_events(_directory(root, create=False))
    view = _view(asset_id, identity, events, _states(events))
    return view if view.name is not None else None


def _serialize(events: tuple[_Event, ...]) -> str:
    return "".join(event.model_dump_json() + "\n" for event in events)


def _write(directory: Path, events: tuple[_Event, ...]) -> None:
    text = _serialize(events)
    if len(text.encode("utf-8")) > _MAX_FILE_BYTES:
        raise LabelLimitError
    temporary = directory / ".events.tmp"
    try:
        temporary.write_text(text, encoding="utf-8")
        with contextlib.suppress(OSError):  # not every file system has these permissions
            os.chmod(temporary, 0o600)
        os.replace(temporary, directory / EVENTS_FILE)
    except OSError as exc:
        raise LabelNotSavedError from exc


def apply_action(
    import_id: str,
    asset_id: str,
    action: LabelAction,
    *,
    name: str | None,
    based_on: int,
    confirm_unlock: bool,
    clock: Clock,
    root: Path | None = None,
) -> DeviceLabel:
    """Applies one action to one device's name and returns its new view. ``based_on`` is the
    sequence number the person last saw (0 for a device with no history); a different number is
    refused with the current view. Raises ``LabelInvalidError`` for a bad name or a step the state
    does not allow, ``LabelLockedError`` for a change to a locked name, and ``LabelLimitError``."""
    if _SHA256.match(import_id) is None:
        raise reader.ImportNotFoundError
    clean = validate_name(name) if action == "set" else None
    if action != "set" and name is not None:
        raise LabelInvalidError("Only setting a name takes a name.")
    imported = reader.load_import(import_id, root)
    identity = _identities(imported).get(asset_id)
    if identity is None:
        raise LabelInvalidError("That device is not in this import.")

    directory = _directory(root, create=True)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(directory / ".lock"):
            events = _read_events(directory)
            states = _states(events)
            key, link_available = _resolve(identity, states)
            state = states.get(key, _State())
            if based_on != state.revision:
                raise LabelStaleError(_view(asset_id, identity, events, states))
            new = _next_events(
                action, clean, key, state, link_available, identity, confirm_unlock, clock,
                len(events) + 1,
            )  # fmt: skip
            updated = events + new
            if (
                len({(e.key_kind, e.key) for e in updated}) > MAX_DEVICES_PER_NETWORK
                or max(Counter((e.key_kind, e.key) for e in updated).values())
                > MAX_EVENTS_PER_DEVICE
            ):
                raise LabelLimitError
            _write(directory, updated)
            return _view(asset_id, identity, updated, _states(updated))
    except OSError as exc:
        raise LabelNotSavedError from exc


def _event(
    clock: Clock,
    key: _Key,
    state: _State,
    action: _EventAction,
    name: str | None,
    *,
    seq: int,
    locked: bool,
    from_address: str | None = None,
) -> _Event:
    return _Event(
        seq=seq,
        at=clock.now(),
        key_kind=key[0],
        key=key[1],
        action=action,
        name=name,
        locked=locked,
        from_address=from_address,
    )


def _next_events(
    action: LabelAction,
    name: str | None,
    key: _Key,
    state: _State,
    link_available: bool,
    identity: _Identity,
    confirm_unlock: bool,
    clock: Clock,
    seq: int,
) -> tuple[_Event, ...]:
    """The events one action adds, numbered from ``seq`` (the next free sequence number)."""
    if action == "set":
        if state.locked:
            raise LabelLockedError
        assert name is not None
        verb: _EventAction = "set" if state.name is None else "change"
        return (_event(clock, key, state, verb, name, seq=seq, locked=False),)
    if action == "lock":
        if state.name is None:
            raise LabelInvalidError("There is no name to lock.")
        if state.locked:
            raise LabelInvalidError("This name is already locked.")
        return (_event(clock, key, state, "lock", state.name, seq=seq, locked=True),)
    if action == "unlock":
        if not state.locked:
            raise LabelInvalidError("This name isn't locked.")
        if not confirm_unlock:
            raise LabelInvalidError("Unlocking needs your confirmation.")
        return (_event(clock, key, state, "unlock", state.name, seq=seq, locked=False),)
    if action == "clear":
        if state.locked:
            raise LabelLockedError
        if state.name is None:
            raise LabelInvalidError("There is no name to clear.")
        return (_event(clock, key, state, "clear", state.name, seq=seq, locked=False),)
    # link
    if not link_available or identity.mac is None or state.name is None:
        raise LabelInvalidError("There is no name to link to this device's hardware address.")
    target: _Key = ("hardware_address", identity.mac)
    return (
        _event(
            clock,
            target,
            _State(),
            "link",
            state.name,
            seq=seq,
            locked=state.locked,
            from_address=key[1],
        ),
        _event(clock, key, state, "moved", state.name, seq=seq + 1, locked=False),
    )
