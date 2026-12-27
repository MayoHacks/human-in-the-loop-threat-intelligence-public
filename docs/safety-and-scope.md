# Safety and Scope Policy

This project is an academic capstone. It is a decision-support tool for
human analysts, not an autonomous system, and it must never be represented
or extended as one.

## Mandatory constraints

- **Data.** Only synthetic, public, unclassified, and explicitly authorized
  information may be used. No classified information, Controlled
  Unclassified Information (CUI), operational military information,
  government-internal records, real intelligence reporting, or protected
  personal data may be introduced at any point in this project.
- **No autonomous action.** The system must never include autonomous
  targeting, weapons-control, lethal-action, or autonomous-response
  functionality of any kind. No component may combine "read sensitive
  assessment data" with "trigger an external action" without a human
  decision in between.
- **No operational instructions.** The system must never generate
  operational instructions for harming, targeting, tracking, or exploiting
  real people or organizations.
- **Assessments are decision support, not fact.** Every model-generated
  output is labeled as an assessment for human review, never presented as
  a determination of fact.
- **Traceability is mandatory.** Every assessment preserves evidence,
  confidence, uncertainty, provenance, timestamps, model/rule version, and
  human-review status. No later phase may drop any of these fields.
- **Synthetic labeling.** All synthetic entities and scenarios are clearly
  labeled as synthetic (`is_synthetic: true` on every relevant record) —
  this is enforced as a required schema field, not left to convention.
- **Human authority.** Human operators retain full authority over every
  consequential assessment, escalation, recommendation, and response
  action. No component may finalize a consequential outcome without a
  recorded human decision.

## Data-scope decision (current)

As of Sprint 0, this project uses **fully synthetic, generator-produced
data only**. There is no ingestion of real public datasets. If a future
phase considers ingesting a real, unclassified, public dataset for added
realism, that requires:

1. A new ADR documenting the specific dataset, its licensing/authorization
   status, and why synthetic data is insufficient for that goal.
2. Confirmation that the dataset contains no protected personal data and
   no information excluded under the constraints above.

Until such an ADR is written and accepted, all data sources remain
synthetic.

**Amended 2026-11-20.** ADR-0030 adds one more data class, the owner's own network
observations imported from files and kept local; see "Phase 18 local network observations boundary"
below.

**Amended 2026-10-22.** ADR-0029 (Accepted 2026-10-21) is that ADR for exactly three named
public sources; see "Phase 16 real public dataset boundary" below. Every other source stays
synthetic-only until it has its own ADR.

## Scenario theming boundaries (Phase 1, 2026-07-19)

The synthetic-data generator uses a bounded fictional tactical/operational
security theme (see `docs/adr/0006-fictional-tactical-operational-scenario-theme.md`).
This theme is permitted only within these mandatory boundaries:

- Every entity, place, system, and identifier is fully fictional and
  synthetic. No real people, military units, governments, organizations,
  conflicts, installations, vulnerabilities, or operational plans may
  appear.
- Invented regions, locations, units, systems, networks, and identifiers
  only — curated in `backend/synthetic_data/generators/name_pools.py` and
  reviewed for real-world resemblance before merge.
- No step-by-step attack plans, targeting packages, weapons-employment
  instructions, exploitation procedures, sabotage instructions, or
  guidance for harming real people or systems, ever.
- No recommendation of autonomous engagement, targeting, or response
  actions, anywhere in generated content.
- Scenario narratives stay descriptive and analytical, never prescriptive.
  The generator has no LLM in this phase; all narrative text comes from a
  fixed, hand-authored template set (`backend/synthetic_data/generators/text_templates.py`).
- The framework may identify indicators, patterns, possible threats,
  uncertainty, and information gaps — never a determination of fact and
  never a final operational decision.
- Human operators retain full authority over interpretation, escalation,
  and all response decisions.
- Observed evidence, model inference, uncertainty, and human-approved
  conclusions stay clearly separated at every stage (see
  `docs/adr/0002-modular-monolith-vs-microservices.md` and
  `docs/adr/0006-fictional-tactical-operational-scenario-theme.md`).

## Phase 6 LLM disclosure boundary (2026-08-16)

Phase 6 (`docs/adr/0014-define-phase-6-constrained-agentic-analyst-and-deterministic-verification.md`)
introduces this project's first optional external network dependency and
first optional external credential. The following constraints govern it,
additive to every constraint above, none of which Phase 6 weakens:

- An optional external LLM provider (Anthropic, via `AnthropicAnalystProvider`)
  may generate analyst narrative text, but only as one interchangeable
  implementation of a provider-neutral interface (`AnalystModelProvider`);
  it is never hard-coded into orchestration, review, or audit.
