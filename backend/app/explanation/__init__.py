"""Phase 5A deterministic-explanation package (ADR-0013, Task 5A-4A).

Pure, no-I/O, mirroring ``app.evaluation.metrics``'s stdlib-only
convention: every function here operates on already-loaded/already-
computed values, with **zero imports from ``app.services`` or any
I/O-facing module**. All I/O (artifact loading, repository resolution)
happens in ``app.services.explanation`` instead -- see that module's
docstring for the full split rationale (resolves architecture-reviewer
finding AR-1). This boundary is covered by a dedicated architecture-
boundary test scanning this package for any ``app.services`` import.

- ``logistic_explainer.py``: ``compute_explanation(detail) ->
  LogisticExplanation`` for the logistic-regression family.
- ``rules_explainer.py``: ``compute_rule_explanation(assessment) ->
  RuleBasedExplanation`` for the deterministic-rules family.
- ``packet.py``: assembles either pure computation result into the
  persisted, kind-tagged ``ExplanationPacket`` aggregate plus exactly one
  ordered child-record family.

No natural-language generation anywhere in this package: every piece of
generated text is built exclusively from a fixed, checked-in template set
with only numeric-value/feature-name/enum substitution.
"""
