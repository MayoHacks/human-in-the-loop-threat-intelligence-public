"""The hardened Nmap XML reader (ADR-0030 D5): what it accepts, what it rejects, what it drops."""

from pathlib import Path

import pytest

from app.netobs.errors import InvalidObservationFileError, UnsafeInputError
from app.netobs.nmap_xml import ParseLimits, parse_nmap_xml

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "netobs" / "synthetic_nmap.xml"
SHA = "a" * 64


def _fixture_bytes() -> bytes:
    return FIXTURE.read_bytes()


def _doc(body: str, *, prolog: str = "") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + prolog
        + '<nmaprun scanner="nmap" start="1700000000" version="7.94">'
        + body
        + "</nmaprun>"
    ).encode()


def test_parses_the_synthetic_fixture() -> None:
    parsed = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)

    assert parsed.tool_version == "7.94"
    assert parsed.scan_started_at is not None and parsed.scan_started_at.year == 2023
    assert sorted(a.address for a in parsed.assets) == ["192.0.2.10", "192.0.2.20", "2001:db8::40"]
    by_address = {a.address: a for a in parsed.assets}
    assert by_address["2001:db8::40"].address_family == "ipv6"
    assert by_address["192.0.2.10"].hostnames == ("web-1.lab.example",)
    assert len(parsed.services) == 6  # the closed 8080 port is recorded with its state


def test_down_hosts_are_skipped() -> None:
    parsed = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)
    assert "192.0.2.30" not in {a.address for a in parsed.assets}


def test_service_identification_and_cpes_are_kept() -> None:
    parsed = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)
    ssh = next(s for s in parsed.services if s.port == 22)
    assert (ssh.service_name, ssh.product, ssh.version) == ("ssh", "OpenSSH", "8.9p1")
    assert ssh.cpes == ("cpe:/a:openbsd:openssh:8.9p1",)
    assert ssh.identification_method == "probed" and ssh.identification_confidence == 10
    closed = next(s for s in parsed.services if s.port == 8080)
    assert closed.state == "closed" and closed.service_name is None


def test_traceroute_hops_become_links() -> None:
    parsed = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)
    pairs = {(link.from_address, link.to_address) for link in parsed.links}
    assert pairs == {("192.0.2.1", "192.0.2.10"), ("192.0.2.1", "192.0.2.20")}


def test_missing_traceroute_hops_are_not_bridged() -> None:
    body = (
        '<host><status state="up"/><address addr="192.0.2.50" addrtype="ipv4"/>'
        '<trace><hop ttl="1" ipaddr="192.0.2.1"/><hop ttl="3" ipaddr="192.0.2.3"/>'
        '<hop ttl="4" ipaddr="192.0.2.50"/></trace></host>'
    )
    parsed = parse_nmap_xml(_doc(body), source_sha256=SHA)
    pairs = {(link.from_address, link.to_address) for link in parsed.links}
    assert pairs == {("192.0.2.3", "192.0.2.50")}


def test_a_trace_that_stops_short_of_the_target_does_not_link_to_it() -> None:
    body = (
        '<host><status state="up"/><address addr="192.0.2.51" addrtype="ipv4"/>'
        '<trace><hop ttl="1" ipaddr="192.0.2.1"/></trace></host>'
    )
    assert parse_nmap_xml(_doc(body), source_sha256=SHA).links == ()


def test_mac_addresses_are_kept_by_default_and_dropped_on_request() -> None:
    kept = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)
    web = next(a for a in kept.assets if a.address == "192.0.2.10")
    assert web.mac_address == "02:00:00:00:00:10"

    dropped = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA, keep_mac=False)
    assert all(a.mac_address is None for a in dropped.assets)


def test_same_bytes_give_identical_records() -> None:
    first = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)
    second = parse_nmap_xml(_fixture_bytes(), source_sha256=SHA)
    assert first == second


def test_a_bare_doctype_and_a_stylesheet_instruction_are_accepted() -> None:
    data = _doc("", prolog='<!DOCTYPE nmaprun>\n<?xml-stylesheet href="x.xsl" type="text/xsl"?>\n')
    assert parse_nmap_xml(data, source_sha256=SHA).assets == ()


