"""The baseline-deviation rule (``baseline-deviation-v3``; ADR-0030 D6 "Suspicious" and the MAC
amendment of 2026-11-26).

A pure comparison of two parsed imports. A host is recognized across the two scans by its address,
as in ``-v2``, except where both scans recorded the same **usable** MAC for it: then it is the same
host even if its address changed, and the address change is information, never a status. A MAC is
usable only if it is universally administered, unicast and not a placeholder (``app.netobs.mac``),
and only if it identifies exactly one host in that import. Anything else falls back to the address,
so a baseline or a scan without MACs behaves exactly as ``-v2`` did.

The cases, in the order they are decided:

* **Same usable MAC in both scans (a unique host in each).** The same host. If the address
  differs, the match is kept only when the old address is not held by another host in the current
  scan, and the new address was not an *unknown* host in the baseline (one with no usable MAC, so
  it cannot be told apart); otherwise it is ambiguous and both hosts fall back to the address. A
  baseline host at the new address that had a *different usable MAC* is a known device that is
  gone now, so it does not make the move ambiguous: the device moved onto its old address.
* **Same address, a different usable MAC in each scan.** A different host (the address was
  reassigned): the current one is a new host and the old one is only "present in the baseline,
  absent now".
* **Otherwise, the address decides.** In the baseline: the same host. Not in the baseline: new.

A host's services are identified by (protocol, port), counting only ``open`` ones; a service's
identity for change detection is its (product, version), compared only where both scans identified
it: a value that one scan did not record is "not comparable", never a difference (a service that
went from ``tcpwrapped`` to a named product between two scans was identified better, not changed).
For each host in the current import this reports a new host, a new open port, and a changed version,
and, as information only, the addresses present in the baseline and absent now.

**Limit, stated plainly:** a device that copies a known MAC can look like the same host at a new
address while the original is offline. This rule is decision support, not a security control.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from app.netobs.assess.records import Finding
from app.netobs.mac import is_usable_identity, normalize_mac
from app.netobs.records import ImportedObservations

DEVIATION_RULE_VERSION = "baseline-deviation-v3"

type ServiceKey = tuple[str, int]
type ServiceIdentity = tuple[str | None, str | None]


@dataclass(frozen=True)
class AssetDeviation:
    address: str
    in_baseline: bool
    new_open_ports: tuple[ServiceKey, ...] = ()
    changed_versions: tuple[ServiceKey, ...] = ()
    previous_address: str | None = None
    """Set only when the host was recognized by its hardware address at a different address than
    in the baseline. It is the old address, never the MAC."""

    @property
    def deviates(self) -> bool:
        return (not self.in_baseline) or bool(self.new_open_ports) or bool(self.changed_versions)


@dataclass(frozen=True)
class BaselineComparison:
    by_address: dict[str, AssetDeviation]
    missing_addresses: tuple[str, ...]
    """In the baseline, absent from the current import: information, never a status."""

    @property
    def hosts_recognized_by_hardware_address(self) -> int:
        """Hosts whose address changed but that were recognized by their hardware address."""
        return sum(1 for item in self.by_address.values() if item.previous_address is not None)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _identity_changed(old: ServiceIdentity, new: ServiceIdentity) -> bool:
    """True only when a component both scans recorded differs; an unrecorded one is not a change."""
    return any(
        before is not None and after is not None and before != after
        for before, after in zip(old, new, strict=True)
    )


def _open_services(imported: ImportedObservations) -> dict[str, dict[ServiceKey, ServiceIdentity]]:
    address_of = {asset.asset_id: asset.address for asset in imported.assets}
    result: dict[str, dict[ServiceKey, ServiceIdentity]] = {a: {} for a in address_of.values()}
    for service in imported.services:
        address = address_of.get(service.asset_id)
        if address is None or service.state != "open":
            continue
        key = (service.protocol, service.port)
        result[address].setdefault(key, (_clean(service.product), _clean(service.version)))
    return result


def _usable_macs(imported: ImportedObservations) -> dict[str, str]:
    """address -> MAC, for hosts whose MAC is a usable identity and appears on only one host."""
    normalized = {asset.address: normalize_mac(asset.mac_address) for asset in imported.assets}
    held_by = Counter(mac for mac in normalized.values() if mac is not None)
    return {
        address: mac
        for address, mac in normalized.items()
        if mac is not None and held_by[mac] == 1 and is_usable_identity(mac)
    }


def _recognize(
    before: dict[str, dict[ServiceKey, ServiceIdentity]],
    after: dict[str, dict[ServiceKey, ServiceIdentity]],
    macs_before: dict[str, str],
    macs_after: dict[str, str],
) -> dict[str, str]:
    """current address -> baseline address, for every current host that is in the baseline."""
    matched: dict[str, str] = {}
    baseline_address_by_mac = {mac: address for address, mac in macs_before.items()}

    for current_address, mac in sorted(macs_after.items()):
        baseline_address = baseline_address_by_mac.get(mac)
        if baseline_address is None:
            continue
        if baseline_address == current_address:
            matched[current_address] = baseline_address
            continue
        if baseline_address in after:
            continue  # another host holds the old address now: ambiguous, use the address
        if current_address in before and macs_before.get(current_address) is None:
            continue  # the new address was an unknown host in the baseline: ambiguous
        matched[current_address] = baseline_address

    taken = set(matched.values())
    for current_address in sorted(after):
        if current_address in matched or current_address not in before or current_address in taken:
            continue
        baseline_mac = macs_before.get(current_address)
        current_mac = macs_after.get(current_address)
        if baseline_mac is not None and current_mac is not None and baseline_mac != current_mac:
            continue  # the address was reassigned to a different device
        matched[current_address] = current_address
    return matched


def compare_to_baseline(
    baseline: ImportedObservations, current: ImportedObservations
) -> BaselineComparison:
    """Compares ``current`` with ``baseline``. Deterministic: the same inputs give equal results."""
    before = _open_services(baseline)
    after = _open_services(current)
    matched = _recognize(before, after, _usable_macs(baseline), _usable_macs(current))

    by_address: dict[str, AssetDeviation] = {}
    for address in sorted(after):
        baseline_address = matched.get(address)
        if baseline_address is None:
            by_address[address] = AssetDeviation(address=address, in_baseline=False)
            continue
        old, new = before[baseline_address], after[address]
        new_ports = tuple(sorted(key for key in new if key not in old))
        changed = tuple(
            sorted(key for key in new if key in old and _identity_changed(old[key], new[key]))
        )
        by_address[address] = AssetDeviation(
            address=address,
            in_baseline=True,
            new_open_ports=new_ports,
            changed_versions=changed,
            previous_address=baseline_address if baseline_address != address else None,
        )
    recognized = set(matched.values())
    missing = tuple(sorted(address for address in before if address not in recognized))
    return BaselineComparison(by_address=by_address, missing_addresses=missing)


def _format(keys: Iterable[ServiceKey], prefix: str) -> list[str]:
    return [f"{prefix}:{protocol}/{port}" for protocol, port in keys]


def deviation_findings(deviation: AssetDeviation) -> tuple[Finding, ...]:
    """One finding when the asset deviates from the baseline, with fixed-format evidence."""
    if not deviation.deviates:
        return ()
    evidence: list[str] = []
    if not deviation.in_baseline:
        evidence.append("new-host")
    evidence.extend(_format(deviation.new_open_ports, "new-port"))
    evidence.extend(_format(deviation.changed_versions, "version-changed"))
    return (
        Finding(
            category="baseline_deviation",
            rule=DEVIATION_RULE_VERSION,
            confidence="high",
            evidence=tuple(evidence),
        ),
    )
