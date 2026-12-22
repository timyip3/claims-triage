# Gemini Claims Triage API

This project provides a Gemini-powered claims triage API. It uses
retrieval-augmented generation (RAG) over sample insurance policy documents,
with:

- Human approval required for high-risk cases.
- Guardrails to keep recommendations grounded in policy evidence and support
  safe handling of claim information.
- Audit tracing for agent decisions, retrieved evidence, and approval
  workflows.

The application is implemented with Python and FastAPI.

## Local setup

```bash
source .venv/bin/activate
pip install -e ".[dev]"
```

Start the server:

```bash
python src/claims_triage/main.py
```

Useful endpoints:

- `GET /health`
- `POST /chat`

Configure Gemini with environment variables:

```text
GEMINI_API_KEY=<your-api-key>
GEMINI_MODEL=gemini-helium
```

Press `F5` in VS Code to start the API with debugging enabled.

## Policy RAG

Policy retrieval uses a local BM25 index built from `docs/*_policy.md`; it does
not require Azure AI Search or a remote document store. The `/chat` route is
handled directly by Gemini Interactions, which can call the local BM25 policy
lookup tool. Set `GEMINI_API_KEY` in the Git-ignored `.env` file;
`GEMINI_MODEL` defaults to `gemini-helium`. Interactions are stored by Gemini so
the API can continue conversations with `previous_interaction_id`; retention is
1 day on the free tier and 55 days on the paid tier.

Run the retrieval checks with:

```bash
python -m claims_triage.tools.index_search.check_retrieval
```

## Policy specification

The proposed routing rules are future behavior and are not implemented yet.
See the [claims triage policy specification](docs/claims-triage-policy-spec.md)
for the five sample rules, precedence, safety boundaries, and audit
requirements. These illustrative rules do not determine coverage, liability,
fraud, claim value, or payment.

