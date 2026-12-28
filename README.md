# Human-in-the-Loop Agentic AI Framework for Predictive Threat Intelligence

A personal project with capstone-level scope, building a modular, auditable,
human-controlled AI decision-support framework for threat intelligence. The system ingests
synthetic threat-event data, enriches and scores it, and routes every
resulting assessment to a human analyst who holds sole authority to approve,
modify, reject, or escalate it. The system **never** replaces human
judgment, and it never takes autonomous action.

See [`docs/safety-and-scope.md`](docs/safety-and-scope.md) for the mandatory
safety and scope constraints this project operates under,
[`docs/architecture.md`](docs/architecture.md) for the backend module
layout, [`docs/roadmap.md`](docs/roadmap.md) for the canonical
phase-to-scope map, and [`docs/adr/`](docs/adr/) for the architectural
decision records that shape the design.

## Status

**Maturity.** This is a capstone/research prototype: an inspectable,
human-in-the-loop architecture exercised against a synthetic evaluation
environment, with deterministic safety and grounding controls and one
optional external LLM integration. It is **not** production-deployed,
operationally validated, accredited, autonomous, or intended for
operational military use. Nothing in this repository or its output should
be read as a real-world effectiveness claim.

### Try the synthetic showcase

This is a human-in-the-loop research prototype for assessing synthetic threat intelligence. It
presents deterministic assessments, evidence, and analyst narratives for a human reviewer; it is
non-operational and makes no real-world effectiveness claim.

The local showcase has six synthetic assessments, all awaiting a human decision: four have a
complete review packet, analyst narrative, and verification result; one has a packet only; and one
has no packet yet. The seed never makes a review decision: you do, using the form on an assessment
page. Decisions are held in memory and disappear when the API stops.

In Terminal 1, from the repository root, start the showcase API:

```bash
uv run uvicorn app.bootstrap.showcase:showcase_app_factory --factory --app-dir backend --host 127.0.0.1 --port 8000
```

In Terminal 2, install the dashboard dependencies and start the frontend:

```bash
cd frontend && npm ci && npm run dev
```

Open <http://127.0.0.1:5173> to explore the queue and assessment pages.

**Limits to keep in mind:**

- The dashboard's reviewer ID is self-reported.
- An assessment's audit timeline lists only "created" and "submitted for review"; later machine
  steps are audited under their own subject IDs.
- The queue does not show review state; open an assessment to see its review decision.



### Local network observations (Phase 18, optional, off by default)

For the owner of a network, an opt-in and local-only feature: import a scan you ran yourself (an Nmap XML
file or a CSV asset list), see your devices as a map and a table with an inferred type and a machine
assessment, compare against a baseline you accept, and write local reports on a device. **By default the application
sends no packet and runs no scan**; the data stays in a git-ignored folder on your machine, never reaches
an analyst, provider, or MCP module, and nothing is approved or decided by it. It is off unless
`NETWORK_DISCOVERY_MODE=passive` is set. In the separate `active` mode (Phase 19, [ADR-0032](docs/adr/0032-define-phase-19-scan-button-active-nmap-scan-of-the-owners-own-network.md)),
with Nmap installed by you, the local network page's **Scan my network** button can run one Nmap scan of a private
network this computer is attached to (at most 256 addresses), only after you confirm each time, and saves the result as
one more import; nothing else in the application sends a packet. See [docs/local-network-data.md](docs/local-network-data.md) for
how to use it and what it never does, [ADR-0030](docs/adr/0030-define-phase-18-passive-network-asset-import-and-topology.md)
for the decision.

#### Turn on scanning

Scan only a network you own or are authorized to assess. Scanning works on Windows, as a normal
(non-administrator) user.