@pytest.mark.parametrize(
    "prolog",
    [
        '<!DOCTYPE nmaprun [<!ENTITY a "x">]>\n',
        '<!DOCTYPE nmaprun SYSTEM "file:///etc/passwd" [<!ELEMENT nmaprun ANY>]>\n',
        '<!DOCTYPE nmaprun [\n<!ATTLIST nmaprun a CDATA "b">\n]>\n',
        "<!doctype nmaprun [<!entity a 'x'>]>\n",
    ],
)
def test_entity_and_internal_subset_declarations_are_rejected(prolog: str) -> None:
    with pytest.raises(UnsafeInputError):
        parse_nmap_xml(_doc("", prolog=prolog), source_sha256=SHA)


def test_an_entity_declaration_anywhere_is_rejected() -> None:
    data = _doc('<!-- <!ENTITY x "y"> -->')
    with pytest.raises(UnsafeInputError):
        parse_nmap_xml(data, source_sha256=SHA)


def test_an_oversized_file_is_rejected() -> None:
    with pytest.raises(UnsafeInputError):
        parse_nmap_xml(_fixture_bytes(), source_sha256=SHA, limits=ParseLimits(max_file_bytes=100))


def test_too_many_elements_are_rejected() -> None:
    body = "<host/>" * 50
    with pytest.raises(UnsafeInputError):
        parse_nmap_xml(_doc(body), source_sha256=SHA, limits=ParseLimits(max_elements=10))


def test_non_utf8_bytes_are_rejected() -> None:
    with pytest.raises(UnsafeInputError):
        parse_nmap_xml('<nmaprun scanner="nmap"/>'.encode("utf-16"), source_sha256=SHA)


def test_malformed_xml_is_rejected() -> None:
    with pytest.raises(InvalidObservationFileError):
        parse_nmap_xml(b"<nmaprun scanner='nmap'><host>", source_sha256=SHA)


@pytest.mark.parametrize(
    "data",
    [b"<html/>", b'<nmaprun scanner="masscan"/>', b"not xml at all"],
)
def test_other_documents_are_not_nmap_output(data: bytes) -> None:
    with pytest.raises(InvalidObservationFileError):
        parse_nmap_xml(data, source_sha256=SHA)


def test_invalid_addresses_and_ports_are_skipped_not_trusted() -> None:
    body = (
        '<host><status state="up"/><address addr="999.1.1.1" addrtype="ipv4"/></host>'
        '<host><status state="up"/><address addr="192.0.2.5" addrtype="ipv4"/><ports>'
        '<port protocol="tcp" portid="70000"><state state="open"/></port>'
        '<port protocol="icmpx" portid="1"><state state="open"/></port>'
        '<port protocol="tcp" portid="80"><state state="open"/></port>'
        "</ports></host>"
    )
    parsed = parse_nmap_xml(_doc(body), source_sha256=SHA)
    assert [a.address for a in parsed.assets] == ["192.0.2.5"]
    assert [s.port for s in parsed.services] == [80]


def test_long_text_is_truncated() -> None:
    long_product = "p" * 5000
    body = (
        '<host><status state="up"/><address addr="192.0.2.6" addrtype="ipv4"/><ports>'
        '<port protocol="tcp" portid="80"><state state="open"/>'
        f'<service name="http" product="{long_product}"/></port>'
        "</ports></host>"
    )
    parsed = parse_nmap_xml(_doc(body), source_sha256=SHA)
    assert parsed.services[0].product is not None and len(parsed.services[0].product) == 512


def test_deep_nesting_is_bounded_by_the_element_cap() -> None:
    """There is no separate depth limit: every nested element counts toward the cap, so a document
    nested deeper than the cap is refused, and one inside it parses without a recursion error."""
    inside = _doc("<a>" * 150_000 + "</a>" * 150_000)
    assert parse_nmap_xml(inside, source_sha256=SHA).assets == ()
    over = _doc("<a>" * 250_000 + "</a>" * 250_000)
    with pytest.raises(UnsafeInputError):
        parse_nmap_xml(over, source_sha256=SHA)
