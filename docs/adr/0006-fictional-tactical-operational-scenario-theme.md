# 0006. Bounded fictional tactical/operational scenario theme

## Status

Accepted

## Context

Phase 1's synthetic-data generator needs a thematic flavor for its
fictional entities and scenarios. The project's title and purpose
("Predictive Threat Intelligence," analyst review, escalation authority)
point toward a defense/intelligence-analysis-adjacent demonstration, not a
purely corporate-security one. The project owner chose a bounded fictional
tactical/operational security theme over a civilian/corporate-only
alternative, so this decision -- and its mandatory boundaries -- is
recorded here rather than left implicit in generator code.

## Decision

The synthetic-data generator models a fictional command-post/
intelligence-analysis environment: fictional friendly, adversarial,
neutral, and unknown actors; fictional military-style organizations,
task forces, installations, and operational areas; movement/posture/
readiness indicators; communications degradation; cyber incidents
affecting fictional operational systems; logistics disruption; deception
indicators and conflicting evidence; and escalation-risk monitoring. The
ten default `EventCategory` values (see `backend/app/schemas/enums.py`)
mirror this theme directly: force-protection anomaly, contested logistics,
communications degradation, cyber-enabled operational disruption,
suspicious movement/posture change, infrastructure interruption,
coordinated multi-domain indicators, deception/conflicting evidence,
escalation-risk monitoring, and incomplete-information assessment.

**Mandatory boundaries, enforced by construction (not left to convention):**

- Every entity, place, system, and identifier is invented
  (`backend/synthetic_data/generators/name_pools.py`). None resembles, and
  none should be edited to resemble, any real person, government,
  military unit, organization, conflict, installation, vulnerability, or
  operational plan.
- The generator has no LLM and no free-form text generation: every
  narrative comes from a fixed, hand-authored template set
  (`text_templates.py`), reviewed for compliance at authoring/merge time,
  not filtered at runtime.
- Templates are descriptive and analytical, never prescriptive. None may
  contain attack plans, targeting packages, weapons-employment
  instructions, exploitation procedures, sabotage instructions, or any
  recommendation of autonomous engagement, targeting, or response --
  `backend/tests/security/test_theming_boundaries.py` checks generated
  output against a keyword denylist as an automated backstop to this
  human review.
- Every generated `Assessment` is decision support only:
  `human_approved: Literal[False]` and `review_status` defaults to
  `PENDING`; the generator never constructs a `HumanReview`. Human
  operators retain all interpretation, escalation, and response authority.
- Evidence, model inference (`Assessment`), uncertainty
  (`UncertaintyStatement`), and human-approved conclusions (`HumanReview`)
  remain separate, independently queryable model types at every stage.

## Consequences

- The demonstration reads as a fictional command-post/analyst environment,
  which fits the project's stated purpose more directly than a
  civilian-only theme would have.
- Compliance with the mandatory boundaries above depends on template and
  name-pool review at merge time, since there is no LLM output to filter
  at runtime in this phase. This changes if a future phase introduces
  LLM-based narrative generation -- that would require new runtime
  safeguards, out of scope for Phase 1.
- `docs/safety-and-scope.md` is updated with a corresponding "Scenario
  theming boundaries" section so this decision is durable and visible
  outside of ADR history.
