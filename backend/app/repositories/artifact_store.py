"""Trusted model-artifact storage protocol (ADR-0012 Section L; Task #5
artifact boundary; Task #7 durable-store/loader boundary).

This module defines only the seam a caller (``app.services.training
.StartTrainingRun`` for writes; ``app.services.artifact_loader
.TrustedArtifactLoader`` for reads) depends on via constructor injection,
so a concrete implementation can be swapped in without changing either
caller at all. Two implementations exist: ``app.adapters
.memory_artifact_store.InMemoryArtifactStore`` (non-durable, test/
development only) and ``app.adapters.filesystem_artifact_store
.FilesystemArtifactStore`` (durable, the default runtime adapter).

``write``/``discard`` is a stage-then-compensate pair, not a plain
one-way write: if a caller's surrounding persistence subsequently fails
after a successful ``write``, it calls ``discard(artifact_key)`` to
attempt cleanup (see ``StartTrainingRun``'s sequencing). ``read`` is the
only way ``TrustedArtifactLoader`` ever obtains artifact bytes -- it is
always called with an ``artifact_key`` read back from a registered
``ModelArtifactRecord``, never a caller-supplied path. Neither method
implies any particular durability guarantee -- that is entirely a property
of the concrete implementation wired in.
"""

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ArtifactWriteResult(BaseModel):
    """What a successful ``ArtifactStore.write`` call reports back.

    ``artifact_key`` is an opaque, store-internal identifier -- generated
    by the store itself, never a caller-supplied filesystem path -- that a
    later ``discard`` call (or, in a future task, artifact loading) uses to
    address this same artifact again. ``checksum`` is the SHA-256 hex
    digest the store computed over the exact bytes it persisted; a caller
    that separately computed its own checksum over the payload it sent
    must compare the two and treat any mismatch as a verification failure,
    never silently trust one or the other alone.
    """

    model_config = ConfigDict(frozen=True)

    artifact_key: str = Field(min_length=1)
    checksum: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)


class ArtifactStore(Protocol):
    """Writes, reads, and discards trusted model-artifact bytes.

    ``write`` never accepts or returns a caller-supplied filesystem path --
    ``training_run_id`` is a hint the implementation may use when deriving
    its own internally-generated ``artifact_key``, not a location the
    caller controls. ``discard`` is idempotent: discarding an
    already-discarded or never-written key is a no-op, never an error, so
    a compensating cleanup call is always safe to attempt. ``read`` takes
    only an ``artifact_key`` an implementation itself previously returned
    from ``write`` (in practice, one read back from a registered
    ``ModelArtifactRecord``) -- never a raw filesystem path or anything
    else a caller invents; raises ``app.repositories.errors
    .ArtifactNotFoundError`` if no artifact exists for that key.
    """

    async def write(self, training_run_id: UUID, payload: bytes) -> ArtifactWriteResult: ...

    async def read(self, artifact_key: str) -> bytes: ...

    async def discard(self, artifact_key: str) -> None: ...
