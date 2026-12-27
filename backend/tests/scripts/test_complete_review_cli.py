"""Tests for ``backend/scripts/complete_review.py`` (Phase 8, ADR-0016,
Task 8D) -- the first (and only) CLI entry point over
``app.services.reviews.CompleteAssessmentReview``.

Mirrors ``test_get_review_packet_cli_availability.py``'s established
convention: ``complete_review.main(argv)`` is invoked in-process (never a
subprocess), ``pytest.raises(SystemExit)`` asserts the exact exit code, and
seeding is done by monkeypatching ``scripts._shared``'s two module-level
in-memory bundle *builder* functions (``build_in_memory_repository_bundle``/
``build_in_memory_retrieval_repository_bundle``) to return a pre-seeded
bundle instance apiece -- never a real ``--backend memory`` invocation
(which would build a fresh, unseeded bundle scoped to that one call). Test
functions are plain, synchronous ``def``s (never ``async def``), since
``main()`` calls ``asyncio.run()`` internally and cannot be invoked from
within an already-running event loop.

Tests 5-8, 13-15, 17(c), and 21 invoke the real ``CompleteAssessmentReview``
-> ``review_assessment`` -> ``submit_review`` chain end-to-end against real
in-memory repositories -- nothing is mocked in those tests except which
bundle *instance* gets constructed, never how the service behaves.
"""

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.review.workflow import is_finalized
from app.schemas.assessment import Assessment
from app.schemas.enums import ReviewStatus
from app.schemas.review import HumanReview
from app.services.commands import CompleteAssessmentReviewCommand
from app.services.reviews import CompleteAssessmentReview
from scripts import complete_review
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory
from tests.unit.schemas.factories import make_assessment, make_human_review

_SYNTHETIC_REVIEWER = "synthetic-reviewer-01"

_SUCCESS_OUTPUT_KEYS = {
    "review_id",
    "assessment_id",
    "reviewer_id",
    "decision",
    "rationale",
    "reviewed_at",
    "escalation_reason",
    "reviewed_packet_id",
    "revised_assessment_id",
    "is_synthetic",
}


def _seed_main_bundle(
    monkeypatch: pytest.MonkeyPatch,
    assessment: Assessment,
    prior_reviews: tuple[HumanReview, ...] = (),
) -> InMemoryRepositoryBundle:
    """Builds and returns a fresh ``InMemoryRepositoryBundle`` pre-seeded
    with one ``Assessment`` (and, optionally, prior ``HumanReview`` rows),
    and monkeypatches ``scripts._shared.build_in_memory_repository_bundle``
    to return it -- mirroring
    ``test_get_review_packet_cli_availability.py``'s bundle-builder-swap
    technique."""
    bundle = build_in_memory_repository_bundle()

    async def _seed() -> None:
        await bundle.assessments.add(assessment)
        for review in prior_reviews:
            await bundle.reviews.add(review)

    asyncio.run(_seed())
    monkeypatch.setattr("scripts._shared.build_in_memory_repository_bundle", lambda: bundle)
    return bundle


def _use_empty_retrieval_bundle(
    monkeypatch: pytest.MonkeyPatch,
) -> InMemoryRetrievalRepositoryBundle:
    bundle = build_in_memory_retrieval_repository_bundle()
    monkeypatch.setattr(
        "scripts._shared.build_in_memory_retrieval_repository_bundle", lambda **_kwargs: bundle
    )
    return bundle


