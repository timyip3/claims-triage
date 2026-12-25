# Agent Development Instructions

- Keep application code inside `src/claims_triage`.
- Configure Gemini with `GEMINI_API_KEY` (and optional `GEMINI_MODEL`, `POLICY_DOCS_DIR`) via environment variables or a Git-ignored `.env`; never commit credentials.
- Keep Gemini SDK integration behind `services/`.
- Keep prompts under `prompts/` and tools under `tools/`.
- Keep policy documents in `docs/*_policy.md` (or set `POLICY_DOCS_DIR` when running outside a repo checkout).
- Add focused tests for agent behavior, citation validation, retrieval, and tool contracts.

