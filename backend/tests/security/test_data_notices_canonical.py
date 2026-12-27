"""The data notice is canonical text, and it carries the full CVE license (Phase 16, ADR-0029).

``docs/data-notices.md`` holds one fenced text block, the notice. The whole notice, with no shorter
variant, is copied word for word wherever content from the sources is shown, or copied out of the
local snapshot directory (as a ``NOTICE.txt`` beside committed or exported data). The CVE Program
license requires MITRE's copyright designation and the license itself to accompany every copy of CVE
text, so the notice ends with a "CVE Program license" section: the designation kept directly above
the CVE Usage license, then the disclaimers. That section is pinned here by SHA-256 to the text read
from https://www.cve.org/Legal/TermsOfUse and the footer of the CVE site on 2026-10-22.

A change to the pinned text is a deliberate, reviewed change: update the hashes in the same pull
request and raise the notice text version at the top of the page.
"""

import hashlib
import re
from pathlib import Path

_PAGE = Path(__file__).resolve().parents[3] / "docs" / "data-notices.md"
_REGISTER = Path(__file__).resolve().parents[3] / "docs" / "real-data-sources.md"

_DESIGNATION = (
    "Copyright © 1999-2026, The MITRE Corporation. CVE is a trademark and the CVE logo is a "
    "registered trademark of The MITRE Corporation."
)
_NVD_NOTICE = "This product uses the NVD API but is not endorsed or certified by the NVD."
_SECTION_HEADING = "CVE Program license"

# SHA-256 of each paragraph (UTF-8, trimmed) as read from cve.org on 2026-10-22.
_DESIGNATION_SHA256 = "f06bbca1cbeffacf15129a020f8d190d24b2515e4b994c689c1d2d89e9bd9924"
_USAGE_SHA256 = "f37f59418bc11c45c0bbff395f44e4ab0aa334382e956f9dc330ef309e097431"
_DISCLAIMERS_SHA256 = "4f27033b95f61d55abbd9e0296acb0b9643408fb1afbc23956d632f17e652eff"

_ALLOWED_NON_ASCII = {"©", "™"}  # the copyright sign and the CVE trademark sign


def _notice() -> str:
    text = _PAGE.read_text(encoding="utf-8").replace("\r\n", "\n")
    blocks: list[str] = re.findall(r"```text\n(.*?)```", text, flags=re.S)
    assert len(blocks) == 1, "the page must hold exactly one canonical notice block"
    return str(blocks[0])


def _paragraphs(block: str) -> list[str]:
    return [part.strip() for part in block.split("\n\n") if part.strip()]


def _cve_license_section(notice: str) -> str:
    """The CVE Program license section: from its heading to the end of the notice."""
    assert notice.count(f"\n\n{_SECTION_HEADING}\n\n") == 1
    return _SECTION_HEADING + "\n\n" + notice.split(f"\n\n{_SECTION_HEADING}\n\n")[1].strip()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def test_the_license_section_is_last_and_keeps_the_designation_directly_above_the_license() -> None:
    paragraphs = _paragraphs(_cve_license_section(_notice()))

    assert paragraphs[0] == _SECTION_HEADING
    assert paragraphs[1] == _DESIGNATION
    assert paragraphs[2].startswith("CVE Usage:")
    assert paragraphs[3] == "Disclaimers"
    assert paragraphs[4].startswith("ALL DOCUMENTS")
    assert len(paragraphs) == 5
    # The section is the end of the notice: the license is the last thing a reader sees.
    assert _notice().strip().endswith(paragraphs[4])


def test_the_notice_reproduces_the_cve_license_and_designation_exactly() -> None:
    paragraphs = _paragraphs(_cve_license_section(_notice()))
    usage = paragraphs[2]
    disclaimers = paragraphs[4]

    assert _sha256(paragraphs[1]) == _DESIGNATION_SHA256
    assert _sha256(usage) == _USAGE_SHA256
    assert _sha256(disclaimers) == _DISCLAIMERS_SHA256
    # The condition the license puts on every copy is part of the reproduced text.
    assert "reproduce MITRE's copyright designation and this license in any such copy" in usage


def test_the_license_and_designation_appear_once_so_they_cannot_drift_apart() -> None:
    notice = _notice()

    assert notice.count(_DESIGNATION) == 1
    assert notice.count("CVE Usage:") == 1
    assert notice.count("ALL DOCUMENTS AND THE INFORMATION") == 1


def test_the_notice_carries_every_other_required_notice() -> None:
    notice = _notice()

    assert _NVD_NOTICE in notice
    assert "CISA Known Exploited Vulnerabilities Catalog, released under CC0 1.0" in notice
    assert "not endorsed by CISA or the U.S. Department of Homeland Security" in notice
    assert "https://www.first.org/epss" in notice
    assert "Each score is shown with its date and model version" in notice
    assert "not NVD, CISA, MITRE, or FIRST content" in notice  # derived work is labeled as ours
    # The pointer sits before the license it points to, so "below" is true wherever the notice
    # is shown whole.
    pointer = "is used under the CVE Program license reproduced in full below."
    assert pointer in notice
    assert notice.index(pointer) < notice.index(f"\n\n{_SECTION_HEADING}\n\n")


def test_the_notice_holds_no_unexpected_characters() -> None:
    notice = _notice()
    extra = {char for char in notice if ord(char) > 126} - _ALLOWED_NON_ASCII

    assert not extra, f"unexpected non-ASCII characters in the notice: {sorted(extra)}"
    assert "TODO" not in notice and "<" not in notice  # no placeholder or markup in notice text


def test_the_guidance_gives_data_files_the_whole_notice_with_no_cve_only_variant() -> None:
    # The page and the register once disagreed: the intro said the whole notice travels with real
    # data, while the file rule gave data files a CVE-only notice. Keep them one rule.
    for path in (_PAGE, _REGISTER):
        flat = " ".join(path.read_text(encoding="utf-8").split())
        assert "NOTICE-CVE" not in flat, f"{path.name} still describes a CVE-only notice file"
        assert "NOTICE.txt" in flat, f"{path.name} does not name the file that carries the notice"
        assert "no CVE-only file" in flat, f"{path.name} does not rule out a CVE-only variant"


def test_the_approval_status_and_the_register_gates_agree() -> None:
    # The page's status line and the register's EPSS and NVD gate rows must say the same thing:
    # while the notices are not approved the gates are Pending, and once approved none of them is.
    page = " ".join(_PAGE.read_text(encoding="utf-8").split())
    register = " ".join(_REGISTER.read_text(encoding="utf-8").split())
    approved = "**Status: approved " in page

    assert approved != ("**Status: proposed " in page), (
        "the page status must be exactly one of the two"
    )
    assert ("**Pending**" in register) is (not approved)
    if approved:
        assert "Approval record Approved by the user in chat on" in page
