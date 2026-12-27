"""Phase 8 Task 8F -- machine-cannot-decide architecture-boundary test
(ADR-0016 D15).

Permanent regression coverage over an already-true invariant (confirmed
clean by this task's own planning session's grep of every ``.py`` file
under ``app/analyst/`` and ``app/analyst_evaluation/``): no machine-side
package may import the human-review *write* path
(``app.review.workflow``, ``app.orchestration.pipeline``,
``app.services.reviews``) or the ``ReviewRepository`` write-capable
Protocol, directly, via a combined ``from package import submodule`` form,
via a re-export through a forbidden module's own ``__init__.py`` (a real,
codebase-enabled gap this exact detector closes -- see the four-name
forbidden-symbol set below), via an import alias, or via plain-``import``-
plus-attribute-access.

Mirrors ``tests/unit/analyst_evaluation/test_isolation.py``'s AST-based, no-
execution-of-target-source technique (``ast.parse(source)`` + ``ast.walk``
over ``ast.Import``/``ast.ImportFrom``/``ast.Attribute`` nodes -- never
``importlib.import_module`` on a scanned target), extended from a single
module's source to a recursive, filesystem-driven sweep of two package
directories via ``pathlib.Path(...).rglob("*.py")`` (not
``pkgutil.walk_packages`` -- reading source text directly and never
importing the scanned target guarantees zero import-time risk regardless
of any dependency-declaration change, and reaches the nested
``app/analyst/providers/`` subpackage, whose ``anthropic.py`` imports the
``anthropic`` SDK at module top level).

Pure AST inspection of import statements only -- never a substring/regex
scan of arbitrary source text (a docstring/comment that merely *mentions*
one of these forbidden names can never trip this test).

**Disclosed, accepted, non-blocking residual limitation** (not fixed by
this test, per this task's own planning record): ``app/api/v1/deps.py``
exposes equivalent write-path capability under different names
(``ReviewRepositoryDep``, ``get_complete_assessment_review_service``,
``CompleteAssessmentReviewServiceDep``); a hypothetical
``from app.api.v1.deps import get_complete_assessment_review_service``
inside a scanned package would evade this literal-name AST scan entirely.
This is a general limitation of any literal-name scan, not a specific
oversight -- disclosed here so a future reader does not mistake this test
for an exhaustive proof of the human-authority boundary rather than the
mechanical, import-statement-level guard it actually is.
"""

import ast
from pathlib import Path

_ANALYST_PACKAGE_DIR = Path(__file__).resolve().parents[2] / "app" / "analyst"
_ANALYST_EVALUATION_PACKAGE_DIR = (
    Path(__file__).resolve().parents[2] / "app" / "analyst_evaluation"
)

# Rules 1-3 (module-path form): the imported dotted module name must never
# equal, or be a "."-prefixed extension of, one of these three targets.
_FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = (
    "app.review.workflow",
    "app.orchestration.pipeline",
    "app.services.reviews",
)

# Rule 4: a forbidden-symbol set, checked independently of node.module --
# this is what closes the real re-export gap `architecture-reviewer` found
# (app/review/__init__.py, app/orchestration/__init__.py,
# app/services/__init__.py, and app/repositories/__init__.py each
# re-export one of these names directly), and is also what the
# supplementary ast.Attribute check (below) reuses for plain-`import`
# attribute-access evasion.
_FORBIDDEN_SYMBOL_NAMES: frozenset[str] = frozenset(
    {"ReviewRepository", "submit_review", "review_assessment", "CompleteAssessmentReview"}
)

# Plain-`import` targets whose presence additionally triggers the
# supplementary ast.Attribute scan (the ImportFrom form of each of these is
# already fully covered by rule 4 above).
_SUPPLEMENTARY_ATTRIBUTE_IMPORT_MODULES: frozenset[str] = frozenset(
    {
        "app.repositories",
        "app.repositories.interfaces",
        "app.review",
        "app.orchestration",
        "app.services",
    }
)


def _matches_forbidden_module_prefix(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in _FORBIDDEN_MODULE_PREFIXES
    )


def find_forbidden_import_violations(source: str) -> list[str]:
    """Pure-AST detection of the four forbidden human-review-write-path
    import targets in ``source``. Returns a list of human-readable
    violation descriptions -- empty if none are found. Never executes or
    imports ``source``; never inspects anything other than
    ``ast.Import``/``ast.ImportFrom``/``ast.Attribute`` node structure (so a
    docstring/comment/string literal that merely mentions a forbidden name
    can never trigger a false positive)."""
    tree = ast.parse(source)
    violations: list[str] = []
    plain_imported_modules: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                plain_imported_modules.add(alias.name)
                if _matches_forbidden_module_prefix(alias.name):
                    violations.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module_name = node.module
            if module_name is not None and _matches_forbidden_module_prefix(module_name):
                violations.append(f"from {module_name} import ...")
            for alias in node.names:
                # Combined-qualified-name fallback: `from app.review import
                # workflow` reconstructs to `app.review.workflow`, which
                # rule 1's direct node.module check alone would miss.
                if module_name is not None:
                    combined_name = f"{module_name}.{alias.name}"
                    if _matches_forbidden_module_prefix(combined_name):
                        violations.append(f"from {module_name} import {alias.name}")
                # Rule 4: check alias.name (the original, pre-rename
                # symbol), never alias.asname -- an alias only relabels the
                # local binding and must not evade detection.
                if alias.name in _FORBIDDEN_SYMBOL_NAMES:
                    violations.append(f"from {module_name} import {alias.name}")

    # Supplementary ast.Attribute check: only when a plain `import` of one
    # of the four package roots is present in this same file (the
    # `ImportFrom` form is already fully covered by rule 4 above).
    if plain_imported_modules & _SUPPLEMENTARY_ATTRIBUTE_IMPORT_MODULES:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_SYMBOL_NAMES:
                violations.append(f"attribute access .{node.attr}")

    return violations


