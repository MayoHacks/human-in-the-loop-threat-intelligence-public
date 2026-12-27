"""The request protections as plain checks (ADR-0032 D9, layers 1 to 3)."""

import pytest

from app.api.cors_policy import DASHBOARD_ORIGINS
from app.netscan.errors import ScanRequestRefusedError
from app.netscan.guards import (
    ScanToken,
    check_host,
    check_json_content_type,
    check_origin,
    check_peer,
)


def _refusal(call: object, *args: object) -> str | None:
    """The reason a check refuses with, or ``None`` if it accepts."""
    try:
        call(*args)  # type: ignore[operator]
    except ScanRequestRefusedError as exc:
        return exc.reason
    return None


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1", "::ffff:127.0.0.1", "0:0:0:0:0:0:0:1"])
def test_the_loopback_peers_are_accepted(peer: str) -> None:
    assert _refusal(check_peer, peer) is None


@pytest.mark.parametrize(
    "peer",
    [
        None,
        "",
        "testclient",
        "localhost",
        "10.99.5.7",
        "192.0.2.9",
        "127.0.0.2",
        "::ffff:10.99.5.7",
        "0.0.0.0",
        "fe80::1",
        "127.0.0.1 ",
        "127.0.0.1%lo",
        "unix:",
    ],
)
def test_any_other_peer_is_refused(peer: str | None) -> None:
    assert _refusal(check_peer, peer) == "peer_not_loopback"


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "localhost:8000",
        "LOCALHOST:5173",
        "127.0.0.1",
        "127.0.0.1:8000",
        "[::1]",
        "[::1]:8000",
    ],
)
def test_a_local_host_header_is_accepted(host: str) -> None:
    assert _refusal(check_host, host) is None


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "testserver",
        "evil.example",
        "localhost.evil.example",
        "evil.example:8000",
        "127.0.0.1.evil.example",
        "localhost:",
        "localhost:123456",
        "localhost:80a",
        "localhost/evil",
        "localhost@evil.example",
        "evil.example@localhost",
        "[::1",
        "::1",
        "127.0.0.2",
        "0.0.0.0",
        " localhost",
        "localhost ",
        "localhost\n",
        "localhost,evil.example",
    ],
)
def test_any_other_host_header_is_refused_which_blocks_dns_rebinding(host: str | None) -> None:
    assert _refusal(check_host, host) == "host_not_local"


@pytest.mark.parametrize("origin", list(DASHBOARD_ORIGINS))
def test_an_exact_dashboard_origin_is_accepted(origin: str) -> None:
    assert _refusal(check_origin, [origin], DASHBOARD_ORIGINS) is None


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["null"],
        [""],
        ["http://evil.example"],
        ["http://localhost:5173/"],
        ["http://localhost:5173.evil.example"],
        ["http://localhost:51730"],
        ["http://localhost"],
        ["https://localhost:5173"],
        ["HTTP://LOCALHOST:5173"],
        ["http://LocalHost:5173"],
        ["http://127.0.0.1:5173", "http://127.0.0.1:5173"],
        ["http://localhost:5173", "http://evil.example"],
        ["*"],
        ["http://localhost:5173 "],
        ["file://"],
    ],
)
def test_a_missing_null_prefix_substring_duplicate_or_other_origin_is_refused(
    origins: list[str],
) -> None:
    assert _refusal(check_origin, origins, DASHBOARD_ORIGINS) == "origin_not_allowed"


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "application/json; charset=utf-8",
        "Application/JSON",
        " application/json ",
    ],
)
def test_a_json_content_type_is_accepted(content_type: str) -> None:
    assert _refusal(check_json_content_type, content_type) is None


@pytest.mark.parametrize(
    "content_type",
    [
        None,
        "",
        "text/plain",
        "text/plain;application/json",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=x",
        "application/jsonx",
        "application/vnd.api+json",
        "application/json-patch+json",
    ],
)
def test_any_other_content_type_is_refused(content_type: str | None) -> None:
    assert _refusal(check_json_content_type, content_type) == "content_type_not_json"


def test_the_token_is_long_random_and_different_for_every_instance() -> None:
    first, second = ScanToken(), ScanToken()
    assert len(first.value) >= 43  # 32 random bytes, url-safe base64
    assert first.value != second.value
    assert first.value.isascii()


def test_the_right_token_is_accepted_and_nothing_else_is() -> None:
    token = ScanToken()
    token.check(token.value)
    for candidate in (
        None,
        "",
        "x",
        token.value + "x",
        token.value[:-1],
        token.value.upper(),
        "é" * 40,
    ):
        with pytest.raises(ScanRequestRefusedError) as raised:
            token.check(candidate)
        assert raised.value.reason == "token_invalid"


def test_a_token_that_is_not_encodable_is_refused_not_raised_as_another_error() -> None:
    token = ScanToken()
    with pytest.raises(ScanRequestRefusedError):
        token.check("\ud800")  # a lone surrogate cannot be encoded as UTF-8


def test_a_refusal_message_never_says_which_value_was_wrong() -> None:
    with pytest.raises(ScanRequestRefusedError) as raised:
        check_host("secret-marker.example")
    assert "secret-marker" not in str(raised.value)