- **Normal system operation does not require an external provider.** The
  deterministic, credential-free `DeterministicTemplateAnalystProvider` is
  the permanent default; the repository boots, tests, and demonstrates
  successfully with no external credential of any kind. The Anthropic
  provider requires explicit opt-in (`ANALYST_PROVIDER=anthropic`) plus
  `ANTHROPIC_API_KEY`/`ANALYST_MODEL_ID`, never inferred or defaulted.
- **Provider output is untrusted until deterministic verification.** Every
  `AnalystOutput`, regardless of which provider produced it, must pass the
  same deterministic, nineteen-check `GroundingVerifier`
  (`backend/app/analyst/verifier.py`; no model call, no I/O) before it is
  eligible to appear in the default human-facing review view.
- **Failed verification does not compose into normal human-facing
  narrative.** An `AnalystOutput` whose verification fails, or whose
  verification result is otherwise ineligible, remains persisted and
  auditable in full, but the default `HumanReviewPacket` view shows
  `AGENT_NARRATIVE_UNAVAILABLE` instead — it is never silently degraded,
  substituted, or presented as if it had passed.
- **Raw provider responses are not persisted.** A provider's raw SDK
  response object, raw HTTP body, or any other provider-native
  representation is transient, adapter-local material only; it is never
  written to any domain or audit record. Only a normalized,
  provider-neutral result, or a bounded, template-constructed diagnostic
  message (never raw provider/exception text), ever crosses that boundary.
- LLM-generated narrative output remains, like every other model-generated
  output in this project, decision support for a human reviewer — never a
  determination of fact, and never itself a basis for an autonomous
  action. Neither the LLM-backed agent nor the deterministic verifier may
  approve, escalate, or finalize a consequential outcome; human
  reviewers' approve/modify/reject/escalate authority is unchanged.

## Phase 7 analyst-evaluation and benchmarking boundary (2026-08-21)

Phase 7 (`docs/adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md`)
measures the already-built Phase 6 pipeline; it does not weaken any
constraint above or the Phase 6 LLM disclosure boundary immediately above
this section:

- **The deterministic provider remains the default for benchmarking, as
  it is everywhere else.** `backend/scripts/run_analyst_benchmark.py`'s
  mandatory (no-flag) path binds `DeterministicTemplateAnalystProvider`
  directly and never reads `ANALYST_PROVIDER` — a stray
  `ANALYST_PROVIDER=anthropic` in the environment has no effect on it.
  This path requires no external credential and makes no network call.
- **The optional Anthropic comparison requires explicit opt-in.** The
  `--compare-anthropic` flag is never a default, is synthetic-case-only
  (the same checked-in Phase 7 case set every deterministic run uses),
  and requires `ANTHROPIC_API_KEY`/`ANALYST_MODEL_ID`; their absence is a
  clean, typed skip, never a benchmark failure.
- **External LLM output remains untrusted until deterministic
  verification.** Every `AnalystOutput` produced during a comparison run,
  Anthropic or deterministic, passes through the same, unmodified
  nineteen-check `GroundingVerifier` before contributing to any metric.
  Phase 7 does not add, remove, or redefine a single check.
- **Raw provider responses are never persisted or reported.** Neither
  `AnalystBenchmarkManifest` nor `AnalystBenchmarkComparison` ever
  contains a raw Anthropic SDK response, raw HTTP body, chain-of-thought,
  an unrestricted rendered prompt, or a credential — only the same
  bounded, provider-neutral fields ADR-0014 already approved for
  persistence.
- **No automatic provider winner or ranking.** `compare_benchmark_manifests`
  reports each metric's raw value from both runs plus a signed delta only;
  no aggregate score, `winner`, or `preferred_provider` field exists
  anywhere in the comparison schema. Interpreting which provider is
  "better" for any purpose remains a human judgment made outside this
  artifact.
- **Comparison results establish no operational validity.** A benchmark
  or comparison report is a reproducible research artifact over a fixed
  synthetic case set, never an empirical human/operator study result, and
  never evidence of real-world effectiveness for either provider. Every
  report carries this disclosure explicitly.
- **Human authority is unchanged.** Neither `run_analyst_benchmark.py` nor
  any Phase 7 module can approve, escalate, reject, or otherwise finalize
  any assessment; Phase 7 performs no persistence and appends no audit
  event, and reads only already-trusted, human-authority-preserving
  pipeline output.
