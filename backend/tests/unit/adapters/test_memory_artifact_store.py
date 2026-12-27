"""Unit tests for the non-durable, test/development-only
``InMemoryArtifactStore`` (ADR-0012 Task #5 artifact boundary)."""

import hashlib
from uuid import uuid4

import pytest

from app.adapters.memory_artifact_store import build_in_memory_artifact_store
from app.repositories.errors import ArtifactNotFoundError


async def test_write_returns_checksum_matching_the_exact_stored_bytes() -> None:
    store = build_in_memory_artifact_store()
    payload = b'{"a":1}'

    result = await store.write(uuid4(), payload)

    assert result.checksum == hashlib.sha256(payload).hexdigest()
    assert result.size_bytes == len(payload)


async def test_write_generates_an_internal_key_never_derived_from_caller_input() -> None:
    store = build_in_memory_artifact_store()
    training_run_id = uuid4()

    first = await store.write(training_run_id, b"payload-one")
    second = await store.write(training_run_id, b"payload-two")

    # Two writes for the same training_run_id never collide on key, and
    # the key is never just the raw training_run_id or payload content.
    assert first.artifact_key != second.artifact_key
    assert str(training_run_id) != first.artifact_key


async def test_written_payload_is_retrievable_before_discard() -> None:
    store = build_in_memory_artifact_store()
    payload = b"trusted-bytes"

    result = await store.write(uuid4(), payload)

    assert store.read_for_test(result.artifact_key) == payload


async def test_discard_removes_the_payload() -> None:
    store = build_in_memory_artifact_store()
    result = await store.write(uuid4(), b"trusted-bytes")

    await store.discard(result.artifact_key)

    assert store.read_for_test(result.artifact_key) is None


async def test_discard_is_idempotent_for_an_unknown_key() -> None:
    store = build_in_memory_artifact_store()
    # Never written, never present -- discard must not raise.
    await store.discard("never-written-key")


async def test_discard_twice_is_safe() -> None:
    store = build_in_memory_artifact_store()
    result = await store.write(uuid4(), b"trusted-bytes")

    await store.discard(result.artifact_key)
    await store.discard(result.artifact_key)  # must not raise

    assert store.read_for_test(result.artifact_key) is None


async def test_read_returns_the_written_payload() -> None:
    store = build_in_memory_artifact_store()
    payload = b"trusted-bytes"
    result = await store.write(uuid4(), payload)

    assert await store.read(result.artifact_key) == payload


async def test_read_raises_not_found_for_an_unknown_key() -> None:
    store = build_in_memory_artifact_store()
    with pytest.raises(ArtifactNotFoundError):
        await store.read("never-written-key")


async def test_read_raises_not_found_after_discard() -> None:
    store = build_in_memory_artifact_store()
    result = await store.write(uuid4(), b"trusted-bytes")
    await store.discard(result.artifact_key)

    with pytest.raises(ArtifactNotFoundError):
        await store.read(result.artifact_key)


async def test_two_stores_are_fully_isolated() -> None:
    first_store = build_in_memory_artifact_store()
    second_store = build_in_memory_artifact_store()

    result = await first_store.write(uuid4(), b"trusted-bytes")

    assert second_store.read_for_test(result.artifact_key) is None