def _seed_packet(
    monkeypatch: pytest.MonkeyPatch,
    main_bundle: InMemoryRepositoryBundle,
    *,
    packet_assessment_id: UUID,
) -> UUID:
    """Seeds one ``HumanReviewPacket`` (via
    ``seed_human_review_packet_in_memory``'s ``packet_overrides`` mechanism)
    whose own ``assessment_id`` is ``packet_assessment_id``, and
    monkeypatches ``scripts._shared.build_in_memory_retrieval_repository_bundle``
    to return the retrieval bundle it was written into."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    packet_id = asyncio.run(
        seed_human_review_packet_in_memory(
            retrieval_bundle,
            main_bundle,
            packet_overrides={"assessment_id": packet_assessment_id},
        )
    )
    monkeypatch.setattr(
        "scripts._shared.build_in_memory_retrieval_repository_bundle",
        lambda **_kwargs: retrieval_bundle,
    )
    return packet_id


def _write_revised_assessment_file(
    tmp_path: Path, original: Assessment, *, overrides: dict[str, Any] | None = None
) -> Path:
    payload = make_assessment(
        evidence_ids=original.evidence_ids,
        subject_entity_ids=original.subject_entity_ids,
    ).model_dump(mode="json")
    payload.pop("assessment_id", None)
    if overrides:
        payload.update(overrides)
    path = tmp_path / "revised.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


# --- 1. structural: bounded arguments only ---------------------------------

_ALLOWED_DEST_NAMES = {
    "assessment_id",
    "reviewer_id",
    "decision",
    "rationale",
    "reviewed_packet_id",
    "revised_assessment_file",
    "escalation_reason",
    "backend",
}


def test_complete_review_exposes_only_bounded_arguments() -> None:
    parser = complete_review.build_parser()
    dest_names = {action.dest for action in parser._actions if action.dest != "help"}
    assert dest_names == _ALLOWED_DEST_NAMES

    by_dest = {action.dest: action for action in parser._actions}
    assert by_dest["decision"].choices == ("approved", "modified", "rejected", "escalated")
    assert by_dest["assessment_id"].type is UUID
    assert by_dest["reviewed_packet_id"].type is UUID
    assert by_dest["backend"].choices == ("memory", "postgres")


# --- 2. no forbidden imports -------------------------------------------------


def test_no_complete_review_module_imports_pickle_joblib_or_subprocess() -> None:
    source_path = complete_review.__file__
    assert source_path is not None
    source = Path(source_path).read_text(encoding="utf-8")
    for forbidden in ("import pickle", "import joblib", "import subprocess", "os.system"):
        assert forbidden not in source


# --- 3. no direct HumanReview construction / no submit_review import --------


def test_complete_review_never_constructs_human_review_or_imports_submit_review() -> None:
    """Narrow, script-local proxy for Task 8F's full architecture-boundary
    test -- checks the actual construction/import/call syntax of every
    non-docstring source line, not the prose describing why they are
    absent (this module's own docstring legitimately mentions
    ``submit_review()`` by name as documentation)."""
    import ast

    source_path = complete_review.__file__
    assert source_path is not None
    lines = Path(source_path).read_text(encoding="utf-8").splitlines()
    tree = ast.parse("\n".join(lines))
    docstring_node = tree.body[0]
    assert isinstance(docstring_node, ast.Expr)
    start = docstring_node.lineno - 1
    end = docstring_node.end_lineno if docstring_node.end_lineno is not None else start + 1
    code_only = "\n".join(lines[:start] + lines[end:])
    assert "HumanReview(" not in code_only
    assert "submit_review" not in code_only


# --- 4. no analyst/verifier imports ------------------------------------------


def test_complete_review_never_imports_analyst_or_evaluation_packages() -> None:
    source_path = complete_review.__file__
    assert source_path is not None
    source = Path(source_path).read_text(encoding="utf-8")
    assert "app.analyst" not in source
    assert "app.analyst_evaluation" not in source


# --- 5-8. happy paths ---------------------------------------------------------


def test_approved_happy_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "approved",
            "--rationale",
            "Fixture approval rationale.",
        ]
    )

    body = json.loads(capsys.readouterr().out)
    assert set(body.keys()) == _SUCCESS_OUTPUT_KEYS
    assert body["assessment_id"] == str(assessment.assessment_id)
    assert body["reviewer_id"] == _SYNTHETIC_REVIEWER
    assert body["decision"] == "approved"
    assert body["escalation_reason"] is None
    assert body["reviewed_packet_id"] is None
    assert body["revised_assessment_id"] is None
    assert body["is_synthetic"] is True

    persisted = asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id))
    assert len(persisted) == 1
    assert persisted[0].decision == ReviewStatus.APPROVED
    assert str(persisted[0].review_id) == body["review_id"]


def test_rejected_happy_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "rejected",
            "--rationale",
            "Fixture rejection rationale.",
        ]
    )

    body = json.loads(capsys.readouterr().out)
    assert body["decision"] == "rejected"
    persisted = asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id))
    assert len(persisted) == 1
    assert persisted[0].decision == ReviewStatus.REJECTED


def test_modified_happy_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)
    revised_file = _write_revised_assessment_file(tmp_path, assessment)

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "modified",
            "--rationale",
            "Fixture modification rationale.",
            "--revised-assessment-file",
            str(revised_file),
        ]
    )

    body = json.loads(capsys.readouterr().out)
    assert body["decision"] == "modified"
    assert body["revised_assessment_id"] is not None

    persisted = asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id))
    assert len(persisted) == 1
    assert persisted[0].decision == ReviewStatus.MODIFIED
    assert persisted[0].revised_assessment is not None
    assert str(persisted[0].revised_assessment.assessment_id) == body["revised_assessment_id"]


def test_escalated_happy_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "escalated",
            "--rationale",
            "Fixture escalation rationale.",
            "--escalation-reason",
            "Needs a second opinion.",
        ]
    )

    body = json.loads(capsys.readouterr().out)
    assert body["decision"] == "escalated"
    assert body["escalation_reason"] == "Needs a second opinion."

    persisted = asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id))
    assert len(persisted) == 1
    assert is_finalized(persisted) is False


# --- 9-11. required-argument / UUID validation -------------------------------


def test_rationale_required() -> None:
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(uuid4()),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
            ]
        )
    assert exc_info.value.code == 2


def test_reviewer_id_required() -> None:
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(uuid4()),
                "--decision",
                "approved",
                "--rationale",
                "Fixture rationale.",
            ]
        )
    assert exc_info.value.code == 2


def test_assessment_id_invalid_uuid() -> None:
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                "not-a-uuid",
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture rationale.",
            ]
        )
    assert exc_info.value.code == 2


# --- 13. valid --reviewed-packet-id propagates -------------------------------


def test_reviewed_packet_id_propagates(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    packet_id = _seed_packet(
        monkeypatch, bundle, packet_assessment_id=assessment.assessment_id
    )

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "approved",
            "--rationale",
            "Fixture approval rationale.",
            "--reviewed-packet-id",
            str(packet_id),
        ]
    )

    body = json.loads(capsys.readouterr().out)
    assert body["reviewed_packet_id"] == str(packet_id)
    persisted = asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id))
    assert persisted[0].reviewed_packet_id == packet_id


# --- 14. nonexistent packet id -----------------------------------------------


def test_nonexistent_reviewed_packet_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture approval rationale.",
                "--reviewed-packet-id",
                str(uuid4()),
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "record_not_found"
    assert asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id)) == []


# --- 15. ownership mismatch ---------------------------------------------------


def test_reviewed_packet_ownership_mismatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    packet_id = _seed_packet(monkeypatch, bundle, packet_assessment_id=uuid4())

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture approval rationale.",
                "--reviewed-packet-id",
                str(packet_id),
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "reviewed_packet_ownership_error"
    assert asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id)) == []


# --- 16. MODIFIED missing --revised-assessment-file --------------------------


def test_modified_missing_revised_assessment_file() -> None:
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(uuid4()),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "modified",
                "--rationale",
                "Fixture rationale.",
            ]
        )
    assert exc_info.value.code == 2


# --- 17. invalid revised-assessment file, three sub-cases --------------------


def test_revised_assessment_file_malformed_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)
    bad_file = tmp_path / "revised.json"
    bad_file.write_text("{not valid json", encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "modified",
                "--rationale",
                "Fixture rationale.",
                "--revised-assessment-file",
                str(bad_file),
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "revised_assessment_file_invalid"


def test_revised_assessment_file_fails_assessment_validation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)
    revised_file = _write_revised_assessment_file(
        tmp_path, assessment, overrides={"risk_score": 5.0}
    )

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "modified",
                "--rationale",
                "Fixture rationale.",
                "--revised-assessment-file",
                str(revised_file),
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "revised_assessment_file_invalid"


def test_revised_assessment_file_invalid_revision_evidence_mismatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assessment = make_assessment(evidence_ids=[uuid4()], subject_entity_ids=[uuid4()])
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)
    # Deliberately mismatched evidence_ids -- proves the CLI does not
    # duplicate InvalidAssessmentRevisionError's own check.
    payload = make_assessment(
        evidence_ids=[uuid4()],
        subject_entity_ids=assessment.subject_entity_ids,
    ).model_dump(mode="json")
    payload.pop("assessment_id", None)
    revised_file = tmp_path / "revised.json"
    revised_file.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "modified",
                "--rationale",
                "Fixture rationale.",
                "--revised-assessment-file",
                str(revised_file),
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "invalid_assessment_revision"
    assert asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id)) == []


# --- 18. --revised-assessment-file with non-modified decision ----------------


def test_revised_assessment_file_with_non_modified_decision(tmp_path: Path) -> None:
    revised_file = tmp_path / "revised.json"
    revised_file.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(uuid4()),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture rationale.",
                "--revised-assessment-file",
                str(revised_file),
            ]
        )
    assert exc_info.value.code == 2


# --- 19. ESCALATED missing --escalation-reason --------------------------------


def test_escalated_missing_escalation_reason() -> None:
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(uuid4()),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "escalated",
                "--rationale",
                "Fixture rationale.",
            ]
        )
    assert exc_info.value.code == 2


# --- 20. --escalation-reason with non-escalated decision ---------------------


def test_escalation_reason_with_non_escalated_decision() -> None:
    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(uuid4()),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture rationale.",
                "--escalation-reason",
                "Should not be allowed.",
            ]
        )
    assert exc_info.value.code == 2


# --- 21. finalized-assessment failure mapping ---------------------------------


def test_finalized_assessment_rejects_second_review(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    prior_review = make_human_review(
        assessment_id=assessment.assessment_id,
        decision=ReviewStatus.APPROVED,
    )
    bundle = _seed_main_bundle(monkeypatch, assessment, prior_reviews=(prior_review,))
    _use_empty_retrieval_bundle(monkeypatch)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "rejected",
                "--rationale",
                "Second attempt after finalization.",
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "assessment_already_finalized"
    assert len(asyncio.run(bundle.reviews.list_for_assessment(assessment.assessment_id))) == 1


# --- 22. successful output is exactly the documented schema ------------------


def test_successful_output_key_set_is_exact(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "approved",
            "--rationale",
            "Fixture approval rationale.",
        ]
    )
    body = json.loads(capsys.readouterr().out)
    assert set(body.keys()) == _SUCCESS_OUTPUT_KEYS
    assert "claims" not in body
    assert "citations" not in body
    assert "packet" not in body


# --- 23. exactly one new audit event ------------------------------------------


def test_no_duplicate_audit_append(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    bundle = _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    before = asyncio.run(bundle.audit.list_for_subject(assessment.assessment_id))
    assert before == []

    complete_review.main(
        [
            "--assessment-id",
            str(assessment.assessment_id),
            "--reviewer-id",
            _SYNTHETIC_REVIEWER,
            "--decision",
            "approved",
            "--rationale",
            "Fixture approval rationale.",
        ]
    )
    capsys.readouterr()

    after = asyncio.run(bundle.audit.list_for_subject(assessment.assessment_id))
    assert len(after) == 1


# --- 25. internal-error fallback ----------------------------------------------


def test_internal_error_fallback_never_leaks_exception_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    async def _boom(
        self: CompleteAssessmentReview, command: CompleteAssessmentReviewCommand
    ) -> None:
        raise Exception("boom")

    monkeypatch.setattr(CompleteAssessmentReview, "execute", _boom)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture approval rationale.",
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "internal_error"
    assert "boom" not in error["message"]


# --- 27. sanitized ValidationError / revised_assessment_file_invalid ---------


_CREDENTIAL_SENTINEL = "password: synthetic-sentinel-value"


def test_revised_assessment_file_sanitizes_validation_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)
    revised_file = _write_revised_assessment_file(
        tmp_path, assessment, overrides={"narrative": _CREDENTIAL_SENTINEL}
    )

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "modified",
                "--rationale",
                "Fixture rationale.",
                "--revised-assessment-file",
                str(revised_file),
            ]
        )
    assert exc_info.value.code == 1
    raw_err = capsys.readouterr().err
    error = json.loads(raw_err)
    assert error["error"] == "revised_assessment_file_invalid"
    assert "input_value=" not in raw_err
    assert _CREDENTIAL_SENTINEL not in raw_err
    for entry in json.loads(error["message"]):
        assert set(entry.keys()) == {"loc", "msg", "type"}


def test_rationale_sanitizes_validation_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                _CREDENTIAL_SENTINEL,
            ]
        )
    assert exc_info.value.code == 1
    raw_err = capsys.readouterr().err
    error = json.loads(raw_err)
    assert error["error"] == "validation_error"
    assert "input_value=" not in raw_err
    assert _CREDENTIAL_SENTINEL not in raw_err
    for entry in json.loads(error["message"]):
        assert set(entry.keys()) == {"loc", "msg", "type"}


# --- 28. ReviewedPacketRepositoryUnavailableError mapping (unreachable via
#         real CLI wiring; test-auditor finding) -----------------------------


def test_reviewed_packet_repository_unavailable_mapping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.repositories.errors import ReviewedPacketRepositoryUnavailableError

    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    async def _raise(
        self: CompleteAssessmentReview, command: CompleteAssessmentReviewCommand
    ) -> None:
        raise ReviewedPacketRepositoryUnavailableError("unreachable via real wiring")

    monkeypatch.setattr(CompleteAssessmentReview, "execute", _raise)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture approval rationale.",
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "reviewed_packet_repository_unavailable"


# --- 29. NonMonotonicReviewTimestampError mapping (unreachable via real
#         CLI timing; test-auditor finding) -----------------------------------


def test_non_monotonic_review_timestamp_mapping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.review.errors import NonMonotonicReviewTimestampError

    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    async def _raise(
        self: CompleteAssessmentReview, command: CompleteAssessmentReviewCommand
    ) -> None:
        raise NonMonotonicReviewTimestampError("unreachable via real CLI timing")

    monkeypatch.setattr(CompleteAssessmentReview, "execute", _raise)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture approval rationale.",
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "non_monotonic_review_timestamp"


# --- 30. TerminalReviewConflictError mapping (Task 9C, ADR-0017 D2;
#         unreachable via a real single-process CLI invocation -- this is
#         the database-layer concurrent-completion race loser) -------------


def test_terminal_review_conflict_error_mapping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.repositories.errors import TerminalReviewConflictError

    assessment = make_assessment()
    _seed_main_bundle(monkeypatch, assessment)
    _use_empty_retrieval_bundle(monkeypatch)

    async def _raise(
        self: CompleteAssessmentReview, command: CompleteAssessmentReviewCommand
    ) -> None:
        raise TerminalReviewConflictError("unreachable via a real single-process CLI invocation")

    monkeypatch.setattr(CompleteAssessmentReview, "execute", _raise)

    with pytest.raises(SystemExit) as exc_info:
        complete_review.main(
            [
                "--assessment-id",
                str(assessment.assessment_id),
                "--reviewer-id",
                _SYNTHETIC_REVIEWER,
                "--decision",
                "approved",
                "--rationale",
                "Fixture approval rationale.",
            ]
        )
    assert exc_info.value.code == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "terminal_review_conflict"


# --- 31. --reviewer-id help text states unauthenticated status --------------


def test_reviewer_id_help_states_not_authenticated() -> None:
    parser = complete_review.build_parser()
    by_dest = {action.dest: action for action in parser._actions}
    help_text = (by_dest["reviewer_id"].help or "").lower()
    assert "not verified" in help_text or "not authenticated" in help_text
