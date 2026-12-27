# 0003. Abstract retrieval and scoring providers from day one

## Status

Accepted

## Context

Retrieval (finding relevant historical evidence) and risk scoring
(generating a threat assessment) are the two places most likely to
eventually use a real ML model, an embedding provider, or an LLM API. If
those are implemented directly against a specific provider's SDK from the
start, later provider changes or additions (or offline/deterministic test
requirements) would force changes throughout `orchestration`, `review`, and
`audit`.

The project's engineering principles explicitly require defining interfaces
before adding real model providers, and using deterministic mock
implementations during the first stages.

## Decision

Define abstract interfaces `Retriever` (in `backend/app/retrieval/interfaces.py`)
and `RiskModel` (in `backend/app/scoring/interfaces.py`) before any concrete
implementation exists. Sprint 0 and the following phases implement only
deterministic mock providers (e.g., keyword/TF-IDF similarity for
retrieval, rule-based weighted scoring for risk) against these interfaces.
Any future real provider (vector database, embedding API, LLM) is added as
a new class implementing the same interface, selected via configuration —
never hard-coded into `orchestration`, `review`, or `audit`.

## Consequences

- `orchestration`, `review`, and `audit` depend only on the abstract
  interfaces, never on a concrete provider — swapping or adding providers
  later touches only the provider implementation and its configuration
  wiring.
- Tests for every module downstream of retrieval/scoring can run fully
  offline and deterministically against the mock implementations,
  independent of any external API availability or cost.
- Introducing a specific LLM or embedding provider is deferred to a later
  phase and will get its own ADR when it happens, including how its API
  key is supplied (environment variable only, per
  `docs/safety-and-scope.md`).
