"""Phase 5A claim/citation/human-review-packet pure construction package
(ADR-0013, Task 5A-4B).

Every module here (``templates``, ``citation``, ``review_packet``) is pure
and no-I/O: each accepts only already-loaded domain objects (``EvidenceChunk``
/``EvidenceBundle``/``ExplanationPacket``/``Assessment``/``HumanReview``) as
plain arguments and imports no repository Protocol and no ``app.services``
module -- verified by
``backend/tests/unit/claims/test_architecture_boundary.py``. The one I/O
step this package's callers need (resolving a citation's ``chunk_id`` via
``EvidenceChunkRepository`` at claim-build time) happens in
``app.services.claims``, never here.
"""
