"""The request protections for the scan routes, as plain checks (ADR-0032 D9, layers 1 to 3).

Pure functions and one small token class: they take the values the route read from the request
(the peer address, the ``Host`` header, the ``Origin`` header, the content type, the token header)
and raise ``ScanRequestRefusedError`` with a fixed reason. They read nothing from the network, the
environment or a file, so each is tested directly. The route module wires them in, in this order:
the mode, then the peer and ``Host``, then ``Origin``, then (for requests with a body) the content
type, then the token. The scan manager adds layer 4 (the attestation and one scan at a time).

What these protect against, and what they do not: they defend against other websites, DNS
rebinding, and accidental or cross-site requests. A hostile program running as the same user on
this machine can read the dashboard's own traffic, fetch the token, send any ``Origin``, or run
Nmap itself, so they do not defend against it (ADR-0032 D9, "Out of scope, stated").
"""

import hmac
import re
import secrets
from collections.abc import Sequence
from ipaddress import AddressValueError, IPv4Address, IPv6Address

from app.netscan.errors import ScanRequestRefusedError

_LOOPBACK_PEERS = frozenset({IPv4Address("127.0.0.1"), IPv6Address("::1")})
_V4_MAPPED_LOOPBACK = IPv6Address("::ffff:127.0.0.1")
_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?", re.IGNORECASE)
_TOKEN_BYTES = 32


def check_peer(peer: str | None) -> None:
    """Layer 1a: the connection comes from the loopback interface itself (``127.0.0.1``, ``::1``,
    or ``::ffff:127.0.0.1``). Whatever a proxy header claims is never read."""
    if not peer:
        raise ScanRequestRefusedError("peer_not_loopback")
    try:
        address: IPv4Address | IPv6Address = IPv6Address(peer)
    except AddressValueError:
        try:
            address = IPv4Address(peer)
        except AddressValueError:
            raise ScanRequestRefusedError("peer_not_loopback") from None
    if address in _LOOPBACK_PEERS or address == _V4_MAPPED_LOOPBACK:
        return
    raise ScanRequestRefusedError("peer_not_loopback")


def check_host(host: str | None) -> None:
    """Layer 1b: the ``Host`` header names ``localhost``, ``127.0.0.1`` or ``[::1]``, with an
    optional port. A page reached through a rebound DNS name sends that name here, so it fails."""
    if host is None or _HOST.fullmatch(host) is None:
        raise ScanRequestRefusedError("host_not_local")


def check_origin(origins: Sequence[str], allowed: Sequence[str]) -> None:
    """Layer 2a: exactly one ``Origin`` header, equal to one of the dashboard's origins. A missing
    header, ``null``, a prefix, a substring, or a different case or trailing slash is refused."""
    if len(origins) != 1 or origins[0] not in allowed:
        raise ScanRequestRefusedError("origin_not_allowed")


def check_json_content_type(content_type: str | None) -> None:
    """Layer 2b: the body is declared ``application/json`` (a ``charset`` parameter is fine)."""
    if content_type is None or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise ScanRequestRefusedError("content_type_not_json")


class ScanToken:
    """Layer 3: a random per-process token the page fetches once and sends in a named header.

    At least 32 random bytes, new for every application instance (so it rotates on restart),
    compared in constant time, and never logged or placed in a URL. ``value`` is the only way to
    read it, and only the token route does."""

    def __init__(self) -> None:
        self._value = secrets.token_urlsafe(_TOKEN_BYTES)

    @property
    def value(self) -> str:
        return self._value

    def check(self, candidate: str | None) -> None:
        """Raises ``ScanRequestRefusedError`` unless ``candidate`` is the token."""
        if candidate is None:
            raise ScanRequestRefusedError("token_invalid")
        try:
            given = candidate.encode("utf-8")
        except UnicodeEncodeError:
            raise ScanRequestRefusedError("token_invalid") from None
        if not hmac.compare_digest(given, self._value.encode("utf-8")):
            raise ScanRequestRefusedError("token_invalid")
