"""Guards that the application-service and API layers never read the wall
clock or mint a bare, untracked UUID directly -- both are required to go
through the injected ``Clock`` (``app.clock.Clock``) and the domain models'
own ``default_factory=uuid4`` fields instead, mirroring
``tests/unit/generators/test_determinism.py``'s guard over the synthetic
data generators.

``app/clock.py`` is deliberately excluded: ``SystemClock.now()`` is the one
legitimate, injected wall-clock read in the whole codebase, and it lives
outside both scanned packages (``app/services`` and ``app/api``), so no
special-case skip is needed here -- this module's own docstring records
that fact rather than the scan silently depending on it.
"""

from pathlib import Path

import app.api as api_package
import app.services as services_package

_FORBIDDEN_SNIPPETS = ("datetime.now(", "utcnow(", "uuid4()")


def _source_files(package_root: Path) -> list[Path]:
    return sorted(package_root.rglob("*.py"))


def _assert_package_has_no_wall_clock_or_bare_uuid_dependency(package_root: Path) -> None:
    for path in _source_files(package_root):
        source = path.read_text(encoding="utf-8")
        for snippet in _FORBIDDEN_SNIPPETS:
            assert snippet not in source, f"{snippet!r} found in {path}"


def test_services_package_has_no_wall_clock_or_bare_uuid_dependency() -> None:
    package_root = Path(services_package.__file__).parent
    assert package_root.name == "services"
    _assert_package_has_no_wall_clock_or_bare_uuid_dependency(package_root)


def test_api_package_has_no_wall_clock_or_bare_uuid_dependency() -> None:
    package_root = Path(api_package.__file__).parent
    assert package_root.name == "api"
    _assert_package_has_no_wall_clock_or_bare_uuid_dependency(package_root)


def test_clock_module_is_excluded_and_is_the_sole_documented_exception() -> None:
    """Documents (rather than silently relies on) the fact that
    ``app/clock.py`` sits outside both scanned packages, and confirms it is
    exactly where the one legitimate ``datetime.now(`` call lives."""
    import app.clock as clock_module

    clock_source = Path(clock_module.__file__).read_text(encoding="utf-8")
    assert "datetime.now(UTC)" in clock_source
