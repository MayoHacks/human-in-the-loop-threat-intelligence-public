"""CPE parsing and conservative version comparison for the version-aware match (18D-3b).

Two pure helpers, standard library only:

- ``parse_cpe`` reads both CPE forms a scan or NVD can carry: the 2.2 URI Nmap writes
  (``cpe:/a:openbsd:openssh:8.9p1``) and the 2.3 formatted string NVD uses
  (``cpe:2.3:a:openbsd:openssh:8.9:p1:*:*:*:*:*:*``), into one normalized ``Cpe``. A version that
  NVD splits across the version and update fields (``8.9`` and ``p1``) is recombined (``8.9p1``).
- ``compare_versions`` orders two version strings only when both fit a form it can order with
  confidence: dotted numbers with an optional single-letter or ``pN`` suffix that sorts **after**
  the plain version (``8.9p1`` after ``8.9``, ``1.0.2k`` after ``1.0.2``). Anything else (a
  pre-release word, a date, a hash, a distribution suffix such as ``-ubuntu1``) is **not
  comparable** and returns ``None``; the caller treats that as "version not checked", never as a
  match.
"""

import re
from dataclasses import dataclass

_NUMERIC = re.compile(r"^(\d+(?:\.\d+)*)(?:([a-z])|p(\d+))?$")
_UPDATE_SUFFIX = re.compile(r"^(?:[a-z]|p\d+)$")
_PERCENT = re.compile(r"%([0-9a-fA-F]{2})")


@dataclass(frozen=True)
class Cpe:
    """A normalized CPE. ``version`` is ``None`` for a wildcard (``*`` or empty) and ``"-"`` for
    the "not applicable" value; an update such as ``p1`` is already folded into ``version``."""

    part: str
    vendor: str
    product: str
    version: str | None


def _split_unescaped(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    escaped = False
    for char in text:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def _unquote(value: str) -> str:
    """Percent-decoding for the CPE 2.2 form (no URL library is needed or imported)."""
    return _PERCENT.sub(lambda m: chr(int(m.group(1), 16)), value)


def _clean(value: str) -> str:
    return _unquote(value).strip().lower()


def _fold_update(version: str | None, update: str | None) -> str | None:
    """NVD stores OpenSSH 8.9p1 as version ``8.9`` and update ``p1``; scans write ``8.9p1``."""
    if version is None or version == "-":
        return version
    if not update or update in {"*", "-"}:
        return version
    if _UPDATE_SUFFIX.match(update):
        return version + update
    # An update this module cannot order (beta, rc1) narrows the version: keep it so the result
    # is "not comparable" instead of silently widening to the base version.
    return f"{version}:{update}"


def parse_cpe(text: str) -> Cpe | None:
    """The normalized CPE, or ``None`` if the text is not a usable application, OS, or hardware
    CPE with a vendor and a product."""
    if not isinstance(text, str):
        return None
    lowered = text.strip().lower()
    if lowered.startswith("cpe:2.3:"):
        fields = _split_unescaped(lowered[len("cpe:2.3:") :])
        update = _clean(fields[4]) if len(fields) > 4 else None
    elif lowered.startswith("cpe:/"):
        fields = lowered[len("cpe:/") :].split(":")
        update = _clean(fields[4]) if len(fields) > 4 else None
    else:
        return None
    if len(fields) < 3:
        return None
    part, vendor, product = _clean(fields[0]), _clean(fields[1]), _clean(fields[2])
    if part not in {"a", "o", "h"} or not vendor or not product or vendor in {"*", "-"}:
        return None
    if product in {"*", "-"}:
        return None
    raw_version = _clean(fields[3]) if len(fields) > 3 else ""
    version: str | None = None if raw_version in {"", "*"} else raw_version
    return Cpe(
        part=part,
        vendor=vendor,
        product=product,
        version=_fold_update(version, update),
    )


type VersionKey = tuple[tuple[int, ...], int, str, int]


def parse_version(value: str) -> VersionKey | None:
    """An ordering key for a version string this module can order, else ``None``."""
    match = _NUMERIC.match(value.strip().lower())
    if match is None:
        return None
    numbers = tuple(int(part) for part in match.group(1).split("."))
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers = numbers[:-1]
    if match.group(2) is not None:
        return (numbers, 1, match.group(2), 0)
    if match.group(3) is not None:
        return (numbers, 1, "p", int(match.group(3)))
    return (numbers, 0, "", 0)


def compare_versions(left: str, right: str) -> int | None:
    """-1, 0, or 1, or ``None`` when either version is not comparable."""
    a, b = parse_version(left), parse_version(right)
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def in_version_range(
    version: str,
    *,
    start_including: str | None = None,
    start_excluding: str | None = None,
    end_including: str | None = None,
    end_excluding: str | None = None,
) -> bool | None:
    """Whether ``version`` satisfies every bound that is present: ``True`` or ``False``, or ``None``
    if any bound needs a comparison that is not possible (the caller reports "not checked")."""
    checks: list[tuple[str, str]] = []
    if start_including:
        checks.append((">=", start_including))
    if start_excluding:
        checks.append((">", start_excluding))
    if end_including:
        checks.append(("<=", end_including))
    if end_excluding:
        checks.append(("<", end_excluding))
    if not checks:
        return None
    for operator, bound in checks:
        result = compare_versions(version, bound)
        if result is None:
            return None
        satisfied = {
            ">=": result >= 0,
            ">": result > 0,
            "<=": result <= 0,
            "<": result < 0,
        }[operator]
        if not satisfied:
            return False
    return True
