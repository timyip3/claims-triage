# Gemini Claims Triage API

Production-grade Gemini-powered claims triage service built with Python and
FastAPI. It combines LLM-based claim fact extraction, hybrid policy RAG,
deterministic policy routing, input/output guardrails, human-in-the-loop (HITL)
review workflows, SQLite audit persistence, OpenTelemetry observability, and
automated offline/live evaluations.

## Key Capabilities

- **Deterministic Policy Routing (`src/claims_triage/services/routing.py`)**:
  `PolicyRoutingEngine` evaluates extracted `ClaimFacts` against the rules in
  [`docs/claims-triage-policy-spec.md`](docs/claims-triage-policy-spec.md)
  (`emergency`, `legal`, `siu`, `pending_info`, `fast_track`, and fallback
  `adjuster_review`), enforcing rule precedence and `needs_human_approval`.
- **Hybrid Policy RAG (`src/claims_triage/services/search/`)**: Combines local
  BM25 search over `docs/*_policy.md` with Gemini embeddings
  (`gemini-embedding-001`, cached to `data/policy_embeddings.npz`) when
  `ENABLE_HYBRID_SEARCH=true`.
- **Guardrails & Security (`src/claims_triage/services/guardrails.py`, `src/claims_triage/security.py`)**:
  - Pre-LLM PII masking (email, SSN, payment card, account/routing/IBAN, DOB,
    phone) and prompt-injection detection (`400` on high-confidence injection,
    plus mid-claim injection flagging).
  - Input length validation, optional `X-API-Key` / `Bearer` authentication
    (`API_KEY` and `REVIEWER_API_KEY`), and per-IP sliding-window rate limiting.
- **Human-in-the-Loop Reviews (`src/claims_triage/services/audit_store.py`)**:
  High-risk routes (`emergency`, `legal`, `siu`, or flagged prompt injections)
  create `pending_review` records in SQLite (`data/triage_audit.db`) with SLA
  deadlines and `approve`, `override`, or `escalate` actions.
- **Observability**: Structured JSON logging via `structlog`, `X-Request-ID`
  response headers, token/cost tracking, and optional OTLP tracing via
  OpenTelemetry.

## Local Setup

```bash
python -m venv .venv
source .venv/bin/activate
make install
```

Configure environment variables in a Git-ignored `.env` file (see
[`src/claims_triage/config.py`](src/claims_triage/config.py) for all options):

```text
GEMINI_API_KEY=<your-api-key>
GEMINI_MODEL=gemini-helium
LLM_MODE=gemini          # or "mock" for offline local/eval runs
```

Start the API server (default `0.0.0.0:8088`):

```bash
make run
# or: claims-triage
```

Press `F5` in VS Code to start the API with debugging enabled.

## API Endpoints

- `GET /health` — Liveness check.
- `GET /ready` — Readiness check (verifies SQLite audit store and LLM config).
- `POST /chat` — Run claims triage and return a structured `TriageDecision`.
- `POST /chat/stream` — Stream `TriageStreamEvent` Server-Sent Events (`started`,
  `retrieval`, `tool_call`, `citation_check`, `routing`, `completed`, `error`).
- `GET /runs` — List recent triage audit runs (`?limit=20`).
- `GET /runs/{trace_id}` — Fetch a single triage audit record.
- `GET /reviews` — List review queue items (`?status=pending_review|approved|overridden|escalated|all`,
  `?route=...`, `?limit=50`). Uses `REVIEWER_API_KEY` (falls back to `API_KEY`).
- `POST /runs/{trace_id}/review` — Submit a human review (`action`: `approve`,
  `override`, or `escalate`, with `reviewer_id`, optional `notes`, and `routes`
  for overrides).

When `API_KEY` (or `REVIEWER_API_KEY`) is set, pass it via `X-API-Key: <key>` or
`Authorization: Bearer <key>`.

## Docker

```bash
docker compose up --build
```

The Compose configuration in [`docker-compose.yml`](docker-compose.yml) mounts
`./data` to `/app/data` for the SQLite audit database and embedding cache, and
reads environment variables from `.env`.

## Quality Checks & Evaluation

```bash
make lint          # ruff check src tests
make typecheck     # mypy src
make test          # pytest -v
make eval-offline  # offline retrieval + mock-LLM routing/guardrail eval gate
make eval-live     # live Gemini + hybrid RAG eval (requires GEMINI_API_KEY)
```

You can also invoke the evaluation CLI directly with custom thresholds or
datasets:

```bash
claims-triage-eval --mode offline --output data/eval_report.json
```

For standalone retrieval checks:

```bash
python -m claims_triage.tools.index_search.check_retrieval
```

## Policy Specification

See [`docs/claims-triage-policy-spec.md`](docs/claims-triage-policy-spec.md)
for the five sample routing rules, precedence, safety boundaries, and audit
requirements. These illustrative rules do not determine coverage, liability,
fraud, claim value, or payment.
