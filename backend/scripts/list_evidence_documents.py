"""Lists every ``EvidenceDocument`` belonging to one evidence corpus
(ADR-0013, Task 5A-5) -- read-only, via ``ListEvidenceDocuments``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.list_evidence_documents --evidence-corpus-id <uuid> \\
        [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.evidence_corpus import ListEvidenceDocuments
from scripts._shared import add_backend_argument, open_phase5a_bundles, print_json, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-corpus-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            service = ListEvidenceDocuments(bundles.retrieval.evidence_documents)
            documents = await service.execute(args.evidence_corpus_id)
            print_json(documents)

    run(_body)


if __name__ == "__main__":
    main()
