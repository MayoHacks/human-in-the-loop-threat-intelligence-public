"""Bounded local CLI entry points for the Phase 4B training/model-governance
application services (ADR-0012 Section T; Task #6/#7).

First CLI in this repository. Every script here is plain stdlib
``argparse``: every argument is a UUID, a fixed enum-like choice
(``--backend``/``--algorithm-id``), or a short human-authored string
(``--actor``/``--rationale``/``--config-version``) -- never a file path, an
import string, a shell command, or a free-form hyperparameter dictionary.
See ``scripts._shared`` for the argument/backend/error-handling plumbing
every script shares.

``train_model.py``/``evaluate_model.py`` (Task #7) always write/read model
artifacts through the durable ``FilesystemArtifactStore``
(``app.config.get_artifact_root()``), never the in-memory,
test/development-only adapter -- unlike the read-only and lifecycle
scripts, which are meaningfully usable with ``--backend memory`` only for
local smoke-testing within one process invocation.
"""
