# Agent Development Instructions

- Keep application code inside `src/claims_triage`.
- Use Azure Managed Identity or `DefaultAzureCredential`; never commit credentials.
- Keep Foundry SDK integration behind `services/`.
- Keep prompts under `prompts/` and tools under `tools/`.
- Add focused tests for agent behavior and tool contracts.
- Resolve deployment values from `azure.yaml` or `azd env get-values`; do not duplicate azd-managed values.

If you are in VS Code, read the vscode-microsoft-foundry skill first.

