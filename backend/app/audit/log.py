from pydantic import BaseModel, ConfigDict, Field

from app.schemas.audit import AuditEvent


class AuditLog(BaseModel):
    """An append-only sequence of AuditEvent records.

    Frozen, and backed by a tuple rather than a list, so "append-only" is
    true by construction rather than by convention: there is no way to pop,
    reassign, or otherwise mutate an existing entry through this type.
    ``appended`` always returns a new AuditLog, leaving the original (and
    every event already in it) untouched.
    """

    model_config = ConfigDict(frozen=True)

    events: tuple[AuditEvent, ...] = Field(default_factory=tuple)

    def appended(self, event: AuditEvent) -> "AuditLog":
        return AuditLog(events=(*self.events, event))