# --- Required nine-case self-test matrix of the detector's own logic ------
# (§8F.6: one positive fixture was materially insufficient assurance for
# this exact hand-rolled AST logic -- round 1 of architecture-reviewer's
# review found a real false-negative bug in it.) Each case is run directly
# through `find_forbidden_import_violations`, the same helper the
# production sweep below uses.
_SELF_TEST_CASES: tuple[tuple[str, str, bool], ...] = (
    (
        "rule 1, direct ast.Import form",
        "import app.review.workflow\n",
        True,
    ),
    (
        "rule 1, direct ast.ImportFrom form",
        "from app.review.workflow import submit_review\n",
        True,
    ),
    (
        "rule 1, combined-qualified-name fallback",
        "from app.review import workflow\n",
        True,
    ),
    (
        "rule 2, direct ast.Import form (app.orchestration.pipeline)",
        "import app.orchestration.pipeline\n",
        True,
    ),
    (
        "rule 2, combined-qualified-name fallback (app.orchestration.pipeline)",
        "from app.orchestration import pipeline\n",
        True,
    ),
    (
        "rule 3, direct ast.Import form (app.services.reviews)",
        "import app.services.reviews\n",
        True,
    ),
    (
        "rule 3, combined-qualified-name fallback (app.services.reviews)",
        "from app.services import reviews\n",
        True,
    ),
    (
        "rule 4, direct name import (round-1 re-export gap): app.review.submit_review",
        "from app.review import submit_review\n",
        True,
    ),
    (
        "rule 4, direct name import: app.orchestration.review_assessment",
        "from app.orchestration import review_assessment\n",
        True,
    ),
    (
        "rule 4, direct name import: app.services.CompleteAssessmentReview",
        "from app.services import CompleteAssessmentReview\n",
        True,
    ),
    (
        "rule 4, direct name import: app.repositories.interfaces.ReviewRepository",
        "from app.repositories.interfaces import ReviewRepository\n",
        True,
    ),
    (
        "rule 4, alias-evasion resistance (keys on alias.name, never alias.asname)",
        "from app.services import CompleteAssessmentReview as CAR\n",
        True,
    ),
    (
        "supplementary ast.Attribute check: plain import + attribute access",
        "import app.review\nx = app.review.submit_review\n",
        True,
    ),
    (
        "true negative: benign, realistic import block",
        (
            "from app.schemas.analyst import AnalystOutput\n"
            "from app.repositories.retrieval_interfaces import HumanReviewPacketRepository\n"
        ),
        False,
    ),
)


def test_forbidden_import_detector_self_test_matrix() -> None:
    for description, source, expected_flagged in _SELF_TEST_CASES:
        violations = find_forbidden_import_violations(source)
        is_flagged = bool(violations)
        assert is_flagged == expected_flagged, (
            f"case {description!r}: expected flagged={expected_flagged}, "
            f"got flagged={is_flagged} (violations={violations}) for source {source!r}"
        )


# --- Production sweep: real app/analyst/** and app/analyst_evaluation/** --


def _iter_scanned_source_files() -> list[Path]:
    files: list[Path] = []
    for package_dir in (_ANALYST_PACKAGE_DIR, _ANALYST_EVALUATION_PACKAGE_DIR):
        files.extend(sorted(package_dir.rglob("*.py")))
    return files


def test_scanned_package_directories_exist_and_are_non_empty() -> None:
    """Guards against this test silently passing over zero files if either
    package directory is ever renamed or moved."""
    assert _ANALYST_PACKAGE_DIR.is_dir()
    assert _ANALYST_EVALUATION_PACKAGE_DIR.is_dir()
    assert _iter_scanned_source_files()


def test_analyst_and_analyst_evaluation_packages_never_import_human_review_write_path() -> None:
    """The actual Task 8F production assertion: sweep every ``.py`` file
    under ``app/analyst/`` (recursive, reaching ``app/analyst/providers/``)
    and ``app/analyst_evaluation/`` (recursive) and assert none of them trip
    any of the four detection rules above. Source is read via
    ``.read_text()`` and inspected via ``ast.parse()`` only -- never
    imported or executed."""
    violations_by_file: dict[str, list[str]] = {}
    for path in _iter_scanned_source_files():
        source = path.read_text(encoding="utf-8")
        violations = find_forbidden_import_violations(source)
        if violations:
            violations_by_file[str(path)] = violations

    assert not violations_by_file, (
        "machine-side package(s) under app/analyst/ or app/analyst_evaluation/ must never "
        f"import the human-review write path: {violations_by_file}"
    )
