"""Records a human review disposition (APPROVED/MODIFIED/REJECTED/ESCALATED)
for one stored ``Assessment`` (Phase 8, ADR-0016, Task 8D).

A thin adapter over the existing, unmodified ``CompleteAssessmentReview``
application service (``app.services.reviews``) -- it does not construct a
``HumanReview`` itself, does not call ``app.review.workflow.submit_review()``
directly, does not auto-invoke ``SubmitAssessmentForReview``/
``StartAssessmentReview``, and does not infer a decision from any analyst
narrative or verification result. Handles exactly one assessment per
invocation; there is no batch/loop/CSV/directory mode.

A MODIFIED disposition requires ``--revised-assessment-file <path>``: a
local JSON file containing a complete domain ``Assessment`` payload (loaded
via ``json.loads`` and ``Assessment.model_validate`` -- never YAML/pickle/
eval, never a partial/patch object). An ESCALATED disposition requires
``--escalation-reason``. Neither flag is accepted for any other decision.
The revision's ``evidence_ids``/``subject_entity_ids``/``assessment_id``
invariants are enforced only by ``app.review.workflow.submit_review()``
(``InvalidAssessmentRevisionError`` otherwise) -- this script never
duplicates that check.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.complete_review --assessment-id <uuid> \\
        --reviewer-id <str> --decision approved --rationale <str> \\
        [--backend {memory,postgres}]

    python -m scripts.complete_review --assessment-id <uuid> \\
        --reviewer-id <str> --decision modified --rationale <str> \\
        --revised-assessment-file <path> [--backend {memory,postgres}]

    python -m scripts.complete_review --assessment-id <uuid> \\
        --reviewer-id <str> --decision escalated --rationale <str> \\
        --escalation-reason <str> [--backend {memory,postgres}]
"""

import argparse
import json
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from app.schemas.assessment import Assessment
from app.schemas.enums import ReviewStatus
from app.services.commands import CompleteAssessmentReviewCommand
from app.services.reviews import CompleteAssessmentReview
from scripts._shared import (
    add_backend_argument,
    build_clock,
    fail,
    open_phase5a_bundles,
    print_json_object,
    run,
    sanitize_validation_error,
)

# A local JSON revised-assessment file must not exceed this size, checked
# before any content is read into memory.
_MAX_REVISED_ASSESSMENT_FILE_BYTES = 1024 * 1024  # 1 MiB


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assessment-id", required=True, type=UUID)
    parser.add_argument(
        "--reviewer-id",
        required=True,
        help=(
            "Caller-supplied reviewer identifier; not verified or "
            "authenticated (see ADR-0009)."
        ),
    )
    parser.add_argument(
        "--decision",
        required=True,
        choices=("approved", "modified", "rejected", "escalated"),
    )
    parser.add_argument("--rationale", required=True)
    parser.add_argument("--reviewed-packet-id", type=UUID, default=None)
    parser.add_argument("--revised-assessment-file", type=Path, default=None)
    parser.add_argument("--escalation-reason", default=None)
    add_backend_argument(parser)
    return parser


def _load_revised_assessment(path: Path) -> Assessment:
    """Loads and validates a complete domain ``Assessment`` from a local
    JSON file: bounded size check, UTF-8 text read, JSON parse, then full
    Pydantic validation -- never YAML/pickle/eval, never a partial/patch
    object. Any failure is reported via ``fail(...)`` (exits ``1``), never
    printing the file's raw content. A ``pydantic.ValidationError`` is
    reported sanitized (``loc``/``msg``/``type`` only), never via raw
    ``str(exc)``, since pydantic's default ``__str__()`` would otherwise
    echo a caller-supplied field value verbatim."""
    try:
        size = path.stat().st_size
    except OSError as exc:
        fail("revised_assessment_file_invalid", str(exc))
    if size > _MAX_REVISED_ASSESSMENT_FILE_BYTES:
        fail(
            "revised_assessment_file_invalid",
            f"revised-assessment file exceeds the maximum allowed size of "
            f"{_MAX_REVISED_ASSESSMENT_FILE_BYTES} bytes.",
        )
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        fail("revised_assessment_file_invalid", str(exc))
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        fail("revised_assessment_file_invalid", str(exc))
    try:
        return Assessment.model_validate(parsed)
    except ValidationError as exc:
        fail("revised_assessment_file_invalid", sanitize_validation_error(exc))


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.decision == "modified":
        if args.revised_assessment_file is None:
            parser.error("--decision modified requires --revised-assessment-file")
    elif args.revised_assessment_file is not None:
        parser.error("--revised-assessment-file is only valid with --decision modified")

    if args.decision == "escalated":
        if args.escalation_reason is None:
            parser.error("--decision escalated requires --escalation-reason")
    elif args.escalation_reason is not None:
        parser.error("--escalation-reason is only valid with --decision escalated")

    revised_assessment: Assessment | None = None
    if args.revised_assessment_file is not None:
        revised_assessment = _load_revised_assessment(args.revised_assessment_file)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            service = CompleteAssessmentReview(
                bundles.main.assessments,
                bundles.main.reviews,
                bundles.main.audit,
                build_clock(),
                bundles.retrieval.human_review_packets,
            )
            command = CompleteAssessmentReviewCommand(
                assessment_id=args.assessment_id,
                reviewer_id=args.reviewer_id,
                decision=ReviewStatus(args.decision),
                rationale=args.rationale,
                revised_assessment=revised_assessment,
                escalation_reason=args.escalation_reason,
                reviewed_packet_id=args.reviewed_packet_id,
            )
            result = await service.execute(command)

            review = result.review
            print_json_object(
                review_id=str(review.review_id),
                assessment_id=str(review.assessment_id),
                reviewer_id=review.reviewer_id,
                decision=review.decision.value,
                rationale=review.rationale,
                reviewed_at=review.reviewed_at.isoformat(),
                escalation_reason=review.escalation_reason,
                reviewed_packet_id=(
                    str(review.reviewed_packet_id)
                    if review.reviewed_packet_id is not None
                    else None
                ),
                revised_assessment_id=(
                    str(review.revised_assessment.assessment_id)
                    if review.revised_assessment is not None
                    else None
                ),
                is_synthetic=review.is_synthetic,
            )

    run(_body)


if __name__ == "__main__":
    main()
