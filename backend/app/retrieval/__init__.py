"""Phase 5A retrieval package (ADR-0013).

Task 5A-1 delivered deterministic, pure, no-I/O chunking (``chunking.py``).
Task 5A-3 fulfills the remaining ADR-0003 reservation: the ``Retriever``
protocol (``interfaces.py``), deterministic query construction
(``query.py``), text normalization/tokenization (``normalization.py``), and
the BM25-style lexical ranker plus its sole ``Retriever`` implementation,
``LexicalRetriever`` (``lexical.py``).
"""
