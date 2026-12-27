"""The data notice shown by the dashboard equals the canonical notice, word for word.

``docs/data-notices.md`` holds the approved text; ``frontend/src/content/dataNotice.ts`` carries a
copy
for the views that show KEV, NVD, or EPSS content. A wording change is a reviewed pull request that
changes both, and this test fails if only one moves. (The check lives here because the frontend
test runner cannot read files outside ``frontend/``.)
"""

import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]


def _canonical() -> str:
    text = (_ROOT / "docs" / "data-notices.md").read_text("utf-8").replace("\r\n", "\n")
    match = re.search(r"^```text\n(.*?)\n```", text, re.DOTALL | re.MULTILINE)
    assert match is not None
    return match.group(1)


def _displayed() -> str:
    source = (_ROOT / "frontend" / "src" / "content" / "dataNotice.ts").read_text("utf-8")
    match = re.search(r"export const DATA_NOTICE: string = (\".*\");", source)
    assert match is not None
    return str(json.loads(match.group(1)))


def test_the_displayed_notice_is_the_canonical_notice() -> None:
    assert _displayed() == _canonical()
    assert "CVE Program license" in _displayed()


def test_the_backend_notice_used_by_report_exports_is_the_canonical_notice() -> None:
    from app.netobs.data_notice import DATA_NOTICE

    assert _canonical() == DATA_NOTICE
