from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.audit.log import AuditLog
from app.audit.service import assessment_created_event
from app.schemas.audit import AuditEvent
from tests.unit.schemas.factories import SAMPLE_TIME, make_provenance


def _event() -> AuditEvent:
    return assessment_created_event(
        assessment_id=uuid4(),
        actor="rule-based-risk-model",
        occurred_at=SAMPLE_TIME,
        ruleset_version="ruleset-2026.1",
        provenance=make_provenance(),
    )


def test_audit_log_has_no_mutation_or_delete_path() -> None:
    log = AuditLog().appended(_event())
    assert not hasattr(log, "remove")
    assert not hasattr(log, "pop")
    assert not hasattr(log, "clear")
    with pytest.raises(ValidationError):
        log.events = ()


def test_appended_returns_new_log_leaving_original_untouched() -> None:
    empty = AuditLog()
    event = _event()
    populated = empty.appended(event)

    assert empty.events == ()
    assert populated.events == (event,)
    assert populated is not empty
