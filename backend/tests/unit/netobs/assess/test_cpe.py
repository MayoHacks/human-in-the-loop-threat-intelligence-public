"""CPE parsing and conservative version comparison (18D-3b). Synthetic values only."""

import pytest

from app.netobs.assess.cpe import Cpe, compare_versions, in_version_range, parse_cpe


def test_the_two_forms_of_one_openssh_cpe_normalize_the_same() -> None:
    nmap = parse_cpe("cpe:/a:openbsd:openssh:8.9p1")
    nvd = parse_cpe("cpe:2.3:a:openbsd:openssh:8.9:p1:*:*:*:*:*:*")
    assert nmap == nvd == Cpe("a", "openbsd", "openssh", "8.9p1")


@pytest.mark.parametrize(
    ("text", "version"),
    [
        ("cpe:2.3:a:vendor:prod:*:*:*:*:*:*:*:*", None),
        ("cpe:2.3:a:vendor:prod:-:*:*:*:*:*:*:*", "-"),
        ("cpe:/a:vendor:prod", None),
        ("CPE:2.3:A:Vendor:Prod:1.2.3:*:*:*:*:*:*:*", "1.2.3"),
        (
            "cpe:2.3:a:vendor:prod:1.0:beta:*:*:*:*:*:*",
            "1.0:beta",
        ),  # an unorderable update is kept, so it is never comparable
    ],
)
def test_wildcards_and_not_applicable_are_kept_distinct(text: str, version: str | None) -> None:
    cpe = parse_cpe(text)
    assert cpe is not None and cpe.version == version


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not a cpe",
        "cpe:2.3:x:v:p:1",
        "cpe:2.3:a:*:p:1",
        "cpe:2.3:a:v:*:1",
        "cpe:2.3:a",
        "cpe:/a",
    ],
)
def test_unusable_text_is_none(text: str) -> None:
    assert parse_cpe(text) is None


def test_escaped_colons_do_not_split_a_field() -> None:
    cpe = parse_cpe(r"cpe:2.3:a:ven\:dor:prod:1.0:*:*:*:*:*:*:*")
    assert cpe is not None and cpe.vendor == "ven:dor"


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("8.9p1", "8.9", 1),
        ("8.10", "8.9", 1),
        ("1.0.2k", "1.0.2", 1),
        ("1.0.2k", "1.0.2j", 1),
        ("1.0", "1.0.0", 0),
        ("2.4.51", "2.4.52", -1),
        ("8.9p2", "8.9p1", 1),
        ("8.9", "8.9p1", -1),
        ("2.4.52-ubuntu1", "2.4.52", None),
        ("1.0-rc1", "1.0", None),
        ("20230101", "1.0", 1),
        ("abc", "1.0", None),
    ],
)
def test_comparison_table(left: str, right: str, expected: int | None) -> None:
    assert compare_versions(left, right) == expected
    if expected is not None:
        assert compare_versions(right, left) == -expected


def test_range_bounds() -> None:
    assert in_version_range("2.3", start_including="2.0", end_excluding="2.5") is True
    assert in_version_range("2.5", start_including="2.0", end_excluding="2.5") is False
    assert in_version_range("2.5", end_including="2.5") is True
    assert in_version_range("2.0", start_excluding="2.0") is False
    assert in_version_range("1.9", start_including="2.0") is False


def test_range_is_none_without_bounds_or_when_not_comparable() -> None:
    assert in_version_range("1.0") is None
    assert in_version_range("2.4.52-ubuntu1", end_excluding="2.5") is None
    assert in_version_range("1.0", end_excluding="weird") is None
