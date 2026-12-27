# 0018. Define Phase 10 dashboard architecture and browser trust boundary

## Status

Accepted. This ADR records Task 10A — architecture, ADR, and browser
trust-boundary decisions for Phase 10 — following a dedicated planning
session that inspected the current repository state (no `frontend/`,
`web/`, `ui/`, or `dashboard/` directory; no `package.json`;
`backend/app/api/app.py`'s existing warning against adding CORS or an
authentication bypass without revisiting ADR-0009), the full existing API
surface (`backend/app/api/v1/routes/*.py`), and ADR-0009, ADR-0016, and
ADR-0017 before proposing anything. Per this repository's established
convention (ADR-0013 for Phase 5A, ADR-0014 for Phase 6, ADR-0016 for
Phase 8, ADR-0017 for Phase 9), this ADR is subject to sequential
read-only review for architecture, security, and test coverage before the user commits it. This ADR does
not itself authorize any task — each of Tasks
10B–10F requires its own approved plan before it starts begins.

## Context

Phase 9 (ADR-0017) closed with `human_reviews` database-level append-only
enforcement and terminal-review concurrency integrity both implemented.
`docs/roadmap.md`'s phase table has carried "Later phases | Frontend
analyst dashboard, MCP exposure | Not yet defined" since Phase 3's ADR-0009
split. `README.md`'s repository layout already lists `frontend/` —
"React/TypeScript analyst dashboard (added in a later phase)" — as a
documented future placeholder, never yet created. Phase 10 is that phase:
the project's first operator-facing frontend, and the first component that
runs as an untrusted browser client rather than a trusted local process or
test harness.

This is fully greenfield: no `frontend/`, `web/`, `ui/`, `dashboard/`,
`static/`, or `templates/` directory exists anywhere in the repository; no
`package.json`, `vite.config.*`, or `tsconfig*.json` exists anywhere.
`docs/api-v1.md` currently states the API "has no authentication, no CORS
policy, and is not to be publicly bound, reverse-proxied, or tunnelled."
`backend/app/api/app.py` carries an explicit comment warning not to add
CORS middleware or an authentication bypass without first revisiting
ADR-0009.

ADR-0009 deferred authentication "to the dashboard phase, or any change
that makes the API reachable beyond the developer's machine, whichever
comes first." ADR-0016 D12 and ADR-0017 D8 both reaffirmed this trigger,
unweakened, while Phase 10 remained undefined. Phase 10 is the dashboard
phase — the trigger is now formally activated by this ADR (D4 below). This
does not mean authentication must be implemented before any dashboard code
exists; it means Phase 10 requires an explicit, documented decision about
what proceeds without it, which is what this ADR records.

A full inventory of the existing API surface
(`backend/app/api/v1/routes/*.py`) found 31 routes, of which exactly 8
mutate state: synthetic-event/evidence/entity ingestion (3, unrelated to
the dashboard), assessment creation (1, CLI/API-only, not dashboard scope),
the three review-lifecycle actions (`submit`, `reviews/start`, `reviews` —
the dashboard-relevant mutation surface), and one unrelated bounded
trusted-inference endpoint. Every other route (23) is `GET`-only. The
existing `GET /review-packets/{id}` route already composes packet + claims
+ citations + links + analyst-composition availability + current human
review into a single read — very close to an ideal dashboard-detail read
model already.

## Decision

Phase 10 — operator dashboard — is decomposed into six tasks: 10A (this
ADR — architecture, ADR, and browser trust-boundary decisions; no code),
10B (frontend scaffold, read-only shell, and the approved CORS
implementation), 10C (read-only assessment queue/detail), 10D
(evidence/analyst/verification/provenance views), 10E (gated
human-review mutation UI), 10F (accessibility/integration/closeout). See
D19 for the full sequencing statement and D9 for hard-gate treatment.

### D1 — Dashboard scope

Phase 10 introduces a synthetic, research-only operator dashboard. The
interface is not operational, not production-ready, not a targeting
system, not a command-and-control system, and not a surveillance system.
It is a browser-based read (and, in Task 10E, narrowly gated write) client
over the existing, unmodified backend API — it introduces no new domain
concept, no new authority, and no new data source. Every constraint in
`docs/safety-and-scope.md` applies to it exactly as it applies to every
other component in this repository.

### D2 — Frontend technology: React + TypeScript + Vite

Selected: React, TypeScript, and Vite as the build tool. Rationale:

- The frontend is fully greenfield — no existing frontend code, routing,
  or build tooling constrains this choice.
- `README.md`'s repository layout already anticipates "React/TypeScript
  analyst dashboard" as the intended direction; this ADR formalizes that
  existing documented expectation rather than introducing a new one.
- The dashboard has no SSR, SEO, or server-actions requirement — it is a
  local-development, single-operator client over a JSON API.
- React/TypeScript carries a mature, well-understood component and test
  ecosystem (React Testing Library, vitest) that suits a DTO-heavy,
  tab-structured read model well.
- Vite keeps the dependency footprint modest relative to a full framework,
  with fast local dev iteration.

**Next.js is explicitly rejected for the current scope** — not because it
is unsafe or generally unsuitable, but because its SSR/routing/
server-actions machinery solves problems this project does not have (no
SEO need, no server-rendered multi-tenant auth, added deployment
complexity disproportionate to a local-only capstone dashboard). This is a
scope-fit rejection, not a suitability judgment about Next.js in general.

### D3 — Frontend/backend topology

Local development runs two servers in two terminals:

- FastAPI (existing, unchanged): `127.0.0.1:8000`.
- Vite dev server (new, Task 10B): `127.0.0.1:5173`, the standard Vite
  default.

The frontend calls the API via an explicit base-URL configuration,
defaulting to `http://127.0.0.1:8000`. This ADR does not design a cloud
deployment topology or decide production hosting beyond what the two-
terminal local-development model requires; that is out of scope (D22).

### D4 — ADR-0009 authentication-trigger resolution

Phase 10 is the dashboard phase. ADR-0009's authentication-revisit trigger
— "the dashboard phase, or any change that makes the API reachable beyond
the developer's machine, whichever comes first" — is hereby formally
activated by this ADR.

**Decision:** a local-only, **read-only** dashboard (Tasks 10B–10D) may
proceed without implementing authentication. This is an explicit, bounded
decision, recorded here, not an accidental omission or a silent
continuation of ADR-0009's original deferral. It is justified because a
read-only dashboard adds no new mutation surface: the browser is simply
another local HTTP client issuing `GET` requests against `localhost`,
exactly as `curl`, the CLI scripts, or the existing test suite already do.

**This does not resolve authentication permanently.** It resolves it only
for the bounded read-only scope of Tasks 10B–10D. See D9 for the mutation
UI gate this trigger imposes on Task 10E, and D20 for the conditions under
which this trigger must be revisited again.

### D5 — Reviewer identity

