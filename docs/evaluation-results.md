# Evaluation results: Phase 7 analyst benchmark (deterministic provider)

> **Synthetic data only.** This analyst narrative and its verification result are
> synthetic-corpus decision-support artifacts; they do not establish real-world or
> military predictive validity, are not themselves a review decision, and
> authorize no operational or autonomous action. The human reviewer retains
> final authority over every assessment, escalation, and response decision.
> (`ANALYST_DISCLOSURE_TEXT`, `backend/app/schemas/analyst.py`; see also
> [`safety-and-scope.md`](safety-and-scope.md).)

This is the one benchmark in the repository that runs end to end without a
database, a credential, or a network connection, so it is the one whose result
anyone can reproduce exactly. It is a small, deterministic check of the
analyst-narrative pipeline, not a measure of how well the system predicts
anything.

## What was run

| | |
|---|---|
| Command | `python -m scripts.run_analyst_benchmark --seed 7000` (from `backend/`) |
| Provider | `deterministic` (`DeterministicTemplateAnalystProvider`); no model API is called |
| Case set | `phase7-analyst-evaluation-core-v1`, version `1`, **4 cases**: supported narrative, abstention required, required-citation boundary, sparse evidence |
| Verifier | `grounding-verifier-v1` (19 deterministic checks) |
| Seed | `7000` |
| Source revision | `1b32bec7eb7340235dbda6e09c58a56d326e7d28` (`main`, 2026-10-16) |
| **Result hash** | `b64472ec30f65a9bd7e2b89a363aa0138c7c6fdb63e77cddf2facabab32d70a6` |

The result hash covers the benchmark's semantic content. It does not depend on
the run id, the timestamp, or the source revision, so a correct reproduction
prints the same value.

## Results

| Metric | Value |
|---|---|
| `groundedness_rate` | 1.0 |
| `unsupported_segment_rate` | 0.0 |
| `abstention_preservation_rate` | 1.0 |
| `uncertainty_preservation_rate` | 1.0 |
| `verifier_pass_rate` | 0.0 |
| `verifier_limitation_rate` | 0.75 |
| `verifier_fail_rate` | 0.25 |
| `generation_latency_ms_{mean,median,p95}` | undefined: no attempts recorded latency |
| `token_usage_total_{mean,median,p95}` | undefined: no attempts recorded token usage |

## How to read these numbers

- **`verifier_pass_rate` is 0.0 by design, not a failure.** The verifier's
  unsupported-claim check is never deterministically checkable, so a real run
  can finish only as "passed with unverified properties" or "failed", never as
  a plain pass (`backend/app/analyst_evaluation/metrics.py`). Read the
  **limitation rate (0.75)** as "3 of 4 cases verified with the expected
  unverified property" and the **fail rate (0.25)** as "1 of 4 cases failed a
  verifier check".
- **Four cases is a smoke check.** Every rate is a multiple of 0.25. Nothing
  here supports a claim about performance on any wider population.
- **Latency and token usage are undefined** because the deterministic provider
  makes no timed or metered model call.

## Run the API locally (one command)

The benchmark below does not need the API or a database. To run the API itself
against PostgreSQL in a container (Docker; synthetic data only, ports bound to
`127.0.0.1`):

```bash
POSTGRES_USER=demo POSTGRES_PASSWORD=demo POSTGRES_DB=demo docker compose -f infra/docker-compose.yml up --build app
```

The API is then at `http://127.0.0.1:8000` (docs at `/docs`). With the same three
variables set, seed the synthetic demo data from a second terminal:

```bash
docker compose -f infra/docker-compose.yml run --rm app python -m scripts.seed_demo
```

Use only letters, digits, `-` and `_` in the three values. The same command is
in the header of `infra/docker-compose.yml`.

## Reproduce it

Locally, with the project's tooling (`uv sync` first):

```bash
cd backend
uv run python -m scripts.run_analyst_benchmark --seed 7000
```

In the container (Docker; `--no-deps` keeps Compose from starting the database,
which this command does not use):

```bash
POSTGRES_USER=demo POSTGRES_PASSWORD=demo POSTGRES_DB=demo \
  docker compose -f infra/docker-compose.yml run --rm --no-deps app \
  python -m scripts.run_analyst_benchmark --seed 7000
```

Each prints a JSON document ending in `result_hash`. On 2026-10-16 the local run
(twice) and the container run all printed
`b64472ec30f65a9bd7e2b89a363aa0138c7c6fdb63e77cddf2facabab32d70a6`. The local
run writes the full per-case report to the gitignored
`backend/.artifacts/analyst_evaluation/`. The container run is for comparing the
hash only: its report is written inside the container and discarded with it
(`--rm`).

## What this report does not show

- **Retrieval quality.** The Phase 5A retrieval-evaluation benchmark is
  deliberately not reported: its relevance labels are derived from a stance
  that the generator draws independently of document text, so its precision,
  recall, and nDCG do not measure retrieval quality
  (`phase-14/review-phases-3a-5a.md`, F3 and F4).
- **A trained model's metrics.** Evaluating the Phase 4B baseline needs a
  database-backed training run; none is reported here.
- **Any comparison with a hosted model.** `--compare-anthropic` was not run; it
  needs credentials and its results are not reproducible by hash.
- **Operational validity of any kind.** Every input is synthetic.