- **No autonomous operational response and no real-world/live input.**
  Every Phase 7 case is deterministically constructed synthetic pipeline
  input (ADR-0015 D1/D2); no real-world, live, or operational data of any
  kind is introduced by benchmarking or comparison.

## Phase 8 human-review provenance boundary (2026-08-21)

Phase 8 (`docs/adr/0016-define-phase-8-human-review-provenance-and-authority-
boundary.md`) adds no new authority mechanism and weakens no constraint
above:

- **No new human-authority mechanism.** The existing, unmodified Phase 2
  `HumanReview`/`app.review.workflow` remains the sole authoritative
  human-decision boundary. Phase 8 does not create a second decision
  aggregate; `HumanReviewPacket` remains read-only with respect to it.
- **No machine approval.** No `AnalystOutput`, `VerificationResult`,
  benchmark/comparison output, or `AnalystModelProvider` implementation —
  present or future — may construct a `HumanReview` or cause one to be
  inferred. The new `HumanReview.reviewed_packet_id` field is provenance
  metadata only; it cannot be set by any machine-side code path, and
  supplying it never grants or implies approval.
- **No LLM gating of human review.** A human may review an `Assessment`/
  `HumanReviewPacket` whether or not any analyst narrative was ever
  generated, whether generation failed, or whatever the verifier's
  outcome — the LLM-backed narrative step is never a mandatory gateway to
  human decision authority.
- **`reviewer_id` remains unauthenticated.** It is a caller-supplied actor
  identifier, not a verified identity — Phase 8 does not add
  authentication and does not describe `reviewer_id` as authenticated
  anywhere in its contracts or documentation.
- **ADR-0009's authentication revisit trigger remains active,** unreset and
  unweakened by Phase 8: authentication must be revisited at the dashboard
  phase, or at any change that makes the API reachable beyond the
  developer's machine, whichever comes first — even though Phase 8 widens
  the same pre-Phase-4B mutating review endpoint a second time without an
  accompanying authentication story.
- **No autonomous action.** A recorded `HumanReview`, with or without a
  `reviewed_packet_id` reference, triggers no downstream automated
  response, targeting, notification to any operational system, or
  autonomous action of any kind.
- **Reason text stays untrusted, stored data.** `rationale`/
  `escalation_reason` remain `SafeText`-validated and are never
  automatically inserted into any LLM/prompt path.
- **No automatic learning from feedback.** `HumanReview` data may become
  useful to a later, separately-scoped offline evaluation or training
  effort; Phase 8 itself implements no automatic retraining, RLHF/RLAIF,
  online learning, fine-tuning, or model self-modification.
- **No operational-validity claim.** Phase 8's provenance link and
  read-widening are backend contract additions only; neither this section
  nor ADR-0016 claims production readiness, real identity verification, or
  any new database-level immutability guarantee beyond what already
  exists.

## Phase 9 audit-hardening boundary (2026-08-26)

Phase 9 (`docs/adr/0017-define-phase-9-audit-hardening-and-integrity-
enforcement.md`) adds database-level append-only enforcement on
`human_reviews` (Task 9B) and a terminal-review concurrency-uniqueness
partial index (Task 9C). It weakens no constraint above:

- **No new human-authority mechanism.** `HumanReview`/`app.review.workflow`
  remain the sole human-decision boundary, unchanged by 9B or 9C.
- **No authentication added.** `reviewer_id`/`actor` remain caller-supplied,
  unauthenticated strings; ADR-0009's authentication-revisit trigger
  remains unweakened and dormant.
- **No cryptographic integrity mechanism of any kind.** Phase 9 explicitly
  rejects hash-chaining, digital signatures, HMAC signing, or any
  non-repudiation scheme as unjustified against this project's actual
  threat model (ADR-0017 D3/D4).
- **Explicitly, not implicitly: enforcement holds only while installed.**
  The Task 9B trigger pair and the Task 9C partial unique index enforce
  their guarantees only while the enforcing mechanism remains installed —
  neither defends against a privileged database operator who first drops
  or disables the trigger or index before mutating.
- **No autonomous action, provider/LLM change, frontend, or new surface.**
  Phase 9 adds no new HTTP route and no new CLI command; the one bounded
  409 `terminal_review_conflict` error mapping reuses the existing
  API/CLI error-mapping convention already established for
  `AssessmentAlreadyFinalizedError`.
- **Synthetic, research-oriented, human-controlled, non-operational
  boundary unchanged.** Phase 9 is infrastructure/governance hardening at
  the persistence layer only; it does not itself constitute production
  readiness, accreditation, or operational deployment for any component.

## Phase 10 browser/frontend boundary (2026-08-29)

