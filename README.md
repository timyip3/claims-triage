# Claims Triage Hosted Agent

This project aims to build a claims triage assistant as a Microsoft Foundry AI
agent. The assistant will use retrieval-augmented generation (RAG) over sample
insurance policy documents to help triage claims, with:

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

Configure Foundry with environment variables:

```text
AZURE_AI_PROJECT_ENDPOINT=<project-endpoint>
AZURE_AI_MODEL_DEPLOYMENT_NAME=<model-deployment-name>
AGENT_NAME=claims-triage
```

Press `F5` in VS Code to start the agent with debugging enabled.

## Policy specification

The proposed routing rules are future behavior and are not implemented yet.
See the [claims triage policy specification](docs/claims-triage-policy-spec.md)
for the five sample rules, precedence, safety boundaries, and audit
requirements. These illustrative rules do not determine coverage, liability,
fraud, claim value, or payment.

