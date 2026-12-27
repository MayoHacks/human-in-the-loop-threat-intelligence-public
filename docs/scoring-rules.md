# Scoring rules

The Phase 2 risk scorer (`backend/app/scoring/rules.py::compute_assessment`)
is a pure, deterministic function: identical `event`/`evidence`/`entities`/
`ruleset` always produce an identical `risk_score`, `risk_tier`,
`risk_factors`, `confidence`, `uncertainty`, and `information_gaps` (only
`assessment_id` is fresh per call, like every other Phase 1 model). There is
no randomness and no wall-clock read -- `generated_at` is always
caller-supplied.

It never claims certainty: every `Assessment` it produces defaults to
`review_status=PENDING` and `human_approved=False` (both enforced at the
type level in `app.schemas.assessment`), and its `narrative` always ends
with an explicit statement that it is decision support requiring human
review, not a determination of fact.

## Ruleset

All tunable numbers live in `app.scoring.ruleset.RiskRuleset` -- a versioned,
frozen pydantic model -- rather than as inline constants in `rules.py`.
Swapping to a different `RiskRuleset` instance changes scoring behavior
without touching the scoring code. `DEFAULT_RULESET` (`version="ruleset-2026.1"`)
is the ruleset used unless a caller supplies another. Every value is an
arbitrary-but-documented academic choice, not derived from any real scoring
methodology -- consistent with the `RISK_TIER_*` constants in
`app.schemas.assessment`, which this scorer reuses unmodified rather than
redefining.

**Known limitation:** `EvidenceItem` (Phase 1) has no explicit polarity
field -- there is no way to record that a specific piece of evidence argues
*against* elevated risk, only how reliable it is (`reliability`) and how
well corroborated it is (`corroboration_status`). This scorer uses those two
fields as a proxy for positive/negative/contradictory evidence signal.

## Inputs considered

Only evidence linked to the event being scored is considered ("linked
evidence" = `evidence.observed_event_id == event.event_id`); entities are
resolved via `event.entity_ids` against whichever entity list the caller
passes in.

## Risk score

Computed additively, then clamped to `[0, 1]` and rounded to 3 decimal
places. Terms are applied in a fixed order:

1. **Base severity** -- `ruleset.category_base_severity[event.category]`.
   Every `EventCategory` must have an entry (`RiskRuleset` fails fast at
   construction otherwise).
2. **Affiliation adjustment** -- if any resolved subject entity has
   `AffiliationStance.ADVERSARIAL`, add `adversarial_affiliation_weight`
   (default `0.15`). Else, if every resolved entity is
   `AffiliationStance.FRIENDLY`, subtract `friendly_affiliation_discount`
   (default `0.10`).
3. **Corroboration bonus** -- if there is any linked evidence, add
   `corroborated_evidence_bonus * (corroborated_count / total)` (default
   bonus `0.15`), where "corroborated" means `CORROBORATED` or
   `PARTIALLY_CORROBORATED`.
4. **Contradiction penalty** -- subtract
   `contradicted_evidence_penalty * (contradicted_count / total)` (default
   penalty `0.20`).

Each nonzero term becomes one `RiskFactor` in `Assessment.risk_factors`, in
the same fixed order, with `weight = abs(contribution)` and a plain-language
`description` stating direction. Corroboration/contradiction factors carry
`supporting_evidence_ids` pointing at the specific evidence items that drove
them; the category and affiliation factors have none (they aren't
evidence-derived).

`risk_tier` is `app.schemas.assessment.risk_tier_for_score(risk_score)`,
reused unmodified from Phase 1.

## Confidence

The model's self-assessed certainty in its own score, driven by evidence
*quality and quantity* -- kept strictly separate from uncertainty:

```
confidence = base_confidence
           + confidence_per_high_reliability   * (# HIGH-reliability linked evidence)
           + confidence_per_medium_reliability * (# MEDIUM-reliability linked evidence)
           + confidence_corroborated_bonus     * (corroborated_count / total)   [if evidence exists]
           - confidence_contradiction_penalty  * (contradicted_count / total)   [if evidence exists]
           - confidence_missing_evidence_penalty                                [if no evidence at all]
```
clamped to `[0, 1]`, rounded to 3 decimals. `confidence.basis` is a fixed
template citing the evidence counts and reliability mix that produced it.

## Uncertainty

The irreducible ambiguity in the assessment, driven by *contradiction and
missing information* -- computed independently of confidence, using
different ruleset parameters:

```
uncertainty = base_uncertainty
            - uncertainty_reduction_per_corroborated * (corroborated_count / total)  [if evidence exists]
            + uncertainty_increase_per_contradicted  * (contradicted_count / total)  [if evidence exists]
            + uncertainty_increase_missing_evidence                                   [if no evidence at all]
            + uncertainty_increase_per_gap * (# information gaps)
```
clamped to `[0, 1]`. `uncertainty.level` is banded off this value by
`uncertainty_level_low_max` / `_moderate_max` / `_high_max` (defaults
`0.25`/`0.5`/`0.75`, mirroring the `RiskTier` bands but independently
configurable). Bounds are `risk_score ∓ (uncertainty * uncertainty_bound_spread_factor)`,
clamped to `[0, 1]` and rounded -- since the spread is always non-negative,
`lower_bound <= upper_bound` holds by construction, satisfying
`UncertaintyStatement`'s existing validator without any special-casing.

**Contradictory evidence increases uncertainty**: raising the contradicted
count, holding everything else fixed, strictly increases `uncertainty`,
which widens the bounds and (once a threshold is crossed) raises the level.
**Missing evidence reduces confidence and raises uncertainty**: an event
with no linked evidence gets a confidence penalty and an uncertainty bump,
both distinct, dedicated ruleset parameters from the contradiction terms
above.

## Information gaps

Structural checks, evaluated unconditionally (not part of the tunable
ruleset weights) and surfaced as `Assessment.information_gaps`:

| Condition | Gap text |
|---|---|
| No evidence linked to the event | "No evidence items are linked to this event." |
| Linked evidence exists, but none is HIGH/MEDIUM reliability | "No medium- or high-reliability evidence is available." |
| Event has no subject entities | "No subject entities are linked to this event." |
| Linked evidence exists, but all of it is UNCORROBORATED | "No evidence item has been corroborated." |
| An entity id on the event isn't resolvable in the supplied entity list | "Entity `{id}` referenced by the event could not be resolved." |

Each identified gap also contributes `uncertainty_increase_per_gap` to the
uncertainty calculation above.