Phase 10 (`docs/adr/0018-define-phase-10-dashboard-architecture-and-
browser-trust-boundary.md`) introduces this project's first browser-based,
untrusted-client component. The following constraints govern it,
additive to every constraint above, none of which Phase 10 weakens:

- **The frontend confers no authority of its own.** It is a client of the
  existing backend API and its existing guarantees, never a replacement
  for, or reimplementation of, the review workflow state machine, the
  Phase 9 database-level integrity mechanisms, or any other backend
  invariant. The frontend may disable an obviously-invalid control for UX
  only — it never encodes state-transition-legality rules of its own, and
  every backend rule is re-validated server-side regardless of what the
  UI displays.
- **No real-world data or workflow of any kind.** Every constraint in this
  document's "Mandatory constraints" and "Scenario theming boundaries"
  sections applies to the dashboard exactly as it applies to every other
  component — synthetic data only, no real people/organizations/military
  units, no operational instructions, no targeting- or weapons-employment-
  styled visual treatment. The UI must carry visible SYNTHETIC DATA /
  RESEARCH / CAPSTONE / NON-OPERATIONAL / NO REAL-WORLD TARGETING OR
  DECISION AUTHORITY labeling on its global chrome, assessment-detail
  context, and the future human-review action area.
- **Unauthenticated reviewer-identity limitation, unchanged.**
  `reviewer_id` remains a caller-supplied, unauthenticated string,
  identical to ADR-0009's original acceptance and ADR-0016/ADR-0017's
  reaffirmations. The dashboard must never present it as an authenticated
  user, a logged-in identity, or a verified reviewer.
- **Local-only, read-only allowance is bounded and explicit.** ADR-0009's
  dashboard-phase authentication-revisit trigger is formally activated by
  Phase 10; a local-only, read-only dashboard (Tasks 10B–10D) may proceed
  without authentication as an explicit, recorded, bounded decision — not
  a permanent resolution, and not an allowance that extends automatically
  to any mutating surface.
- **Mutation remains separately gated.** Browser-based `HumanReview`
  mutation required re-confirming the ADR-0018 trust-boundary decision
  before it could begin, and may expose only
  `APPROVED`/`REJECTED`/`ESCALATED`; `MODIFIED` remains deferred; no
  automatic mutation and no automatic retry of a terminal decision is
  permitted. **Task 10E.1–10E.2 (2026-09-07) performed exactly that
  re-confirmation** and recorded it as a dated ADR-0018 amendment: the
  local-only, unauthenticated-`reviewer_id` posture is unchanged, no
  authentication or session mechanism was introduced, and the only backend
  change was widening the CORS method allow-list from `GET`-only to `GET,
  POST` for the one already-existing HumanReview-completion route — no new
  route, no new authority. **Task 10E's full implementation (10E.3–10E.6)
  is merged to `main` via PR #17 and post-merge verified.** It now
  permits exactly this one explicit, human-confirmed browser mutation —
  `POST /api/v1/assessments/{assessment_id}/reviews` — and nothing else;
  every constraint above (`APPROVED`/`REJECTED`/`ESCALATED` only, no
  automatic mutation, no automatic retry, unauthenticated self-reported
  `reviewer_id`) is enforced exactly as decided.
- **Untrusted text rendering rule.** Every backend-returned human- or
  machine-authored text field (assessment fields, evidence, citations,
  analyst narrative, human rationale, provenance text) is treated as
  untrusted display text — rendered only via React's default text
  interpolation, never `dangerouslySetInnerHTML` or raw HTML injection. A
  clickable citation URL requires explicit scheme validation
  (`http:`/`https:` only) before rendering as a link.
- **No targeting- or weapon-style UI.** No crosshair iconography, no
  "engagement"-styled status language, no map-based targeting overlay, and
  no visual treatment resembling a weapons-control or fire-control
  interface anywhere in the Phase 10 UI.
- **No new human-authority mechanism, no machine approval, no autonomous
  action.** Every constraint already stated for Phase 8/Phase 9 above
  continues to apply unchanged: `HumanReview`/`app.review.workflow` remain
  the sole human-decision boundary; no `AnalystOutput`, `VerificationResult`,
  or frontend code may construct or imply a `HumanReview`; no downstream
  automated response, targeting, or autonomous action follows from any
  dashboard interaction.

## Phase 13 controlled agent tool exposure boundary (2026-09-13)

Phase 13 (`docs/adr/0020-define-phase-13-controlled-agent-tool-exposure.md`)
introduces this project's first agent/tool-calling protocol surface — a
local Model Context Protocol (MCP) adapter. The following constraints
govern it, additive to every constraint above, none of which Phase 13
weakens:

