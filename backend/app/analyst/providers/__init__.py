"""Phase 6 ``AnalystModelProvider`` implementations (ADR-0014).

``deterministic_template.py`` (Task 6B) is the credential-free, network-free
default provider. ``anthropic.py`` (Task 6F) is the real, network-calling
provider -- the only module in this codebase that imports the ``anthropic``
SDK; no other module anywhere in this codebase (this package's own
``__init__.py`` included) ever imports it.
"""