1. Install [Nmap](https://nmap.org/download.html) yourself. The application never installs or downloads it.
2. Stop the API if it is running (Ctrl+C in its terminal).
3. Start it again in `active` mode. For the showcase API above, from the repository root in PowerShell:

   ```powershell
   $env:NETWORK_DISCOVERY_MODE = "active"
   uv run uvicorn app.bootstrap.showcase:showcase_app_factory --factory --app-dir backend --host 127.0.0.1 --port 8000 --no-proxy-headers
   ```

   If you start the API another way, keep your own command. Set `NETWORK_DISCOVERY_MODE=active`, listen on
   `127.0.0.1`, add `--no-proxy-headers`, run a single process (no `--workers` or `--reload`), and do not set
   `FORWARDED_ALLOW_IPS`.

4. Start the dashboard as above (`npm run dev` in `frontend`), open <http://127.0.0.1:5173>, go to
   **Network**, and select **Scan my network**. It asks you to confirm before each scan.

To stop scanning but keep your imports and the network views, stop the API, run
`$env:NETWORK_DISCOVERY_MODE = "passive"`, and start it again.

To turn the whole local network feature off, stop the API, run `Remove-Item Env:NETWORK_DISCOVERY_MODE`, and start
it again. The **Network** page is then hidden and imports are refused. Your saved files stay on your computer.

The limits on what can be scanned are in [docs/local-network-data.md](docs/local-network-data.md).

### Real public data (Phases 16 and 17)

The assessment pipeline described below runs on synthetic data. Separately, the project can fetch three public
sources (CISA KEV, FIRST EPSS, and NVD CVE records) into hashed, read-only snapshots in a git-ignored folder on your
machine; no snapshot is committed to this repository. They feed an offline evaluation of vulnerability prioritization
and the matching of software seen on your own devices. Nothing here approves, decides, or validates anything. See
[the sources and their terms](docs/real-data-sources.md), [the data notices](docs/data-notices.md), and
[what an evaluation result does and does not show](docs/real-evaluation-disclosure.md).

## System overview (through Phase 13)

```text
Synthetic scenario and source evidence
  -> deterministic scoring and assessment services
  -> optional PostgreSQL persistence (in-memory repositories remain available)

Separate synthetic evidence corpus
  -> deterministic BM25-style retrieval
  -> explanations, claims, citations, and a read-only HumanReviewPacket
  -> optional analyst narrative (deterministic provider by default)
  -> GroundingVerifier (19 deterministic checks; failed output is withheld
     from the default human-facing view)

Persisted application state
  -> FastAPI API and local operator dashboard
       -> a human may submit an explicitly confirmed review
  -> local stdio MCP adapter (six read-only tools)

Human reviewers retain sole authority over every review decision.
```

The assessment, retrieval, and analyst paths use synthetic data. A
`HumanReviewPacket` is read-only context, not a decision. An `AnalystOutput`
that fails verification remains persisted and auditable but is omitted from
the default human-facing view (`AGENT_NARRATIVE_UNAVAILABLE`). The optional
Anthropic narrative provider requires explicit configuration; the default
provider needs no external credential. Phase 4A/4B model training and
benchmarking use separate CLI workflows, while trusted inference is bounded
and synthetic-only. The dashboard submits only explicitly confirmed
`APPROVED`, `REJECTED`, or `ESCALATED` reviews through the existing review
route; MCP cannot create or change a review. See
[`docs/architecture.md`](docs/architecture.md) for the module boundaries and
[`docs/safety-and-scope.md`](docs/safety-and-scope.md) for the data boundaries
(synthetic except where a decision record says otherwise) and the human-authority and
non-operational constraints.

**Phases 7–13 — Evaluation through controlled tools.** Phase 7 adds
deterministic analyst benchmarking; Phase 8 records which review packet
informed a human decision; Phase 9 adds database append-only protections and
terminal-review uniqueness; Phase 10 adds the local dashboard with its
bounded, human-confirmed review action; Phase 11 hardens the existing API
contract; Phase 12 adds local structured logging, request correlation, and
readiness; and Phase 13 adds a local, read-only stdio MCP adapter. See the
[`roadmap`](docs/roadmap.md) for each phase's scope and status.

**Phase 2 — Deterministic assessment, human review, and audit.** The
backend now has a complete, provider-independent vertical slice: a
synthetic event can be scored by a deterministic rule-based engine into a
draft assessment, routed through human review (approve/modify/reject/
escalate), with a full append-only audit trail. See
[`docs/scoring-rules.md`](docs/scoring-rules.md),
[`docs/review-workflow.md`](docs/review-workflow.md), and
[`docs/audit-events.md`](docs/audit-events.md) for the details. Later phases added the API, optional PostgreSQL persistence, and
browser dashboard; the summaries below describe the current system.

**Phase 3A — Application and API layer.** Merged via
PR #4
on 2026-07-21; no submitted GitHub review was recorded; PR CI passed. The Phase 14 review
listed it as out of scope (see the
review record). It adds application
services, async repository protocols, in-memory repository adapters, a FastAPI
interface with
fully separate request/response DTOs, explicit mappers, dependency injection,
and a consistent error envelope. The API starts empty by default, accepts only
generator-attributed synthetic data, and has no authentication — it is a
local-development interface. See [`docs/api-v1.md`](docs/api-v1.md) for the
HTTP contract.

**Phase 3B — PostgreSQL persistence.** Merged via PR #5 on
2026-07-23; no submitted GitHub review was recorded; PR CI passed. The Phase 14 targeted
review covered its persistence, transaction, and audit-immutability slices
(see the targeted review). It adds a
PostgreSQL 17 adapter behind
the same repository protocols Phase 3A defined, via SQLAlchemy 2.0 async and
the asyncpg driver, with Alembic migrations, a Docker Compose dev database,
and Testcontainers-backed integration tests. Database-level audit-immutability
triggers on `audit_events` (`docs/adr/0010-database-audit-immutability-enforcement.md`)
close the item ADR-0004 deferred. See
[`docs/roadmap.md`](docs/roadmap.md) for the canonical phase-to-scope map,
[`docs/adr/0009-phase-3-split-application-layer-before-persistence.md`](docs/adr/0009-phase-3-split-application-layer-before-persistence.md)
for the decision record, and `docs/open-questions.md` for tracked decisions
still pending.

**Phase 4A — Evaluation foundation.** Merged via PR #6 on
2026-07-25; no submitted GitHub review was recorded; PR CI passed. The Phase 14 review
listed it as out of scope (see the review record).
It provides an evaluation-first foundation for future predictive models, built entirely on synthetic data and benchmarked
first against the existing deterministic baseline. Deterministic, versioned
feature extraction and synthetic-truth label definitions (never copied from
the deterministic assessment's own score), immutable checksummed dataset
snapshots, leakage-safe scenario-level temporal splitting, a
model-independent predictor/evaluator contract, classification/ranking/
calibration/abstention/subgroup metrics, a pure deterministic benchmark
runner, sibling PostgreSQL persistence for evaluation records, and a small
read-only evaluation API. Introduces no trained/statistical model, no LLM
integration, and no autonomous operational behavior. Every benchmark result
carries a mandatory disclosure that it applies only to the synthetic
benchmark environment. See
[`docs/evaluation.md`](docs/evaluation.md) for the practitioner-facing
reference and
[`docs/adr/0011-define-phase-4a-evaluation-foundation.md`](docs/adr/0011-define-phase-4a-evaluation-foundation.md)
for the decision record.

**Phase 4B — Trained model and lifecycle governance.** Merged via PR #7 on
2026-07-27; no submitted GitHub review was recorded; PR CI passed. The Phase 14 targeted
review covered its artifact-loader and lifecycle-governance slices
(see the targeted review). It adds
the project's first trained
model — logistic regression only, fit through Phase 4A's existing,
unmodified predictor contract — with sigmoid probability calibration (and
a documented no-calibration fallback), deterministic threshold selection,
and bounded, explainable uncertainty/abstention checks. Every model
artifact is a checksum-verified, self-describing plain-JSON file (no
pickle/joblib/cloudpickle anywhere), stored durably beneath a configured
filesystem root and loaded only through a trusted, tamper-detecting
loader. A model reaches `APPROVED_FOR_SYNTHETIC_EVALUATION` only through
an explicit, human-authorized CLI action, recorded in an append-only
lifecycle-event log and in the central audit trail as
`MODEL_LIFECYCLE_TRANSITIONED`; at most one model may hold that status per
feature/label contract at a time. Training, evaluation, and every
lifecycle-mutating action are CLI-only. The API adds a small read-only
model/training-run surface plus exactly one bounded, synthetic-only
trusted-inference endpoint that never accepts a raw feature payload,
file, or algorithm choice. No second trainable algorithm (no
RandomForest), no LLM/RAG/agentic component, and no authentication are
introduced in this phase. See
[`docs/model-governance.md`](docs/model-governance.md) for the
practitioner-facing reference and
[`docs/adr/0012-define-phase-4b-trained-baseline-models.md`](docs/adr/0012-define-phase-4b-trained-baseline-models.md)
for the decision record.

**Phase 5A — Evidence corpus, retrieval, and explanation.** Merged via PR #8 on
2026-08-08; no submitted GitHub review was recorded; PR CI passed. The Phase 14 targeted
review covered its evidence-boundary and review-packet slices
(see the targeted review). It adds a new,
separate, retrievable
fictional evidence corpus (`EvidenceDocument`/`EvidenceChunk`/
`EvidenceCorpusManifest`, distinct from the existing Phase 2 `EvidenceItem`),
deterministic paragraph/sentence chunking, and a sibling synthetic
evidence-corpus generator. Retrieval is a deterministic, dependency-free,
in-process BM25-style lexical ranker (fixed `k1`/`b` constants, no
embedding/vector/LLM component of any kind) behind a model-independent
`Retriever` protocol, producing a persisted `EvidenceBundle` via a sibling
repository bundle and unit of work. Deterministic logistic-regression and
rules-baseline explanations (`ExplanationPacket`), human-readable
`AnalysisClaim`/`EvidenceCitation`/`ClaimEvidenceLink` records, and a
read-only `HumanReviewPacket` composition are built from an already-retrieved
bundle and explanation — the packet can never itself submit, approve,
reject, or escalate a review. Retrieval-evaluation ground truth
(`RetrievalGroundTruthLabel`) is separated from retrieval/explanation/claim/API
code paths, but the Phase 14 review found that isolation is enforced on field
names only: `evidentiary_stance` is retrievable, appears as each ranked item's
classification, and is counted in review packets (F3). The review also found
that stance is drawn independently of document text, so precision, recall, and
nDCG against these labels do not measure retrieval quality (F4; inferred from
generator code, and the benchmark was not run). See the
targeted review for the findings and
their scope. Every retrieval, explanation, claim,
and evaluation result carries a mandatory disclosure that it is a
synthetic-corpus diagnostic, not a real-world retrieval-effectiveness claim.
Nine CLI scripts add the first command-line entry points for the previously
CLI-less Phase 5A services; the API adds five read-only (`GET` only) routes
for evidence, evidence bundles, explanations, review packets, and evaluation
results — no HTTP endpoint accepts a document, triggers corpus generation,
executes retrieval, or runs a benchmark. No LLM, RAG, vector database,
embedding-based retrieval, real-world data ingestion, or autonomous
operational action is introduced in this phase. See
[`docs/architecture.md`](docs/architecture.md) for the practitioner-facing
reference and
[`docs/adr/0013-define-phase-5a-evidence-retrieval-and-explanation.md`](docs/adr/0013-define-phase-5a-evidence-retrieval-and-explanation.md)
for the decision record.

**Phase 6 is implemented, merged, and accepted
(`docs/adr/0014-define-phase-6-constrained-agentic-analyst-and-deterministic-verification.md`):**
exactly one LLM-backed reasoning step —
`AnalystAgent.generate()` (`backend/app/analyst/agent.py`) — synthesizes
Phase 5A's already-trusted `HumanReviewPacket`/`AnalysisClaim`/
`EvidenceCitation` records into a structured, segment-cited `AnalystOutput`,
gated by exactly one deterministic verifier, `GroundingVerifier`
(`backend/app/analyst/verifier.py`, nineteen machine-checkable invariants;
no model call, no network, no filesystem or database I/O). The narrative
provider is selected via configuration
(`AnalystModelProvider`, `backend/app/analyst/interfaces.py`):
`DeterministicTemplateAnalystProvider` is the permanent, credential-free
default; `AnthropicAnalystProvider` is optional and requires explicit opt-in
(`ANALYST_PROVIDER=anthropic`) plus `ANTHROPIC_API_KEY`/`ANALYST_MODEL_ID`
only when selected — **normal development, testing, and demonstration
require no external credential of any kind.** Every generation attempt,
output, and verification result is persisted (a sibling
`AnalystRepositoryBundle`) and audited in full; only an `AnalystOutput`
whose verification passes composes into the default human-facing
`HumanReviewPacket` view — anything else remains retrievable through
dedicated read-only endpoints but is shown by default as
`AGENT_NARRATIVE_UNAVAILABLE`. Neither the agent nor the verifier can
approve, escalate, or act; human reviewers' approve/modify/reject/escalate
authority is completely unchanged. Narrative generation is CLI-only
(`backend/scripts/generate_analyst_narrative.py`); the API adds only
bounded, `GET`-only routes (`backend/app/api/v1/routes/analyst.py`).

**Phase 7 — Analyst Evaluation, Benchmarking, and Reproducibility — is
implemented**
(`docs/adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md`).
Phase 7 adds `backend/app/analyst_evaluation/`: deterministic, seeded
synthetic evaluation cases (`cases.py`); thirteen deterministic/
observational metric functions computed directly from the pipeline's own
produced output (`metrics.py`) -- groundedness, unsupported-segment rate,
verifier pass/fail/limitation rates, abstention/uncertainty preservation
rates, and latency/token-usage mean/median/p95; a file-based
(non-persisted), serial benchmark runner that assembles a versioned,
deterministically-hashable `AnalystBenchmarkManifest` (`benchmark.py`);
and a provider-neutral deterministic-vs-Anthropic comparison
(`comparison.py`). `backend/scripts/run_analyst_benchmark.py` is the one
CLI entry point. By default (no flags) it exercises the deterministic
provider only -- credential-free, network-free, and independent of any
`ANALYST_PROVIDER` environment setting -- and writes a gitignored JSON
report under `backend/.artifacts/analyst_evaluation/`. Passing the
explicit, opt-in `--compare-anthropic` flag additionally runs the
identical case set through the real Anthropic provider (requires
`ANTHROPIC_API_KEY`/`ANALYST_MODEL_ID`; a missing credential is a clean,
typed skip, never a failure) and writes a second, provider-neutral
comparison artifact -- signed metric deltas only, never an automatic
winner/ranking, never a raw provider response, and never asserted
reproducible by hash the way the deterministic run is.
`backend/tests/integration/test_end_to_end_agentic_workflow.py` is a
fully deterministic, network-free, credential-free integration test
proving the complete pipeline -- synthetic scenario generation through
fail-closed human-facing composition eligibility -- interoperates end to
end. Phase 7 introduces no new AI capability, no new provider beyond the
existing optional Anthropic adapter, and no change to
`GroundingVerifier`'s nineteen checks; every benchmark/comparison
artifact is a reproducible research artifact, not persisted operational
state, and carries the same mandatory synthetic-only,
decision-support-not-fact disclosure as every other model-generated
output in this project.

**Phase 8 — Human-Review Provenance and Authority Boundary — is implemented**
(`docs/adr/0016-define-phase-8-human-review-provenance-and-authority-boundary.md`).
Phase 8 builds no new human-decision mechanism: the existing, unmodified
Phase 2 `HumanReview`/`app.review.workflow` mechanism remains the sole
human-authority boundary, with no duplicate decision aggregate introduced.
It adds one additive provenance field, `HumanReview.reviewed_packet_id:
UUID | None`, recording which `HumanReviewPacket` (if any) a reviewer was
looking at when deciding; `backend/scripts/complete_review.py`, the first
CLI entry point for the review-write path; a widened existing
`POST /assessments/{id}/reviews` request/response DTO plus a
`current_human_review` field on the review-packet read route (no new
route); and `backend/tests/unit/test_human_authority_boundary.py`, a
mechanical, AST-based test proving no machine-side package
(`app.analyst`/`app.analyst_evaluation`) can import the human-review write
path. A human may still act on an `Assessment`/`HumanReviewPacket`
regardless of analyst-narrative or verification state; `reviewed_packet_id`
is optional metadata a human may supply, never a prerequisite.

**Phase 9 — Audit Hardening and Integrity Enforcement — is implemented**
(`docs/adr/0017-define-phase-9-audit-hardening-and-integrity-enforcement.md`).
`human_reviews` now carries PostgreSQL database-level append-only
enforcement — `UPDATE`/`DELETE`/`TRUNCATE` are rejected while the
enforcement mechanism remains installed — mirroring the existing
trigger pattern already applied to `audit_events`/`generation_attempts`/
`verification_results`/`model_lifecycle_events` (ADR-0010). PostgreSQL now
also enforces at most one **terminal** `HumanReview` (`APPROVED`/
`MODIFIED`/`REJECTED`) per assessment via a partial unique index;
`ESCALATED` remains non-terminal and unconstrained by it. This closes the
concurrent terminal-review race previously disclosed, but not fixed, by
ADR-0016 D13. A conflicting concurrent write surfaces through bounded
`terminal_review_conflict` semantics, reusing the existing API/CLI
error-mapping conventions — no new route and no new CLI command are added.
The existing application-level finalized-state check
(`app.review.workflow`) remains in place and authoritative for the
ordinary, non-concurrent case. Neither mechanism is cryptographic
immutability, non-repudiation, or authenticated-reviewer-identity
protection, neither defends against a privileged database operator who
first removes the enforcement, and neither is a production-readiness or
deployment-readiness claim. See ADR-0017 for the full decision record.

**Phase 11 — API Contract Hardening — merged to `main` via PR #19,
post-merge verified, and closed.** Tasks 11A (API documentation
closeout), 11B (targeted HTTP error-contract regression hardening), and
11C (a read-only frontend/backend API contract drift audit, finding zero
actionable drift) are all complete. Phase 11 adds no new route, no
authentication, no CORS change, and no change to `HumanReview` authority
— see [`docs/roadmap.md`](docs/roadmap.md) for the full task breakdown.

**Phase 12 — Observability and Operational Hardening — merged to `main`
via PR #20, post-merge verified, and closed**
(`docs/adr/0019-define-phase-12-observability-and-operational-hardening.md`).
Tasks 12A–12E (roadmap/architecture decision; structured operational
logging shared by FastAPI and CLI paths; an `X-Request-ID` HTTP request
correlation identifier; a `GET /ready` dependency-readiness endpoint; and
documentation/integration closeout) are all complete. Phase 12 remains
local-development-only: no production/public deployment, no new
authentication, no new mutation surface, no external observability
service or credential, no MCP exposure, and no change to `HumanReview`
authority. See [`docs/roadmap.md`](docs/roadmap.md) for the full task breakdown.

**Phase 13 — Controlled Agent Tool Exposure (MCP Adapter, Read-Only
Capability Surface) — merged to `main` via PR #22, post-merge verified,
and closed**
(`docs/adr/0020-define-phase-13-controlled-agent-tool-exposure.md`).
Tasks 13A–13E (architecture/ADR lock; MCP scaffold and the first two
tools; the remaining four read-only tools; adversarial/security/integration
hardening; and documentation/integration closeout) are all complete.
Phase 13 adds a thin, local, stdio-only, read-only MCP
adapter over the existing application-service layer, which remains
authoritative. It exposes exactly six tools: `get_system_readiness`,
`get_assessment`, `list_assessments`, `get_review_packet`,
`get_human_review_disposition`, and `get_audit_history`. It adds no
mutation of any kind (no `HumanReview` creation, approval, rejection,
escalation, or modification), no remote MCP transport, no authentication
identity claim, no new HTTP route, and no frontend change; MCP reads are
logged operationally only and never create an `AuditEvent`. Phase 13
introduces no network listener and no new network or authentication
boundary; the previously defined authentication-revisit condition is not
triggered by this scope. See
[`docs/architecture.md`](docs/architecture.md) for the layering and
runtime, and [`docs/roadmap.md`](docs/roadmap.md) for the task history.

**Phase 14 — Release readiness and closeout.** Defined by ADR-0026, this
accepted phase adds no product capability, schema, migration, or dependency.
Tasks C1–C8 and X1–X4 have all merged to `main`. Phase 14 was closed out on
2026-10-16 after every ADR-0026 exit criterion was checked against `main`; see
the Phase 14 closeout record for
the evidence and the accepted follow-ups.

**Phase 15 — Pre-publication demo and UI/UX pass.** Work items complete (the
second usability round has landed); the phase closes with the owner's
public-or-private decision. Defined
by ADR-0028.
It adds a synthetic showcase and polishes the human-review dashboard without
adding a route, schema, migration, dependency, or mutation surface. See the
ADR's work-item table for the task breakdown and the [roadmap](docs/roadmap.md) for its status.

## Data

All data used by this project is **synthetic and fictitious**. No real
person, organization, or classified/CUI/government-internal information is
used. See `docs/safety-and-scope.md` for the full policy.

## Development

Install Python dependencies from the repository root with
[`uv`](https://docs.astral.sh/uv/):

```bash
uv sync
```

### Run the in-memory demo

This local profile loads deterministic synthetic source data into in-memory
repositories and starts the API on loopback. It needs no database or Docker.
It does not pre-create assessments or human reviews.

```bash
uv run uvicorn app.bootstrap.demo:demo_app_factory --factory --app-dir backend --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/docs` to inspect the API. The default
`app.api.app:create_app` factory remains empty by default; the demo factory is
the explicit opt-in that loads sample source data.

### Run the API with PostgreSQL

The Docker Compose stack runs PostgreSQL and the API locally. The API applies
its Alembic migrations on startup. Use simple local demo values containing only
letters, digits, `-`, or `_` for the three PostgreSQL variables.

Bash:

```bash
POSTGRES_USER=demo POSTGRES_PASSWORD=demo POSTGRES_DB=demo docker compose -f infra/docker-compose.yml up --build app
```

PowerShell:

```powershell
$env:POSTGRES_USER = "demo"
$env:POSTGRES_PASSWORD = "demo"
$env:POSTGRES_DB = "demo"
docker compose -f infra/docker-compose.yml up --build app
```

The API is at `http://127.0.0.1:8000` and its OpenAPI UI is at `/docs`. In a
second terminal, set the same three environment variables and seed an empty
migrated database:

```bash
docker compose -f infra/docker-compose.yml run --rm app python -m scripts.seed_demo
```

The seed command prints counts for synthetic entities, observed events, and
evidence. It creates no assessment or human review; rerunning against the same
populated database returns a duplicate-identifier error without changing data.

### Checks

```bash
uv run pytest
uv run ruff check .
uv run mypy backend
uv run alembic -c backend/alembic.ini heads
```

The test suite covers unit, integration, API, contract, security, CLI, MCP, and
database behavior. PostgreSQL-backed tests use Testcontainers and require a
reachable Docker daemon; without one they are skipped cleanly rather than
failing.

### Reproduce the analyst benchmark

The fixed-seed benchmark and its result are documented in
[`docs/evaluation-results.md`](docs/evaluation-results.md). After `uv sync`,
run locally from `backend/`:

```bash
uv run python -m scripts.run_analyst_benchmark --seed 7000
```

The container command uses `--no-deps` because this benchmark does not use the
database:

```bash
POSTGRES_USER=demo POSTGRES_PASSWORD=demo POSTGRES_DB=demo \
  docker compose -f infra/docker-compose.yml run --rm --no-deps app \
  python -m scripts.run_analyst_benchmark --seed 7000
```

The container run is for comparing the result hash only; its report is
discarded with the container. The Phase 5A retrieval metrics are not a
retrieval-quality result (see F3/F4 in the targeted review).

### Project guidance and frontend checks

This repository is a read-only showcase: pull requests and issues are turned off.
The frontend checks are (`npm run lint`, `npm run typecheck`, `npm run test:run`, and `npm run build`);
the [frontend CI workflow](.github/workflows/frontend-ci.yml) runs these checks
and the production dependency audit. The project uses the MIT
[`LICENSE`](LICENSE). Security reporting is described in
[`SECURITY.md`](SECURITY.md).

### Local MCP server (Phase 13)

The core application does not require the MCP SDK. The local stdio MCP
server does: it is available in the normal development environment
(`uv sync`, whose `dev` group includes it) or via `uv sync --extra mcp`.
An approved local MCP client launches it as a subprocess over stdio —
it opens no network listener:

```bash
cd backend && uv run python -m scripts.run_mcp_server
```

It honors the same `REPOSITORY_BACKEND`/`DATABASE_URL`/`LOG_LEVEL`
settings as the API; operational logs go to `stderr`, leaving `stdout`
for the MCP protocol.

### Frontend (Phase 10)

Task 10B adds a React/TypeScript/Vite operator dashboard under `frontend/`.
It is **predominantly read-oriented**, and, as of Task 10E, also includes
one narrowly approved browser mutation workflow — `HumanReview` submission
via `POST /api/v1/assessments/{assessment_id}/reviews` — requiring
explicit human confirmation and supporting only
`APPROVED`/`REJECTED`/`ESCALATED` (`MODIFIED` remains deferred). Like the
rest of this project, it works only with **synthetic, non-operational
data**; the mutation is local-development-only, uses a self-reported,
unauthenticated `reviewer_id`, and never grants any real-world operational
authority — the backend's authoritative `GET /assessments/{id}/reviews`
remains the sole `HumanReview` disposition source. **Task 10F
(axe-based automated accessibility checks, cumulative integration
coverage, and documentation closeout) is merged to `main` via PR #18,
post-merge verified, and closed — Phase 10's operator dashboard and
`HumanReview` mutation workflow, together with this closeout coverage,
are complete and merged to `main`.** Run it against the
backend API in two separate terminals. For an empty dashboard, use the
`app.bootstrap.demo:demo_app_factory` command in "Run the in-memory demo" above;
that demo seeds source data but does not create assessments or reviews.

```bash
# Terminal 1 (repository root) -- the seeded, in-memory showcase API:
uv run uvicorn app.bootstrap.showcase:showcase_app_factory --factory --app-dir backend --host 127.0.0.1 --port 8000

# Terminal 2 -- the dashboard:
cd frontend
npm ci
npm run dev
```

- Backend API: `http://127.0.0.1:8000`
- Dashboard: `http://127.0.0.1:5173`

The backend only accepts cross-origin browser requests from these exact
two loopback dev origins (`http://127.0.0.1:5173` and
`http://localhost:5173`), `GET, POST` (widened from `GET`-only by Task
10E.2, for the one already-existing HumanReview-completion route — the
dashboard's own application code is restricted to that one
`POST /api/v1/assessments/{assessment_id}/reviews` call, see the
"Frontend (Phase 10)" note above), no wildcard, no credentials — see `docs/api-v1.md`
and ADR-0018 D9 for the full CORS policy. Other frontend commands:
`npm run build`, `npm run typecheck`, `npm run test:run`,
`npm run lint` (see `frontend/package.json`).

### Third-party fonts

The dashboard serves three open fonts from its own origin (no external font host): Inter, JetBrains Mono, and Space
Grotesk, as Latin subsets under `frontend/src/assets/fonts/`. Each is under the SIL Open Font License 1.1, and each
folder carries its license text.

## Repository Layout

- `backend/app/schemas/` — Pydantic domain models (Assessment, HumanReview, AuditEvent, ...).
- `backend/app/scoring/`, `backend/app/review/`, `backend/app/audit/`, `backend/app/orchestration/` — deterministic scoring, human-review workflow, audit trail, and their composition (Phase 2; see `docs/architecture.md`).
- `backend/app/repositories/`, `backend/app/adapters/`, `backend/app/services/`, `backend/app/api/`, `backend/app/clock.py`, `backend/app/bootstrap/` — Phase 3A application/API layer: repository protocols, in-memory adapters, use cases, FastAPI transport, injected clock, and the opt-in demo bootstrap.
- `backend/app/bootstrap/showcase.py` — Phase 15's opt-in in-memory showcase factory, which builds synthetic assessments and their review packets, narratives, and verification results without making a human decision.
- `backend/app/db/`, `backend/app/adapters/postgres/` — Phase 3B persistence: SQLAlchemy engine/session construction and Core table metadata, and the PostgreSQL implementations of the Phase 3A repository protocols (alongside the existing in-memory adapter in `backend/app/adapters/memory.py`). See `docs/architecture.md`.
- `backend/alembic/` — Phase 3B Alembic migrations (async template, asyncpg), including the audit-immutability triggers migration (ADR-0010).
- `backend/synthetic_data/` — the deterministic synthetic-data generator.
- `backend/app/features/`, `backend/app/labeling/`, `backend/app/evaluation/` — Phase 4A pure modules: versioned feature extraction, synthetic-truth label derivation, the predictor/evaluator contract, dataset snapshots, leakage-safe splitting, metrics, and the deterministic benchmark runner. See `docs/evaluation.md`.
- `backend/app/db/evaluation_models.py`, `backend/app/repositories/evaluation_*.py`, `backend/app/adapters/memory_evaluation.py`, `backend/app/adapters/postgres/evaluation_*.py` — Phase 4A evaluation persistence: a sibling repository bundle/unit-of-work alongside the Phase 3A/3B one, never an extension of it (see ADR-0011).
- `backend/app/services/evaluation.py`, `backend/app/api/v1/routes/evaluation.py` — Phase 4A application services (dataset-snapshot/benchmark-run use cases) and the bounded, read-only evaluation API.
- `backend/app/training/` — Phase 4B pure modules: preprocessing, hyperparameter selection, calibration, threshold/abstention policy, the canonical artifact schema, and the trained predictor adapter. See `docs/model-governance.md`.
- `backend/app/db/training_models.py`, `backend/app/repositories/training_*.py`, `backend/app/adapters/memory_training.py`, `backend/app/adapters/postgres/training_*.py` — Phase 4B training/model-governance persistence: a sibling repository bundle/unit-of-work (see ADR-0012).
- `backend/app/adapters/filesystem_artifact_store.py`, `backend/app/adapters/memory_artifact_store.py`, `backend/app/services/artifact_loader.py` — durable, path-confined model-artifact storage and the trusted, checksum/manifest-verifying loader.
- `backend/app/services/training.py`, `backend/app/services/inference.py`, `backend/app/api/v1/routes/{models,training_runs}.py` — Phase 4B application services (training/lifecycle/evaluation use cases, bounded trusted inference) and the read-only model/training-run API plus the one bounded inference endpoint.
- `backend/app/retrieval/`, `backend/app/retrieval_evaluation/`, `backend/app/explanation/`, `backend/app/claims/` — Phase 5A pure modules: deterministic chunking, normalization/tokenization, query construction, the dependency-free BM25-style lexical retriever, retrieval-evaluation metrics, deterministic logistic-regression/rules-baseline explanations, and claim/citation/human-review-packet construction. See `docs/architecture.md`.
- `backend/app/db/{evidence_corpus,retrieval_run,explanation,claims,retrieval_evaluation}_models.py`, `backend/app/repositories/retrieval_*.py`, `backend/app/adapters/memory_retrieval.py`, `backend/app/adapters/postgres/retrieval_*.py` — Phase 5A persistence: a sibling repository bundle/unit-of-work alongside the Phase 3A/3B, 4A, and 4B ones (see ADR-0013).
- `backend/app/services/{evidence_corpus,retrieval,explanation,claims,review_packet,retrieval_evaluation}.py`, `backend/app/api/v1/routes/{evidence,evidence_bundles,explanations,review_packets,retrieval_evaluation}.py` — Phase 5A application services and the bounded, read-only evidence/retrieval/explanation/review-packet/evaluation API.
- `backend/app/analyst/` — Phase 6 pure/adapter modules: `interfaces.py` (`AnalystModelProvider` protocol), `context_builder.py` (Task 6B, deterministic prompt/context construction), `verifier.py` (Task 6C, `GroundingVerifier`, 19 deterministic checks), `agent.py` (Task 6E, `AnalystAgent` orchestration), `providers/deterministic_template.py` (default provider) and `providers/anthropic.py` (Task 6F, optional adapter), plus `prompts.py`, `diagnostics.py`, `entity_vocabulary.py`, `schema_registry.py`, `errors.py`. See `docs/architecture.md`.
- `backend/app/db/analyst_models.py`, `backend/app/repositories/analyst_*.py`, `backend/app/adapters/memory_analyst.py`, `backend/app/adapters/postgres/analyst_*.py` — Phase 6 Task 6D persistence: a sibling repository bundle/unit-of-work (`AnalystRepositoryBundle`) alongside the Phase 3A/3B, 4A, 4B, and 5A ones (see ADR-0014 D11).
- `backend/app/services/analyst.py`, `backend/app/api/v1/routes/analyst.py` — Phase 6 application services (narrative generation, read-only lookups) and the bounded, `GET`-only analyst API.
- `backend/app/analyst_evaluation/` — Phase 7: a deterministic, seeded synthetic case set (`cases.py`), thirteen metric functions (`metrics.py`), a provider-agnostic benchmark runner with a deterministic result hash (`benchmark.py`), and a provider-neutral deterministic-vs-Anthropic comparison (`comparison.py`). See ADR-0015.
- `backend/app/mcp/` — Phase 13 local, stdio-only, read-only MCP adapter: `server.py` (the single composition root, process lifecycle, and closed six-tool dispatch), `tools.py` (tool handlers over the approved application services), and `schemas.py` (bounded MCP input/output schemas). See ADR-0020.
- `backend/app/db/readiness.py` — Phase 13's shared PostgreSQL connectivity probe, extracted from `GET /ready` and called by both that route and the `get_system_readiness` MCP tool.
- `backend/scripts/` — the project's CLI: training, evaluation, and every lifecycle-mutating action (approve/reject/retire/mark-candidate), plus read-only lookups; Phase 5A adds nine further scripts for evidence-corpus generation, retrieval, retrieval-benchmark runs, and explanation/review-packet construction, plus their read-only lookups; Phase 6 adds `generate_analyst_narrative.py` (state-changing) and `get_analyst_output.py` (read-only); Phase 7 adds `run_analyst_benchmark.py` (writes a local, gitignored benchmark report; performs no database persistence and no audit-trail write); Phase 13 adds `run_mcp_server.py`, the local stdio MCP server entry point; Phase 14 adds `seed_demo.py` for synthetic PostgreSQL source data.
- `backend/tests/` — unit, security, integration, API (`api/`), repository-contract (`contract/`), CLI (`scripts/`), Phase 3B+ database-only (`db/`), and Phase 13 MCP runtime/integration (`mcp/`) tests. MCP tests also live under `unit/mcp/`, `security/`, `db/`, and `scripts/` — see `docs/architecture.md`'s test-layout table.
- `frontend/` — Phase 10 React/TypeScript/Vite operator dashboard: predominantly read-oriented, with one narrowly approved `HumanReview` mutation workflow (Task 10E) that connects to the backend API over the bounded CORS policy. See "Frontend (Phase 10)" above.
- `docs/` — roadmap, architecture decision records, safety/scope policy, open questions, and `evaluation-results.md`.
- `infra/` — Docker Compose configuration, `Dockerfile`, and `Dockerfile.dockerignore` for the local PostgreSQL-backed API container.
- `backend/scripts/seed_demo.py` — seeds synthetic PostgreSQL source data for the local demo.
- `.github/workflows/frontend-ci.yml` — frontend lint, typecheck, tests, build, and production dependency audit.
- `SECURITY.md`, `LICENSE` — security reporting guidance and the MIT license.