- **Local stdio only, permanently within this phase.** The MCP server
  communicates exclusively over local stdio (a subprocess's standard
  input/output). No HTTP MCP transport, no Server-Sent-Events transport,
  no remote MCP, and no network/public listener of any kind exists.
  Any future network-reachable MCP transport is explicitly out of scope
  for Phase 13 and would re-trigger ADR-0009's/ADR-0018 D20's
  authentication-revisit condition, requiring its own separate ADR
  before implementation.
- **Synthetic/research-only data, unchanged.** Every constraint in this
  document's "Mandatory constraints" and "Scenario theming boundaries"
  sections applies to MCP tool output exactly as it applies to every
  other component — synthetic data only, no real people/organizations/
  military units, no operational instructions.
- **Read-only capability surface only.** Phase 13 exposes exactly six
  read-only tools (`list_assessments`, `get_assessment`,
  `get_review_packet`, `get_human_review_disposition`,
  `get_audit_history`, `get_system_readiness`), each reusing an
  already-existing, already-tested application-service function. No
  tool creates, modifies, approves, rejects, or escalates any domain
  state.
- **No autonomous operational action.** An MCP-connected agent may
  retrieve, analyze, summarize, recommend, or prepare information within
  this bounded read-only surface — it may never take an operational
  response action, conduct targeting, execute a cyber operation, or
  autonomously approve a consequential `HumanReview` decision.
- **No network, port, or vulnerability scanning, and no exploit
  execution.** No tool materially equivalent to `network_scan`,
  `port_scan`, `vulnerability_scan`, or any `exploit_*` capability is
  ever exposed — a natural but explicitly forbidden extension for a
  threat-intelligence-themed system, consistent with this document's
  existing prohibition on step-by-step attack/exploitation guidance in
  generated content.
- **No real military operational feeds, classified information, or
  CUI.** Identical to every other component's existing, unweakened
  constraint.
- **No `HumanReview` mutation, and no reviewer impersonation.**
  `HumanReview`/`app.review.workflow` remains the sole authoritative
  human-decision mechanism. No MCP tool may approve, reject, escalate,
  modify, or complete a review, or accept/forward a `reviewer_id`/actor
  parameter of any kind. `get_human_review_disposition` is read-only
  visibility into the existing, authoritative disposition history —
  never itself a decision, and never presented as one.
- **No generic execution tool of any kind.** No `execute_shell`,
  `execute_sql`, `run_python`, `arbitrary_http_request`, `write_file`,
  `delete_file`, `modify_database`, or free-text `search_*`/`query_*`
  tool that forwards unbounded caller text into a query, filter, SQL,
  shell, filesystem, network, or model-execution path is ever exposed.
  Phase 13 must never become a generic execution gateway.
- **No remote MCP, no new authentication mechanism.** `reviewer_id`
  remains, unchanged, an unauthenticated, caller-supplied string; MCP
  tool calls carry no identity claim of any kind. Real authentication
  remains deferred under the same existing conditions this document's
  "Current access-control posture" section already states.

## Phase 16 real public dataset boundary (2026-10-22)

Defined by [ADR-0029](adr/0029-define-phase-16-first-real-public-dataset-vulnerability-prioritization.md)
(Accepted 2026-10-21). The register of sources, with the evidence for each one's terms, is
[`real-data-sources.md`](real-data-sources.md). This section is the project's first and only
exception to the synthetic-only data rule, and it is as narrow as the ADR makes it.

**Allowed, and nothing else:** the CISA Known Exploited Vulnerabilities catalog (CC0), the EPSS
daily scores, and the NVD CVE records, for defensive vulnerability prioritization. A fourth source,
or a use that is not in ADR-0029, needs its own ADR.

**Still forbidden, unchanged:**

- Classified information, CUI, operational military information, government-internal records, real
  intelligence reporting, and protected personal data.