`reviewer_id` remains, unchanged, a caller-supplied, unauthenticated
string — exactly as ADR-0009 originally accepted and ADR-0016 D12/ADR-0017
D8 both reaffirmed. Phase 10 does not add, imply, or design any identity
verification, session, or authentication mechanism for it.

The dashboard UI must never present `reviewer_id` as an authenticated
user, a logged-in identity, or a verified reviewer. Any future UI
collecting it (Task 10E) must render it as a plain, self-reported text
field with explicit disclosure copy (e.g., "Reviewer ID is self-reported
and not authenticated in this prototype") — never a "signed in as"
affordance, avatar, or session indicator. No reviewer-identity schema or
service redesign occurs in Task 10A, and none is authorized by it.

### D6 — Read-only before mutation

Tasks 10B, 10C, and 10D are read-only in full: they consume only existing
`GET` routes and issue no `POST`/`PUT`/`PATCH`/`DELETE` request of any
kind. Browser-based `HumanReview` mutation is deferred in its entirety to
Task 10E. Task 10E must not begin until the mutation trust boundary this
ADR records (D9) is explicitly re-checked against whatever state the
codebase is in when Task 10E is planned — this ADR's read-only-first
sequencing (D19) is a **hard gate** on the order of work, not merely a
recommendation.

### D7 — Mutation UI gate

Task 10E, when it begins, may expose only existing, already-implemented
`HumanReview` lifecycle actions, after confirming the security decision
recorded in this ADR still applies at that time. Initial allowed mutation
candidates are `APPROVED`, `REJECTED`, and `ESCALATED` only.

**`MODIFIED` remains deferred.** It requires constructing a complete
revised `Assessment` artifact (`HumanReview.revised_assessment`) — a
nontrivial form/diff-builder problem, not a simple disposition button —
and stays CLI/API-only until a dedicated, later task addresses it.

No automatic mutation and no automatic retry of a terminal decision is
authorized anywhere in Phase 10, in Task 10E or any other task.

### D8 — Backend remains authoritative

The frontend may disable an obviously-invalid control for UX purposes
only (for example, graying out an action button for an already-finalized
assessment). It must never itself decide, encode, or duplicate any
state-transition-legality rule. Every actual rule —
`AssessmentAlreadyFinalizedError`, `NonMonotonicReviewTimestampError`,
`TerminalReviewConflictError`, disposition field-presence validation — is
re-validated server-side regardless of what the UI shows, exactly as it is
today for every existing CLI/API caller. No state-machine authority is
duplicated in JavaScript/TypeScript.

`HumanReviewPacket` remains, unchanged, read-only and non-authoritative
(ADR-0013 Task 5A-4B's original correction, reaffirmed by ADR-0016 D3).
No machine-produced artifact — and no frontend code — may construct a
`HumanReview` or imply one (ADR-0016 D4, unweakened by Phase 10).

### D9 — CORS posture

This ADR records the intended **future** local-development CORS
configuration for Task 10B. **CORS is not implemented by this ADR or by
Task 10A.** Current runtime behavior (`backend/app/api/app.py`) is
unchanged until Task 10B's own implementation and its own dedicated
review.

Approved future posture for Task 10B:

- Allow only `http://127.0.0.1:5173` and `http://localhost:5173` — no
  wildcard, no other origin.
- `allow_credentials = False` — no cookies are in play (D10, D20).
- Restrict allowed methods and headers to only those Task 10B's
  implementation analysis proves are actually required for the read-only
  dashboard to function — never a blanket allow-all grant by default.

When Task 10B implements this, the change requires its own dedicated
backend test (`backend/tests/api/test_cors_policy.py` or equivalent) and a
full backend regression run (`uv run pytest`, `uv run ruff check .`,
`uv run mypy backend`), not merely the docs-only validation this Task 10A
underwent.

**Amendment (Task 10E.1–10E.2, 2026-09-07): mutation-trust-boundary
re-confirmation and the first CORS methods widening.** Per D7's own
requirement that Task 10E, "when it begins," expose its allowed
dispositions "after confirming the security decision recorded in this ADR
still applies at that time," a dedicated Task 10E planning session
independently re-verified — against actual repository state, not this
ADR's prose alone — that every condition D10's already-accepted residual
risk and D20's revisit trigger depend on still holds: the two-origin
allow-list (`http://127.0.0.1:5173`, `http://localhost:5173`) is unchanged;
`allow_credentials` remains `False` and no cookie-based session exists
anywhere in this backend; `frontend/src/api/client.ts`'s `apiFetch`
unconditionally sends `credentials: "omit"`; the dev-server bindings remain
loopback-only; `reviewer_id` remains a caller-supplied, unauthenticated
string with zero identity verification anywhere in the stack; no
user-/role-specific authorization concept is introduced; and no new backend
mutation route is added anywhere by this task. Because none of D20's four
trigger conditions fire, the trigger remains dormant — this amendment
records the re-confirmation D7 requires, it is not itself a new decision,
and this repository's own convention (mirroring ADR-0016's in-place D8
correction and D13 forward-pointer) is to amend the controlling ADR in
place rather than mint a new one when the original decision already
anticipated the scenario and only a recorded re-confirmation plus one
mechanical change is needed.

That one mechanical change, implemented in Task 10E.2: `backend/app/api
/app.py`'s `_DASHBOARD_ALLOWED_METHODS` widens from `["GET"]` to `["GET",
"POST"]` — exactly one additional verb, for the one already-existing,
already-implemented `POST /api/v1/assessments/{assessment_id}/reviews`
HumanReview-completion route Task 10E's browser mutation UI (10E.3+) will
call. No other CORS constant changes: origins, headers, and
`allow_credentials` are byte-for-byte unchanged. **This CORS change does
not, by itself, restrict browser POST traffic to that one route — CORS
enforces origin/method/header shape only, never a specific path.**
Concretely, and named explicitly here rather than left implicit: this same
widening also makes the CORS preflight now succeed, from the two approved
origins, for a POST against this repository's other two pre-existing,
already-unauthenticated mutating review-lifecycle routes this ADR's own
Context section already named as part of "the dashboard-relevant mutation
surface" — `POST /assessments/{id}/submit` and
`POST /assessments/{id}/reviews/start` — even though Task 10E's own scope
(D7) never intends to call either from the browser. The exact
one-route restriction is, and must remain, the frontend's own
approved-mutation API-client and architecture-boundary-test responsibility
(Task 10E.3+, not yet implemented as of this amendment) — that future test
must assert not only that the frontend targets `.../reviews`, but that it
never issues `POST` to `.../submit` or `.../reviews/start` either, since
CORS itself grants no such path-level restriction. To be explicit about
what this amendment does **not** claim: CORS does not authenticate or
authorize any caller, and CORS provides no protection at all against a
direct, non-browser caller (curl, a script, a local process) reaching any
of these three endpoints — that exposure is unchanged from every other
existing unauthenticated mutation route in this backend and remains
bounded only by the project's standing local-only threat model (ADR-0009),
not by anything this amendment adds.

This amendment also corrects D10's residual-risk analysis below in one
respect: it is not the mutation endpoint's JSON content-type requirement
that blocks a forged cross-origin request — see the added paragraph at the
end of D10.

Verification performed for this amendment (not merely asserted): the
existing `backend/tests/api/test_cors_policy.py` suite was corrected
(`test_preflight_from_approved_origin_requesting_post_is_not_granted` and
`test_preflight_from_approved_origin_requesting_get_succeeds_get_only`,
both of which asserted the pre-widening behavior and would otherwise now be
silently false) rather than merely supplemented, plus new tests proving
PUT/PATCH/DELETE remain rejected and the disallowed-origin case now also
covers POST; a new `backend/tests/api/test_http_review_workflow.py` test,
`test_complete_review_with_non_json_simple_request_body_is_rejected`,
empirically proves a non-preflighted, CORS-"simple"-shaped
(`application/x-www-form-urlencoded`) request against the reviews route
gets 422 `validation_error` and constructs no `HumanReview`; and the full
backend regression (`uv run pytest`, `uv run ruff check .`,
`uv run mypy backend`) passed with zero failures. No frontend file, backend
route, DTO, or migration was touched by this amendment's implementation —
see `docs/roadmap.md`'s Task 10E row for the current, honest scope
boundary (10E.1–10E.2 only; the browser mutation UI itself, 10E.3 onward,
remains not started).

### D10 — CSRF / blind cross-origin request residual risk

This is a nuanced decision, not a blanket "CSRF does not apply" claim.

Because the proposed frontend uses no cookie-based authenticated session
— and none is proposed anywhere in Phase 10 — classic credential-bearing
CSRF (where a browser automatically attaches an ambient session cookie to
a forged cross-origin request) is not the primary threat here.

However, **CORS primarily governs whether a browser script can read a
cross-origin response — it does not universally prevent a cross-origin
request from being sent in the first place.** A blind cross-origin
request (one whose response the attacking page cannot read, but whose
side effect on the server still occurs) can, depending on request shape,
still reach an unauthenticated mutation endpoint. This is why:

- Residual risk exists around the dashboard's future unauthenticated
  mutation endpoints (the three review-lifecycle `POST` routes Task 10E
  would call), independent of the CORS allow-list Task 10B installs.
- This residual risk is one of the reasons the mutation UI (Task 10E)
  remains a separate, later-gated task from the read-only dashboard
  (Tasks 10B–10D) rather than being folded into the initial scaffold.
- The residual risk is accepted **only for the local-development threat
  model explicitly scoped here** — a single developer machine, loopback
  interfaces, no public exposure. It is not accepted for any deployment
  beyond that (see D20).

**UUID path identifiers (`assessment_id`, `packet_id`, etc.) are not, and
must never be described as, an authentication or authorization boundary.**
They may modestly reduce trivial sequential-ID guessing, but possession of
a valid UUID is not proof of authorization to act on the resource it
names — this is unchanged by Phase 10 and must not be overstated in any
future dashboard documentation or UI copy.

**Amendment (Task 10E.1–10E.2, 2026-09-07): correcting an early planning
overclaim about why one specific forgery shape fails.** During Task 10E
planning, a draft analysis argued that because this project's own frontend
always sends the reviews-completion mutation as `Content-Type:
application/json`, and a JSON-typed `POST` is not a CORS-"simple" request,
an attacker's page could never deliver a forged cross-origin request
against it — reasoning from what this project's *own client* sends, not
from what an *attacker's* page can send, which is the wrong direction for
CSRF threat modeling. The corrected analysis: `POST /api/v1/assessments
/{assessment_id}/reviews` takes its body as a plain FastAPI/Pydantic model
parameter, so the body is always parsed as JSON regardless of the asserted
`Content-Type` header — an attacker's page does not need to send JSON at
all, and can instead submit a genuinely CORS-"simple," non-preflighted
request (e.g. a plain HTML `<form enctype="application/x-www-form-urlencoded">`
POST), which a browser sends cross-origin without any preflight,
irrespective of the origin allow-list. **The actual, narrow reason this
specific attack shape fails is that a form-encoded body cannot
simultaneously be well-formed JSON:** the request fails body parsing and
returns 422 `validation_error`, never 201 — not because the origin or
`Content-Type` header was itself rejected. This is exactly the residual
risk already disclosed two paragraphs above ("a blind cross-origin request
... can, depending on request shape, still reach an unauthenticated
mutation endpoint") — Task 10E introduces no *new* exposure here, only a
corrected explanation of an already-accepted one. This is now covered by a
regression test,
`test_complete_review_with_non_json_simple_request_body_is_rejected`
(`backend/tests/api/test_http_review_workflow.py`), proving empirically
that this shape yields 422 and constructs no `HumanReview`. This correction
changes no decision recorded elsewhere in this document — the residual
risk was, and remains, accepted only for the local-development threat
model explicitly scoped above.

### D11 — XSS / untrusted display data

Every backend-returned human- or machine-authored text field is treated as
**untrusted display text** by the frontend, without exception. This
includes assessment fields, evidence text, citations, analyst narrative
output, human review rationale/escalation reason, and provenance/audit
text.

Frontend rule: render exclusively through React's default text
interpolation (`{value}`). **No `dangerouslySetInnerHTML`, and no raw HTML
injection of any kind, anywhere in the Phase 10 frontend.**

If citation URLs become clickable (Task 10D), a URL is rendered as a link
only after explicit scheme validation via `new URL()` parsing succeeds and
the parsed scheme is on an allow-list of `http:`/`https:` — `https:`
preferred where both are available. `javascript:`, `data:`, `file:`, and
any unrecognized scheme are rejected and rendered as inert plain text,
never as a clickable link.

### D12 — Human/machine state separation

The dashboard UI must visually and structurally distinguish, at all
times, the following states from one another — never collapsing any two
into a single "approved" or "confidence" concept:

- the machine assessment/recommendation (deterministic score/tier),
- the deterministic explanation (feature contributions / rule
  components),
- the analyst-generated narrative (LLM-backed, when available),
- the narrative's verification/grounding status
  (`AGENT_NARRATIVE_UNAVAILABLE` / available, and which
  `VerificationStatus` produced that availability),
- the human review status (pending / in review / disposed), and
- the final human disposition (`APPROVED`/`MODIFIED`/`REJECTED`/
  `ESCALATED`).

This restates and extends to the UI layer the existing backend invariant
(`docs/architecture.md`'s "Human-facing fail-closed composition" section,
reaffirmed by ADR-0016 D4): eligible machine output is never equivalent to
human-approved output.

### D13 — Analyst output non-gating

No analyst-narrative absence, provider failure, or verification failure
may block a human review in the dashboard UI. This restates ADR-0016 D14's
"the LLM must never become a mandatory gateway to human decision
authority" for the frontend specifically: the dashboard must represent a
missing or failed analyst output as a distinct, clearly labeled state
(`AGENT_NARRATIVE_UNAVAILABLE` or equivalent), never as a reason the
assessment cannot be reviewed, and never as a disabled review action.

### D14 — Conflict UX

For both `assessment_already_finalized` and `terminal_review_conflict`
(the latter added by ADR-0017 Task 9C), any future mutation UI (Task 10E)
must, on receiving either error:

- refetch the authoritative server state for the affected assessment,
- display bounded, fixed copy explaining that the assessment was
  finalized or conflicted concurrently,
- never automatically retry the failed action,
- never silently resubmit, and
- never overwrite another human's already-recorded decision.

No SQL text, index name, stack trace, or other internal detail may ever
surface in this UI — the existing sanitized error envelope
(`code`/`message`/`details`) already strips this server-side; the
frontend maps `code` to its own fixed copy table and must never render
`message` verbatim for a code it does not explicitly recognize.

### D15 — Accessibility baseline

The following baseline is locked now, for every Phase 10 task that
produces UI:

- semantic HTML,
- full keyboard navigation,
- visible focus indicators,
- accessible labels on every interactive element,
- color is never the sole signal for a status (always paired with text
  or an icon), and
- WCAG-aware contrast throughout.

**Automated tooling decision (locked now, resolving the test-auditor
Phase-9-adjacent planning note rather than deferring it to 10F):** the
Phase 10 frontend test stack requires axe-based automated component
accessibility checks integrated with the component-test stack (vitest +
Testing Library). The exact package name/version is intentionally not
pinned here — pinning a specific `@axe-core/*`/`jest-axe`/`vitest-axe`
package without implementation-time dependency inspection would be
premature; Task 10B (or whichever task first sets up the frontend test
stack) resolves the exact package. The architectural requirement —
"axe-based automated accessibility checks integrated with the
component-test stack" — is binding regardless of the exact package
chosen. Nothing is installed by Task 10A.

### D16 — Synthetic / non-operational labeling

The following labels must be visibly present in the future UI, at
minimum on the global application chrome, the assessment-detail context,
and the future human-review action area:

- **SYNTHETIC DATA**
- **RESEARCH / CAPSTONE**
- **NON-OPERATIONAL**
- **NO REAL-WORLD TARGETING OR DECISION AUTHORITY**

No visual styling resembling a weapons-employment, fire-control, or
targeting interface (crosshair iconography, threat-level "engagement"
language, map-based targeting overlays, or similar) is permitted anywhere
in the Phase 10 UI. This restates `docs/safety-and-scope.md`'s scenario-
theming and human-authority constraints at the presentation layer.

### D17 — API strategy

Tasks 10B–10D compose their views from the existing `GET` API surface
only. **No new dashboard-specific backend DTO or aggregate/composite
endpoint is approved for the Phase 10 MVP.** `GET /review-packets/{id}`
already composes packet + claims + citations + links + analyst-composition
availability + current human review into close to an ideal
assessment-detail read.

Verified during this ADR's own drafting: `AssessmentSummaryResponse`
(`app/api/v1/schemas/assessments.py`) already carries both
`review_status` and `human_approved`, so the assessment-queue view is
already a single `GET /assessments` call with no N+1 pattern and no gap.

If a later task's implementation genuinely reveals a different API gap,
that task must stop and propose the smallest possible read-only API
addition as its own reviewed change. An all-in-one dashboard endpoint is
not approved by default and is not authorized by this ADR.

### D18 — State management / dependencies

Minimal frontend dependencies. Approved direction:

- `react`, `react-dom`, `typescript`, `vite`, `@vitejs/plugin-react`,
  `react-router` (client routing),
- native `fetch` (a thin, hand-written typed wrapper, not a third-party
  HTTP client),
- `vitest`, Testing Library, and axe-based accessibility tooling (D15)
  for the test stack,
- MSW (Mock Service Worker), **optional only** if it materially improves
  API-client or component test quality — not a required dependency.

**Not approved without a later, separately justified decision:** Redux,
Zustand, Axios, Tailwind, or any large UI component framework. Plain CSS
(a stylesheet or CSS modules) is sufficient for the Phase 10 MVP's
component count.

### D19 — Phase 10 sequencing

Hard sequence, recorded here as binding task order:

- **10A** — architecture / ADR / security-boundary decisions (this task).
- **10B** — frontend scaffold, read-only shell, and the approved CORS
  implementation.
- **10C** — read-only assessment queue and detail views.
- **10D** — evidence / analyst / verification / provenance views.
- **10E** — gated `HumanReview` mutation UI.
- **10F** — accessibility / integration / closeout.

**Task 10B may not begin until ADR-0018 is accepted and Task 10A is
merged/approved through this repository's normal process.** This is a
hard gate, not a soft recommendation — mirroring exactly how ADR-0013
gated Phase 5A's tasks, ADR-0014 gated Phase 6's, ADR-0016 gated Phase
8's, and ADR-0017 gated Phase 9's. Each task from 10B onward requires its
own approved plan before it begins.

**Task 10F closeout requires the frontend `vitest`/component-test suite
(D15, D18) to exist and pass.** This is an explicit closeout gate, not
merely a roadmap-summary expectation: Phase 10 is not done until the
`vitest` + Testing Library component-test suite this ADR already approves
as the required frontend test stack is in place and green, alongside
D15's axe-based automated accessibility checks integrated with that same
suite. This does not authorize or require Cypress, Playwright, visual
regression, or load testing — none of those is approved by this ADR, and
adding any of them requires its own later, separately justified decision.

### D20 — Authentication future trigger

Authentication must be revisited — this ADR's D4 resolution does not
foreclose this — before any of the following occurs:

- the API or dashboard is exposed beyond the developer's own machine,
- the browser mutation scope (Task 10E and beyond) exceeds the explicitly
  accepted local-only model this ADR records,
- `reviewer_id` or any other actor field is presented anywhere as an
  authenticated identity, or
- user- or role-specific authorization is introduced.

This preserves ADR-0009's original trigger meaning exactly, restated here
for the dashboard-phase context rather than superseding it.

### D21 — Phase 9 integrity consumption

Phase 10 consumes, and does not weaken, every Phase 9 guarantee: the
`human_reviews` database-level append-only enforcement, the one-terminal-
review-per-assessment partial unique index, the existing application-level
review workflow state machine, `TerminalReviewConflictError`, and its
bounded HTTP 409 mapping. The frontend is a client of these guarantees
(D8, D14), never a replacement for, or reimplementation of, any of them.

### D22 — Out of scope

The following are explicitly excluded from Phase 10 in full, not merely
deferred to a later Phase 10 task: real feeds; real organizations; real
people; real military units, facilities, or conflicts; maps or geospatial
targeting; live threat alerting; a mobile app; push notifications;
websockets; real-time streaming; enterprise RBAC/IAM; cloud or Kubernetes
deployment; production hardening; `MODIFIED`-disposition UI (D7); export;
server-side dashboard search/filter; autonomous action; automatic
retraining; and any provider/LLM redesign.

## Consequences

- `docs/roadmap.md` gains a Phase 10 row and task-breakdown section
  (10A–10F), mirroring Phase 6/7/8/9's own format: 10A recorded as
  implemented in the working tree / not yet merged by this task; 10B–10F
  recorded as not started.
- `docs/architecture.md` gains a concise Phase 10 planned-architecture
  section (React/TS/Vite, the two-server local topology, the read-only-
  first sequence, backend authority, no new read DTO for the MVP, the
  mutation-UI gate, and the synthetic/non-operational boundary) without
  duplicating this ADR's full decision text.
- `docs/safety-and-scope.md` gains a Phase 10 browser/frontend-specific
  boundary section restating D1, D5, D6, D9–D11, D16, and D22 in the
  document's own voice.
- `docs/open-questions.md` is updated to remove the now-resolved "Phase 10
  dashboard presentation design... not yet defined" entry and to record
  only genuinely remaining Phase 10 uncertainties (D17's API-gap
  contingency if triggered; Task 10E's exact reviewer-identity UI
  treatment if scope changes at that time; MSW adoption, still optional).
- `docs/api-v1.md`'s current, now-stale "no CORS policy" statement is
  updated to distinguish current runtime behavior (unchanged — no CORS is
  implemented today) from the future, narrow, Task-10B-scoped CORS policy
  this ADR approves in D9.
- No backend runtime code, frontend code, dependency, migration, test, or
  CI configuration is added, changed, or implied by this ADR. Task 10A is
  a documentation/decision task only.
- Any future task that widens the mutation UI beyond D7's initial
  candidate set, implements `MODIFIED`-disposition UI, adds a new
  dashboard-specific backend endpoint beyond D17's bounds, introduces
  cookie-based sessions, or otherwise touches the authentication trigger
  (D20) requires its own ADR and is not authorized by this one.
- This ADR authorizes drafting Tasks 10B–10F's own plans and subjecting
  each to review before it starts, exactly as
  ADR-0013 required for Phase 5A, ADR-0014 for Phase 6, ADR-0016 for Phase
  8, and ADR-0017 for Phase 9. It does not itself authorize any
  task, and does not itself constitute production
  readiness, accreditation, or operational deployment for any Phase 10
  component.


## Amendment (2026-11-22, accepted): Phase 18 read-only network routes (18E)

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #152, 2026-11-21)
(ADR-0030 D9, item 18E). It amends this ADR's trust boundary for **three read-only `GET` routes** and a presentation
rule, and for nothing else. D1 to D22 are otherwise unchanged. ADR-0030 (Accepted 2026-11-20, with its 2026-11-22
amendment) governs the data and the rules; this amendment only records what changes at the browser trust boundary.

**1. The routes (all `GET`, all read-only).** Under `/api/v1/network/`:

| Route | Returns |
|---|---|
| `GET /network/mode` | `{"mode": "off" \| "passive"}`. Always answers, so the dashboard can show its mode label. |
| `GET /network/imports` | The manifests of the imports in the local import directory (hash, source format, tool, times, counts, whether MACs were kept), newest first. |
| `GET /network/imports/{import_id}` | One import: its manifest, its assets, their service observations, and the links from recorded traceroutes. `import_id` is the 64-character lowercase SHA-256 of the source file and nothing else. |

No route lists a directory, accepts a path, accepts a request body, or writes anything. No `POST`, `PUT`, `PATCH`, or
`DELETE` route is added; the CORS method list (D9, as amended: `GET, POST`) is **not** widened, and neither are the
origins, headers, or credentials.

**2. Mode gating.** With `NETWORK_DISCOVERY_MODE` unset or `off`, the two data routes return `404`
(`network_discovery_disabled`) and serve no network data; `GET /network/mode` answers `off`. With `passive` the data
routes read from `NETWORK_OBSERVATIONS_DIR` (the same directory the import commands write). A mode value that is
`active`, or unknown, fails startup as ADR-0030 D8 already requires; the routes never read it per request from a
caller-supplied value.

**3. Reading is separate from importing.** A new read-only module (`app.netobs.reader`) loads and validates the
files the importer wrote, with the same size caps and the same output-directory checks (no symlinks, no directory
inside the repository other than the git-ignored default). It imports nothing that can open a connection, run a
program, or write. The architecture test for `app.netobs` (ADR-0030 D5) is **extended, not relaxed**: the API
package may import `app.netobs.reader` and nothing else from `app.netobs`; no module under `app/analyst`, `app/mcp`,
`app/services`, `app/adapters`, `app/training`, `app/evaluation`, or `app/retrieval` may import it, and the three
import commands stay the only importers of the import path.

**4. Same posture as the rest of the API.** The routes are local-development only, loopback-bound, unauthenticated
(ADR-0009's accepted residual risk), and add no session, cookie, or credential. Because the data describes the
owner's own network, the response is **not** cached by the application and carries `Cache-Control: no-store`.
Responses are bounded: a page cap on assets (the first version returns at most 2,000 assets per import and says so),
and no field carries file contents, filesystem paths, or error text copied from a file.

**5. Presentation (D11, D16, D22).**

- D11 still holds: every string from an import (host names, banners, product names) is rendered as text, never as
  markup.
- D16's four labels describe synthetic data. A view of local network data carries **its own** labels in the same
  global chrome and never the synthetic ones: "Local network data", "Research / capstone", "Non-operational", and the
  sentence "your own network, imported from a file; it stays on this machine; decision support only." Where a
  committed demo or screenshot uses invented data, a "Synthetic example" label is added. The existing synthetic pages are
  unchanged.
- D22 excludes "maps or geospatial targeting". A **network topology diagram** (devices as nodes, links from recorded
  traceroutes, drawn without coordinates) is not a geospatial map and is permitted only under these conditions: no
  geolocation, no street or satellite map, no crosshair, "engagement", or targeting language or imagery, no
  control that acts on a device, and the "Non-operational" label stays visible. The device panel's only action is
  creating a local report (18H, its own amendment); it triggers nothing.
- D12 (human and machine state) holds: statuses, device types, and issue categories are machine assessments, labeled
  as such and as "not reviewed"; the diagram never shows a human-review state, because no review record exists for them.

**6. Out of scope here.** Any write route (reports, 18H, need their own amendment), any export, any route that scans
or triggers anything (ADR-0030 D8), a persisted database table, pagination beyond the stated cap, authentication, and any
change to the existing synthetic routes. Dashboard code (the mode label, the empty state, the topology view) is built
under 18E and 18F, after this amendment merges.

**7. Verification this amendment requires of 18E.** A route test per row above, including mode `off` (data routes
`404`, mode route `off`), mode `passive` with a synthetic import, an unknown or malformed `import_id` (`404` or `422`,
never a path read), a symlinked or in-repository output directory (refused), `Cache-Control: no-store`, the unchanged
CORS test, the extended architecture test, and the full backend checks (`uv run pytest`, `uv run ruff check .`,
`uv run mypy backend`).


## Amendment (2026-11-23, accepted): the saved assessment route (18F)

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #171, 2026-11-23).
It adds **one read-only `GET` route** and a presentation rule to the 2026-11-22 amendment (18E), and nothing else. D1 to
D22 and the 18E amendment are otherwise unchanged. ADR-0030 and its 2026-11-22 amendment govern the rules; the 18D
implementation note (`docs/phase-18/18d-implementation-note.md`) governs what an assessment contains.

**1. The route.** `GET /api/v1/network/imports/{import_id}/assessment` returns the assessment saved for one import:
the generation time, the snapshot dates (KEV, NVD, EPSS) and the baseline it used, the inputs that were missing, the rule
versions, the coverage counts, and for each asset its inferred device type, its statuses, its issue-category findings
(rule, confidence, evidence), and notes. `import_id` is the 64-character lowercase SHA-256 and nothing else. The same
rules as the 18E routes apply: no body, no path input, `Cache-Control: no-store`, mode gating (`404` with mode `off`), and
at most 2,000 assets.

**2. Nothing is computed per request.** The route reads a file that `assess_network_observations --save` wrote under
`<observations dir>/assessments/<import id>.json`. It never reads the public-data snapshots, never runs a rule, and
writes nothing. With no saved file it answers `404` (`assessment_not_found`); a file that does not belong to the
requested import, or cannot be read, answers `503` (`network_data_unavailable`) with fixed text. This keeps a request
fast (a full assessment takes minutes) and keeps the web process away from the large NVD files.

**3. The single writer is a command, not the API.** Only the assessment command writes the file (`--save`, atomic,
replaced by a newer run), and the API package still imports `app.netobs.reader` and nothing else from `app.netobs`
(`reader.load_assessment` is part of that module and is read-only). No `POST`, `PUT`, `PATCH`, or `DELETE` route is
added, and the CORS method list is not widened.

**4. Presentation.** A saved assessment can be older than the snapshots, so the view always shows when it was made and the
snapshot dates, and says plainly when an input was missing ("not checked" is never shown as clean). Findings are
"possible match" and "no known issues as of <date>", never "vulnerable" or "safe". The view shows content from KEV, NVD and
EPSS (CVE identifiers, scores with their date and model version), so **it carries the whole data notice**
(`docs/data-notices.md`, notice text version 2) on the view itself, word for word, as the notice's own rules require.
D12 still holds: statuses and categories are machine assessments, labeled "not reviewed", and no human-review state is shown.

**5. Verification this amendment requires.** A route test for each case above (a saved assessment is served with
`no-store`; none saved is `assessment_not_found`; mode `off` serves nothing; a malformed identifier is not a path; a file
saved under another import's name is refused), the unchanged CORS and architecture tests, and a test that the displayed
notice equals the notice in `docs/data-notices.md`.


## Amendment (2026-11-24, accepted): local reports (18H)

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #179, 2026-11-24). It
adds **the first browser write route of Phase 18** and two read routes for what it writes, and nothing else. D1 to D22, the
2026-11-22 amendment (18E), and the 2026-11-23 amendment (18F) are otherwise unchanged. ADR-0030 and its 2026-11-24
amendment decide what a report is; this amendment decides what the trust boundary allows.

**1. The routes.** All three sit under `/api/v1/network/imports/{import_id}` (the 64-character lowercase SHA-256, nothing
else), and all three answer `404` unless `NETWORK_DISCOVERY_MODE` is `passive`.

| Route | Purpose |
|---|---|
| `POST /reports` | Create one report. Body: `{ "asset_id": string, "categories": [string], "note": string }`; `Content-Type: application/json`. Answers `201` with the report. |
| `GET /reports` | The import's reports, newest first, as summaries (report id, time, asset id, categories, whether it has a note). At most 200. |
| `GET /reports/{report_id}` | One report. `?format=json` (default) returns it; `?format=markdown` returns the Markdown export with `Content-Disposition: attachment`. `report_id` is a 64-character lowercase SHA-256. |

There is no route to edit or delete a report, and no route that lists reports across imports. `Cache-Control: no-store` on
every answer. The CORS allow-list, methods, and headers are **unchanged** (`POST` and `Content-Type` are already allowed by
D9 for the synthetic routes); no origin, method, or header is added.

**2. The server never trusts the browser for content.** The request carries only a choice and a note. The server loads the
import and its saved assessment through the read-only `app.netobs` readers, checks that `asset_id` belongs to the import and
that each requested category is among that asset's findings, and **copies** the device type, status, findings (rule,
confidence, evidence), address, host names, snapshot dates, and rule versions into the report itself. A report therefore
cannot contain evidence that the assessment did not produce. With no saved assessment the route answers `404`
(`assessment_not_found`); a category the asset does not have, or an asset not in the import, answers `422`.

**3. Storage and limits.** A report is one JSON file, `<observations dir>/reports/<import id>/<report id>.json`, written
atomically (a temporary file in the same directory, then a rename), where `report_id` is the SHA-256 of the report's
canonical JSON. A file whose content does not hash to its name, a symlink, or a path outside the observations directory is
refused on read. The same directory rules as the imports apply: git-ignored, never inside the repository except at the
ignored default. Limits: a request body of at most 16 KiB, a note of at most 2,000 characters, at most 6 distinct
categories, and at most 200 reports per import (`409` beyond that). A report needs at least one category or a non-empty
note. Reports are **append-only**: to correct one, create another; a person may delete a file by hand.

**4. The only writer is one module.** A new module `app.netobs.reports` holds the report writer and reader. The API
package may import `app.netobs.reader` (as before) and `app.netobs.reports`, and nothing else from `app.netobs`. The
architecture test is extended so that **no analyst, provider, retrieval, or MCP module can import either**, and so that
`app.netobs.reports` imports no network library. No database table, no migration, and no new dependency are added. Nothing
here touches `HumanReview`, the review routes, or any synthetic record.

**5. Export is a download the person makes.** The Markdown and JSON exports are produced on request and handed to the
browser as a file; the server writes **no** export file anywhere. Each export opens with the lines "Contains local network
data" and "Machine assessment, not reviewed by a person; the note is the person's own", gives the snapshot dates and rule
versions, and, because it carries CVE identifiers and scores from KEV, NVD, and EPSS, includes the **whole data notice**
(`docs/data-notices.md`) word for word. In the Markdown export, every string that came from an import and the note are
written inside fenced code blocks, so they cannot change the document's structure. The dashboard renders all of it as
text (D11).

**6. Presentation.** The device panel's single action is **Create report**: a form that names the device, lists the
categories found as checkboxes, takes the note, and says "Stays on this machine. A report records your observation for
follow-up; it approves, rejects, escalates, and decides nothing." A report is never created automatically, never sent
anywhere, and shows no reviewer identity (D20: no authentication in this phase). After creating one, the panel shows it
and offers the exports. D12 holds: the assessment parts of a report are labeled machine assessment, not reviewed, and the
note is labeled as the person's.

**7. Out of scope here.** Any connector to an external ticketing or reporting system, or any other route that moves the
data off the machine (its own ADR, as ADR-0030 item 4 says); editing or deleting a report in the application; attachments
or screenshots; authentication or more than one user; a report for an import with no saved assessment; any route that scans
or triggers anything (ADR-0030 D8).

**8. Verification this amendment requires of 18H.** A route test for each case above: create, list, get, and both export
formats; mode `off` (all `404`); a malformed `import_id` or `report_id` is not a path; an asset not in the import and a
category the asset lacks are refused (`422`); a forged field in the body (extra keys, evidence, status) is refused or
ignored and never stored; no saved assessment (`404`); the size, note, category, and per-import caps; a file whose hash does
not match its name, a symlink, and an in-repository directory are refused; the writer replaces nothing (a second create
makes a second file); `Cache-Control: no-store`; the export carries the labels and the whole data notice, equal to
`docs/data-notices.md`, and its fenced blocks cannot be closed from inside; the unchanged CORS test; the extended
architecture test; frontend tests for the form (keyboard, focus, the "stays on this machine" wording, no automatic
creation) and an axe check; and the full backend and frontend checks.


## Amendment (2026-11-28, accepted): the Phase 19 scan routes (19D)

**Status of this amendment: accepted.** The user merged the pull request that carries it (PR #209, 2026-11-28).
It records the changes to this ADR's browser trust boundary that [ADR-0032](0032-define-phase-19-scan-button-active-nmap-scan-of-the-owners-own-network.md)
(accepted 2026-11-26) requires of work item 19D: **six routes**, **one CORS request header**, and **the web process now
saving an assessment**. D1 to D22 and the earlier amendments are otherwise unchanged. ADR-0032 governs the design (the
targets, the profiles, the runner, the scan record); this amendment records only what changes at the trust boundary.

**1. The routes.** All under `/api/v1/network/scan/`, all `404` unless the mode is `active` (item 2):

| Route | Does | Protections |
|---|---|---|
| `GET /token` | returns the per-session token | layers 1 and 2 |
| `GET /status` | the current or last job (a state, counts, a fixed task label) | layers 1 and 2 |
| `GET /attempts` | the scan record's attempts, newest first | layers 1 and 2 |
| `GET /detect` | whether Nmap is usable and which networks may be scanned (runs `nmap --version` and `--iflist` locally; sends nothing) | layers 1 to 3 |
| `POST /start` | starts one scan: `{profile, target, attested}` | layers 1 to 4 |
| `POST /cancel` | stops the running scan; body `{}` | layers 1 to 3 |

No response carries an address, host name, banner, path, or argument list from a scan: only a state, counts, a fixed
task label, the validated target network the person chose, and an import identifier. Every response is `no-store`.

**2. The mode.** `active` is now a valid value of `NETWORK_DISCOVERY_MODE` (ADR-0032 D3). It includes everything
`passive` allows: every route and command that required `passive` now requires `passive` or `active`, through a new
`require_data_mode()`. Only the scan routes need `active` (`require_active_mode()`). The mode is read when the application
starts; the scan manager exists only if it was `active` then, and the routes also check the mode on each request, so a
change after startup makes them `404` (a fixed message that names the setting and says it is read when the
application starts). `GET /network/mode` now answers `off`, `passive` or
`active`. An unknown value still fails startup.

**3. The four layers (ADR-0032 D9), checked in this order before any body is read.**

1. **Loopback only.** The connection's peer is `127.0.0.1`, `::1` or `::ffff:127.0.0.1`, and exactly one `Host` header
   names `localhost`, `127.0.0.1` or `[::1]` (with an optional port), which also blocks DNS rebinding. The application
   never reads a forwarding header. **Uvicorn can:** its proxy-headers feature rewrites the client address from
   `X-Forwarded-For` when the connecting peer is one it trusts (by default only `127.0.0.1`, which can only make a request
   look less local). With scanning enabled the server is therefore run with `--no-proxy-headers` and `FORWARDED_ALLOW_IPS`
   is never set; `docs/local-network-data.md` says so. Docker, which binds `0.0.0.0`, stays unsupported (ADR-0032 D8).
2. **Origin.** `Origin` must be exactly one of the dashboard's origins (a missing value, `null`, a prefix, a substring, a
   different case, a trailing slash, or a repeated header is refused), and a request with a body must declare
   `application/json` (`415` otherwise).
3. **Per-session token.** At least 32 random bytes, new for every application instance, sent in the header `X-Scan-Token`,
   compared in constant time, never logged and never in a URL. The route that hands it out passes layers 1 and 2. A page on
   another origin cannot read the response, because the CORS allow-list names only the dashboard origins.
4. **Confirmation and one at a time.** `start` needs the literal attestation (`true`, not a truthy value) and is refused
   while another scan is running (claimed atomically, before any process exists).

A refusal at any layer that reaches the scan manager is written to the scan record by a **fixed reason code only**,
coalesced (the first in a minute at once, then one line carrying how many more) so that a hostile page cannot flood the
file, and refusals stop being written once the file reaches 2 MiB while real attempts always are. The `404` for a mode that
is not `active` is not recorded (there is no manager then). A refused request never starts a process.

**A departure from ADR-0032 D9 layer 3, stated.** D9 says the token is sent "on every scan request". `GET /token`,
`/status` and `/attempts` do not require it: they pass layers 1 and 2 and return nothing but the token itself, a job state
with counts and a fixed label, and the record's attempts. The caller who could read `/token` could fetch the token anyway,
so requiring it there would add nothing; `detect`, `start` and `cancel` (the routes that run or stop a program) require it.

**4. The CORS change, named.** The dashboard's allowed request headers gain exactly one: **`X-Scan-Token`**
(`app.api.cors_policy.SCAN_TOKEN_HEADER`). The allowed methods are unchanged (`GET, POST`; cancel is a `POST`), the
origins are unchanged, and credentials stay off. CORS cannot be scoped to a path, so the header is also allowed on a
preflight for any route; only the scan routes read it. The constants moved to `app/api/cors_policy.py` so the routes can
compare `Origin` with the same list the middleware uses; `app.api.app` keeps its `_DASHBOARD_*` names as aliases.

**5. Request bodies.** A scan `POST` body is capped at 1 KiB, must be one JSON object, and is read only after the
protections pass (a declared length over the cap is refused unread; a streamed body is cut off at the cap). The three
fields of a start request are validated by the scan manager, not by a schema, so a wrong profile, target or attestation is a
**recorded refusal** with a fixed reason and not an unrecorded schema error.

**6. The web process now saves an assessment.** After a scan finishes, the existing importer saves it as a new import and
the existing assessment code saves its result, through the same writer as the assessment command; an assessment that
fails leaves the import in place (`imported_not_assessed`). The architecture tests change by exactly this, and no more:
`app.netobs` still imports nothing from `app.netscan` and nothing that can reach the network or start a program; only
`app.netscan.processes` imports `subprocess`; only `app.netscan.handoff` (and the assessment command) imports the
assessment writer; the API may import `app.netscan` only from the application factory, the error mapping, and the scan
routes, and of `app.netobs` it still imports only `reader` and `reports`; no analyst, MCP or provider module, and no
command, can reach the scan code. The shutdown hook stops a running Nmap and waits for the job.

**7. Stated limits.** These layers defend against other websites, DNS rebinding, and accidental or cross-site requests.
A hostile program running as the same user on the machine can read the dashboard's own traffic, fetch the token, send any
`Origin`, or run Nmap itself, so they do not defend against it; no login system is added (ADR-0032 ALT-6). One server
process is assumed (job state is in memory; `--workers` and `--reload` are unsupported). If the server is killed hard
(not stopped), a running Nmap keeps running: it is started in its own process group, not tied to the server's life, and
only the application's own shutdown stops it (ADR-0032 D7 covers the restart's "interrupted" entry, not a surviving
process). The next start deletes leftover staging files; the person can end the Nmap process in Task Manager. **Work item 19E (PR #211) has since
added the dashboard's scan button, and the dashboard now knows the value `active`.**

**8. Verification this amendment requires of 19D.** Tests for each route and each layer on every route (a wrong peer,
`Host`, `Origin` form, content type, and token each refused, including that the protections run before the body is
parsed); the refusal reason recorded and no request text in the scan record; a flood of refusals writing one line; two
simultaneous starts starting exactly one scan; cancel, failure and timeout saving nothing; the scan reaching Nmap only as
the validated network; the CORS preflight allowing `X-Scan-Token` for the dashboard origin and for no other; the mode
matrix (`off`, `passive` and `active`, at startup and per request); an invalid `NETWORK_SCAN_ALLOWED_RANGES` stopping
startup; the amended architecture tests; and the full backend checks (`uv run pytest`, `uv run ruff check .`,
`uv run mypy backend`).

**9. Out of scope here.** The dashboard (the button, the dialog, the progress bar, the "ACTIVE SCAN" label, the frontend
mode type): work item 19E. A login system, Docker, IPv6, public ranges, and scheduled or repeated scans: each needs its own
ADR (ADR-0032 D12).


## Amendment (2026-12-19, accepted): device names (19I)

**Status of this amendment: accepted.** The user accepted it on 2026-12-20, after it was merged in PR #231 (2026-12-19; the
backend) and the dashboard part in PRs #232 and #233. It adds
**one more local write route family**, to the same kind of trust boundary that 18H's reports opened, and one field to a report.
D1 to D22 and the earlier amendments are otherwise unchanged. ADR-0030 and its 2026-11-26 amendment (item 4) decide what a
name is and how it behaves; this amendment decides only what the trust boundary allows.

**1. The routes.** Both sit under `/api/v1/network`, and both answer `404` unless `NETWORK_DISCOVERY_MODE` is `passive` or
`active`.

| Route | Purpose |
|---|---|
| `GET /imports/{import_id}/labels` | The names that apply to that import's devices (a device with any history, including a cleared name), with each name's lock state, sequence number, times and history, and a count of names kept by hardware address that match no device in that import. |
| `POST /labels` | One action on one device's name. Body: `{ "import_id", "asset_id", "action", "name", "based_on", "confirm_unlock" }` and nothing else (unknown fields are refused); `Content-Type: application/json`. `action` is `set`, `lock`, `unlock`, `clear`, or `link`. Answers `200` with the device's new view. |

There is no route to delete a name or its history, and none that lists names across imports. `Cache-Control: no-store` on every
answer. The CORS allow-list, methods, and headers are **unchanged** (`POST` and `Content-Type` were already allowed).

**2. The server derives the key; the browser never holds it.** The browser sends the import and the device. The server works
out which key the name is kept under (the device's usable hardware address in that import, otherwise its address) and never
returns it, puts it in a URL path or query, writes it to a log, or names it in an error. A hardware address in the label file
is the one new carrier of a kept MAC, local and git-ignored, as the MAC amendment of 2026-11-26 (item 3) and ADR-0030's 19I
amendment (item 4j) allow; the allow-list test for where a MAC may appear is extended to these routes and that file.

**3. Checked before the body is read.** The mode (`404`), a `application/json` content type (`415 label_unsupported_media_type`)
and a body of at most 16 KiB (`413 label_too_large`; a streamed body is cut off at the limit), by the same route-class pattern
the report route uses. Then, with fixed text and never an echo of the request: a name that is empty, over 80 characters, or holds
a control, invisible, or text-direction character, or a step the state does not allow, is `422 label_invalid`; a change or clear
of a locked name is `409 label_locked`; a write based on an older view (another tab, or an older screen) is `409 label_stale` with
the refreshed view in `details.current`; more than 200 events for one device, 500 named devices, or a 2 MiB file is
`409 label_limit_reached`; a failed write is `503 label_not_saved`; a damaged store is `503 network_data_unavailable`, the
same fixed text as every other unreadable local file.

**4. Storage.** One append-only file, `<observations dir>/labels/events.jsonl`, in the git-ignored local directory (the same
checks as the reports: a symlink or a path outside the directory is refused), replaced atomically under an exclusive file lock
that covers reading it, checking the state and the sequence number, and writing. Nothing deletes it; a person who wants every
name gone deletes the file by hand. The lock a person sets on a name guards against slips and stale tabs; it is **not** access
control, because this phase has no authentication (D20).

**5. The only writer is one module, and it stays out of the assessment.** `app.netobs.labels` is the store. The API package may
import it only in the label routes' module; `app.netobs.reports` may import it to copy a name; nothing under
`app.netobs.assess`, no command, no scan-runner module, and no analyst, provider, retrieval, or MCP module can. The architecture
test asserts all of this, which is what makes "a name never changes a device type, a status, a finding, or a rule" provable.
No database table, no migration, no new dependency, and no change to `HumanReview`, the review routes, or any synthetic record.

**6. Reports amended (items 2, 5 and 8 of the 2026-11-24 amendment).** The report request gains one optional boolean,
`include_label` (default `false`, and unknown fields are still refused). The **server** then copies the device's current name from
the store, records it in the report as `label: { name, as_of }`, and the Markdown export shows it under "Your label" inside a
fenced block. The browser cannot supply a name. A report made without a name has no `label` field in its canonical form, so every
report written before this amendment still verifies; a test proves it with a stored copy of such a report.

**7. Out of scope here.** Any route that moves a name off the machine; deleting a name or its history in the application;
names that apply across networks; authentication; a name that changes any assessment (ADR-0030 item 4g forbids it).

**8. Verification this amendment requires of 19I.** Route tests for every action and every refusal above (the locked, stale,
invalid, limit, size, media-type, and mode-off cases), a damaged store, no key in any response, header, error, or log, and the
hardware address present only in the import and the label file; a concurrency test for two writers; report tests (a name copied
only when asked, never supplied by the request, edited on disk no longer verifies, fenced in Markdown, an old report still
verifies); the extended architecture test and the OpenAPI path list.
