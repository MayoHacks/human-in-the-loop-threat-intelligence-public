"""In-memory ``ArtifactStore`` adapter (ADR-0012 Task #5 artifact boundary).

**Test/development adapter only -- never wired as the default runtime
artifact store.** Bytes live only in an in-process ``dict``; nothing here
is durable, nothing survives process restart, and nothing touches a
filesystem. A later task's real, durable, filesystem-backed
``ArtifactStore`` implementation is swapped in via dependency injection
without any caller (``app.services.training.StartTrainingRun``) changing
at all -- that later adapter satisfies the exact same
``app.repositories.artifact_store.ArtifactStore`` Protocol this one does.

``artifact_key`` is always generated internally (``uuid4().hex``, never
derived from caller input) -- callers never choose or influence the key a
payload is stored under.
"""

import hashlib
from uuid import UUID, uuid4

from app.repositories.artifact_store import ArtifactWriteResult
from app.repositories.errors import ArtifactNotFoundError


class InMemoryArtifactStore:
    """Non-durable, in-process ``ArtifactStore`` -- test/development only."""

    def __init__(self) -> None:
        self._payloads: dict[str, bytes] = {}

    async def write(self, training_run_id: UUID, payload: bytes) -> ArtifactWriteResult:
        artifact_key = f"{training_run_id}/{uuid4().hex}"
        self._payloads[artifact_key] = payload
        checksum = hashlib.sha256(payload).hexdigest()
        return ArtifactWriteResult(
            artifact_key=artifact_key, checksum=checksum, size_bytes=len(payload)
        )

    async def read(self, artifact_key: str) -> bytes:
        try:
            return self._payloads[artifact_key]
        except KeyError:
            raise ArtifactNotFoundError(
                f"no artifact stored for artifact_key={artifact_key!r}"
            ) from None

    async def discard(self, artifact_key: str) -> None:
        self._payloads.pop(artifact_key, None)

    def read_for_test(self, artifact_key: str) -> bytes | None:
        """Test-only accessor -- not part of the ``ArtifactStore`` Protocol.

        Lets a test inspect what ``write`` stored (or confirm ``discard``
        removed it) without going through ``read``'s
        ``ArtifactNotFoundError``-raising contract."""
        return self._payloads.get(artifact_key)


def build_in_memory_artifact_store() -> InMemoryArtifactStore:
    """Construct a fresh ``InMemoryArtifactStore`` with independent, empty
    storage. Call this once per isolated unit of work (e.g. once per test)
    rather than sharing one store across callers that must not see each
    other's writes."""
    return InMemoryArtifactStore()