- Non-public data of any kind, and any scanning of or interaction with a real system (the one exception is the
  Phase 19 boundary below, once it takes effect, and it covers a person's own network only).
- Indicator feeds that list addresses, URLs, or hashes of victims or infrastructure until they have
  their own review, and exploit code or proof-of-concept material (the project never fetches or
  stores it; advisory links are references only).
- Autonomous action. The system never patches, blocks, scans, or changes anything. A real
  vulnerability record is decision-support input for a human analyst, not a determination of fact
  and not an instruction. (Phase 19 adds one exception to "scans": the owner's own scan, started by
  their click, under the Phase 19 boundary below, once it takes effect.)
- Any component that combines "read assessment data" with "trigger an external action" without a
  recorded human decision between them.

**Labeling.** Real public records are separate types with a source identifier from the register, the
snapshot hash and date, the source's license identifier, and a data origin of public dataset. They
are never labeled synthetic, and the `is_synthetic` field and the synthetic-generator ingestion gate
on the existing records are unchanged: no real record may be stored as, or passed through, a
synthetic record. Any surface that shows real data says so and does not show the synthetic banner
for it.

**Handling.** Raw snapshots are fetched to a git-ignored local directory and are not committed; only
the manifest format, a small hand-checked fixture of public records, and code are committed. A
source's credentials (the NVD API key, if used) are supplied through the environment, are never
committed or logged, and are never handled by Claude. If a record is found to contain personal or
victim-identifying data, it is dropped, recorded in the snapshot manifest, and reported to the
user.

**Honesty about the data.** The KEV catalog is a sample of what is publicly known to be exploited,
not of all exploitation; an EPSS score is a model output that changes daily and is always cited with
its date. No score the project produces from this data is presented as validated until an evaluation
against real outcomes says so (Phase 17).

## Phase 18 local network observations boundary (2026-11-20)

Defined by [ADR-0030](adr/0030-define-phase-18-passive-network-asset-import-and-topology.md)
(Accepted 2026-11-20). The handling rules are in [`local-network-data.md`](local-network-data.md).
This section adds exactly one data class to the project, and it is as narrow as the ADR makes it.

**Allowed, and nothing else:** a person's **own network observations, imported from files, kept
local**: hosts, addresses, hostnames, open ports, and service and software identifications that the
owner already holds (first Nmap XML output, then a plain CSV asset list), used for defensive asset
inventory, vulnerability matching against the Phase 16 public sources, and a topology view. Any other
input, such as Zeek logs, flow records, ARP or DHCP tables, packet captures, cloud inventories, or
software bills of materials, needs the user's approval of that input and its parsing limits first.

**Passive only.** The application sends no packet to, and opens no connection to, any host named in or
derived from the data. It performs no scan, probe, ping sweep, or banner grab. The mode setting
`NETWORK_DISCOVERY_MODE` is `off` by default; `passive` enables the imports and views; `active` is
reserved and rejected until the Phase 19 boundary below takes effect (work item 19D of ADR-0032). Anything
that shows the data says so with a persistent "local network data" label and never shows the
synthetic banner for it.

**The data never leaves the machine.** No observation, and no value derived from one, is committed to
the repository, uploaded, logged to an external service, or placed in any prompt or request to an
external provider, including the optional analyst provider (Phase 6) and any agent or MCP tool. An
architecture test enforces that the analyst, provider, and MCP modules cannot reach the new record
types. Raw imports and their records live in a git-ignored local directory.

**Ownership is attested.** The importer requires a recorded statement that the data describes a
network the person owns or is authorized to assess. Data from a network the person does not own or is
not authorized to assess, and any third-party or public scan data, is out of scope.

**Personal data.** MAC addresses are kept locally by default and dropped at import only if the owner passes
`--drop-mac` (the ADR-0030 amendment of 2026-11-26, built in work item 19G: see "MAC addresses" below). A hostname can name a
person, so hostnames stay local and never appear in a commit, a README or documentation screenshot, a
test fixture, or any published artifact. Committed fixtures and demos use only the documentation
address ranges `192.0.2.0/24`, `198.51.100.0/24`, and `203.0.113.0/24`, invented private ranges, and
names ending in `.example` or `.invalid`.

**MAC addresses.** Kept locally by default, like host names, with `--drop-mac` to drop them. A kept MAC may appear only in the import's detail API route and the device panel's expanded
details (and, once 19I takes effect, as the key of the local label store described below), and is used only to
recognize the same host across two scans (when both scans recorded the same
usable, universally administered MAC). It is never used for a vendor lookup, and never placed in the import
list route, an assessment (including its notes and evidence), a map label or table row or its search text, a
local report or its export, a log line, error message or URL, the counts-only output of any command, a
screenshot or README, or a committed fixture other than the documentation range and locally administered
addresses the tests use. No analyst, provider, or MCP module in the application can reach the records, so
there is no runtime path from a MAC to a model; file-reading development tools can still open the local
directory, as they can for host names. A cloned MAC can make a rogue device look like a known one while the
original is offline; the rule is decision support, not a security control. **The maker's name that Nmap
reports for a MAC** (the ADR-0030 amendment on the vendor, work item 19H) is kept with the MAC and dropped
with it, is plain text from Nmap's own table, and is used only as a clue and one weak device-type signal. It
appears only in the detail route, the device panel and the table, never in an evidence string, an assessment, a
report or export, a log, a counts output, or a committed file (fixtures use invented makers). Because a device
chooses its own MAC prefix, a maker hint is a clue, never a reason to skip a device.

**Device names the person gives, once 19I takes effect.** A person's own label for a device, up to 80
characters of plain text, stored locally as append-only events (set, change, lock, unlock, clear) beside the
imports and kept per local network. A locked name cannot be changed until the person unlocks it. A name never
influences a device type, status, finding or rule, and never leaves the machine; the store holds the device's
identity key (the MAC, or the address), which is a named, local carrier of that MAC and nothing else in the
store carries one. A label is shown only beside a visible "your label" marker, the address and the inferred
type, and never in the status slot; the server rejects (does not alter) a name with control, format or
direction-override characters; a locked name is refused by the server until unlocked (a guard against accidents,
not against a person with local access); "clear" keeps the history, which only deleting the file removes; and
the server copies the current name into a local report as "your label, as of <time>" when the person chooses.
Labels often name a person, so they follow the host-name rule: never in a commit, README, screenshot or
published artifact, and fixtures use invented labels.

**Statuses are decision support.** Each asset's status (bad, suspicious, good, normal, unknown) is a
deterministic, versioned, explained machine assessment with its evidence and a confidence, shown as not
reviewed. "Good" means only "no known issues as of the dataset date", never "safe". A possible
vulnerability match is never a determination of fact. No status triggers any action.

**Still forbidden, unchanged:**

- Active scanning of any kind **except as the Phase 19 boundary below allows**, exploit code or proof of
  concept, credential testing, and any intrusive check. The Phase 13 prohibition on scanning tools for the
  agent surface stands.
- Remediation, patching, blocking, quarantining, or changing any system. The system never does these.
- Autonomous action, and any component that combines "read assessment data" with "trigger an external
  action" without a recorded human decision between them.
- Classified information, CUI, operational military information, government-internal records, real
  intelligence reporting, and protected personal data beyond what the owner's own network contains and
  keeps local under the rules above.
- Automatic baseline acceptance: a baseline is an earlier import that a person accepts.

**Labeling.** The new records are separate types with a data origin of local network observation and
the import manifest's hash. They are never labeled synthetic or public dataset, and the
`is_synthetic: Literal[True]` schemas, their ingestion gate, and the database are unchanged: no
observation may be stored as, or passed through, a synthetic record.

## Phase 19 active network scan boundary (2026-11-25)

Defined by [ADR-0032](adr/0032-define-phase-19-scan-button-active-nmap-scan-of-the-owners-own-network.md), which is
accepted by the user's merge of the pull request that carries it. This section describes the one thing the earlier
boundaries forbid and this one will allow: a scan the **owner starts from the dashboard, against their own network**, run by
Nmap. It adds nothing else. **Merging this section changes no behavior and takes effect only when work item 19D has
merged:** until then the mode setting `active` is rejected at startup and every "no scan" sentence in this document is
exactly as true as it reads. Where the Phase 13, 16 and 18 sections say the system does not scan, the Phase 19 boundary is
the one stated exception, once it takes effect; it does not extend to the agent tool surface (Phase 13), which keeps its
prohibition unamended.

**Will be allowed, and nothing else:** one Nmap scan at a time, started by a person's click and confirmed by that person, of
a target inside a subnet attached to the person's own machine (or inside private ranges the owner has explicitly allowed),
no larger than one /24, using one of two fixed profiles (Quick: the 100 most common TCP ports; Standard: the 1000 most
common), with service-version detection and traceroute, whose result is saved as a new import through the existing importer.

**Own network, checked by the server.** By default the target must lie inside a subnet directly attached to this machine,
derived by the server; the person may narrow it, never widen it. If the owner sets `NETWORK_SCAN_ALLOWED_RANGES`, any /24
inside those ranges is allowed, and every listed range must lie inside the three IPv4 RFC 1918 blocks (`10.0.0.0/8`,
`172.16.0.0/12`, `192.168.0.0/16`) by explicit containment; anything else is a startup error. The server parses the target
into one IPv4 network and passes only that to Nmap, so hostnames, lists, Nmap range syntax, IPv6, leading zeros, and anything
beginning with a dash are refused before any process starts. Each scan needs the person's recorded statement that they own
the network or are authorized to scan it, the same attestation the importer records, and the confirmation warns that probing
can upset fragile devices.

**The person's act, every time.** A scan is started only by a person's click and confirmation in the dashboard. It is never
started by a schedule, an agent, an MCP tool, the analyst, or any other automated path, and no module under `app/analyst` or
`app/mcp` may import the scan code (an architecture test enforces it). The server cannot tell a person's click from a
program on the same machine that copies the page's requests; protection against a hostile local program is out of scope.

**The program is fixed.** The application runs Nmap, which the person installs themselves; it never bundles, downloads,
installs, or updates Nmap or Npcap, and never requests or acquires administrator rights. Nmap is started without a shell from
an argument list the server builds from a fixed template per profile, with a pinned timing template, rate and retry limit and
a pinned light version-detection intensity. Nothing from the browser, the environment, or a file is placed in an argument
except the validated network. No OS detection, no scripts, no UDP, no all-ports scan, no aggressive mode, no user-supplied
option, and no exploit, proof of concept, credential testing, or intrusive check. Each profile has a hard timeout, after
which the whole process tree is stopped and nothing is saved. The person can cancel at any time; a cancelled, failed, or
timed-out scan saves no import. MAC addresses follow the Phase 18 personal-data rule above, whatever Nmap
reports; the scan adds no option of its own.

**Protected like the only thing it is.** The scan routes are refused unless all four hold: the request comes from loopback and
names a local host; its origin exactly equals the dashboard's own origin and it is JSON; it carries a per-session token the
page obtained (itself from a route that passes the first two checks); and it carries the attestation and no other scan is
running (claimed atomically). Each scan attempt leaves an append-only scan record in the git-ignored local directory (a start
and a finish entry: time, profile, the validated target, Nmap version, attestation, outcome, import hash). Refused attempts
write a fixed reason code and a count, never the raw request, coalesced so a repeated reason is written at most twice a
minute (the first at once, then one line carrying how many more). A failed scan's finish entry may also carry a fixed
failure code (the step that failed) and Nmap's numeric exit code. The record holds no host
name, banner, or other scan content, and a person with file access could still edit it by hand. While a scan runs, every page
shows an "ACTIVE SCAN" label. No login system is added; the access-control posture below is unchanged except that the
browser's write scope widens by these routes, which the ADR-0018 amendment in 19D records, together with the CORS change and
the web process saving assessments after a scan.

**The data and the code stay where they are.** A scan's data is the owner's own network data under the Phase 18 boundary:
local, git-ignored, never committed, never sent to an external service or provider. Nmap's argument list, standard output,
standard error, addresses, and host names are never logged or printed; failure messages are fixed text; the raw scan file lives
only in a git-ignored staging directory and is deleted on every outcome, including a successful hand-off (the importer
keeps its own records, never the file). The code that starts a program
lives in its own package, `app/netscan`, which imports no networking module, and no other package under `app/` or `scripts/`
may import `subprocess`; `app/netobs` stays passive: its guard test is tightened (it also forbids `app.netscan`) with exactly three named
`app.netscan` modules (the hand-off, the scan record and the wiring) allowed to import it. The supported environment is the
application running directly on the person's own Windows machine, as one server process; in a container, or where no attached
private subnet is found, the feature is disabled with a reason.

**Still forbidden, unchanged:** scanning any network the person does not own or is not authorized to scan; any public address
range; any scan above one /24; remediation, patching, blocking, quarantining, or changing any system; autonomous or scheduled
scanning; exploit code or proof of concept; credential testing and any intrusive check; and any data from a scan leaving the
machine.

## Current access-control posture

Sprint 0 through the initial human-review implementation assume a single
"analyst" role with no multi-tenant concerns. This is an explicit,
documented simplification for the academic prototype — **it is not a
production security posture** and must not be mistaken for one. The
dashboard phase (Phase 10) has now arrived, and ADR-0018 D4 records an
explicit, bounded decision that a local-only, **read-only** dashboard
(Tasks 10B–10D) proceeds without implementing authentication — the
browser is simply another local HTTP client issuing `GET` requests
against `localhost`, exactly as `curl`, the CLI scripts, or the existing
test suite already do. `reviewer_id` remains, unchanged, an
unauthenticated, caller-supplied string; the dashboard UI must never
present it as a signed-in or verified identity. Real authentication
remains deferred until one of ADR-0009's/ADR-0018 D20's revisit
conditions fires: the API or dashboard is exposed beyond the developer's
own machine, the browser mutation scope (Task 10E and beyond) widens
past this bounded model, `reviewer_id` (or any other actor field) is
presented anywhere as an authenticated identity, or user/role-specific
authorization is introduced.
