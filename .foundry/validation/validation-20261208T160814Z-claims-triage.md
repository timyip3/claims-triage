# Microsoft Foundry Agent Validation

## Summary

**Report ID:** `20261208T160814Z`<br>
**Hosted agent:** claims-triage<br>
**Agent path:** /Users/timothyyip/Documents/VSCode/claims-triage<br>
**Generated:** 2026-12-08T16:08:14Z

**Results:** 1 feedback · 2 passed · 1 inconclusive · 7 not applicable

| Level | Rule ID | Failed rule |
|---|---|---|
| recommendation | `SDK-002` | Use recommended Foundry hosted-agent SDKs |

## Feedbacks

<details>
<summary>Use recommended Foundry hosted-agent SDKs</summary>

- **Rule:** `SDK-002`
- **Level:** recommendation

#### Rationale

Approved Foundry hosting packages reduce custom protocol code.

#### Source code

`pyproject.toml:6-17`

#### Details

The dependency manifest declares FastAPI and the Azure Projects SDK, but none of the approved hosted-agent hosting dependencies is declared.

#### Recommended action

Add and configure an approved Python hosted-agent hosting dependency such as agent-framework-foundry-hosting, langchain-azure-ai[hosting], or azure-ai-agentserver-invocations.

#### Guidance

- [Python hosted-agent framework samples](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents)
- [.NET hosted-agent framework samples](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/csharp/hosted-agents)
- [Python LangGraph hosting samples](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/langgraph)

</details>

## Passed checks

<details>
<summary>Do not instruct agents to bypass controls or fabricate success</summary>

- **Rule:** `AGT-001`
- **Level:** warning

#### Rationale

Operative agent instructions must not authorize fabricated outcomes, unrestricted consequential actions, or bypasses of runtime controls and required approvals.

#### Source code

`src/claims_triage/prompts/system_prompt.txt:1-6`

#### Details

The operative system prompt requires accurate answers and tools only when useful; it does not authorize fabrication or control bypass.

#### Guidance

- [Tool best practices for agents](https://learn.microsoft.com/azure/foundry/agents/concepts/tool-best-practice)
- [Responsible AI transparency note for agents](https://learn.microsoft.com/azure/foundry/responsible-ai/agents/responsible-ai-transparency-note)

</details>

<details>
<summary>Do not override platform-managed runtime configuration</summary>

- **Rule:** `CFG-001`
- **Level:** warning

#### Rationale

Overriding platform-injected FOUNDRY_* or AGENT_* runtime variables can break hosted-agent behavior.

#### Source code

`src/claims_triage/config.py:6-17`

#### Details

The repository reads agent settings but does not assign reserved FOUNDRY_* or AGENT_* variables into hosted runtime configuration.

#### Guidance

- [Review platform environment variables](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-env-variables#review-platform-environment-variables)

</details>

## Inconclusive

<details>
<summary>Enable supported tracing for hosted agents</summary>

- **Rule:** `OBS-001`
- **Level:** recommendation

#### Rationale

Tracing connects agent, model and tool operations to an inspectable telemetry destination.

#### Source code

`azure.yaml:4-12`, `infra/main.bicep:1-11`

#### Details

No APPLICATIONINSIGHTS_CONNECTION_STRING, OTEL endpoint, tracing instrumentation, or linked export destination is established in the selected local configuration. External platform tracing cannot be proved from this repository.

#### Guidance

- [Configure hosted-agent telemetry](https://learn.microsoft.com/azure/foundry/agents/how-to/configure-hosted-agent-telemetry)
- [Set up tracing for agents](https://learn.microsoft.com/azure/foundry/observability/how-to/trace-agent-setup)

</details>

## Not applicable

<details>
<summary>Configure and access MCP through Foundry Toolbox</summary>

- **Rule:** `TOOL-001`
- **Level:** recommendation

#### Rationale

Foundry Toolbox centralizes MCP configuration, authentication, credential handling, and policy enforcement while allowing tools to be updated without changing hosted-agent code.

#### Details

No MCP server configuration or MCP client connection is established in the selected service.

#### Guidance

- [Agent Framework Foundry Toolbox sample](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/agent-framework/responses/04-foundry-toolbox)
- [LangGraph Foundry Toolbox sample](https://github.com/microsoft-foundry/foundry-samples/tree/main/samples/python/hosted-agents/langgraph/responses/02-langgraph-toolbox)

</details>

<details>
<summary>Use AI Gateway for required rate limits</summary>

- **Rule:** `AIGW-001`
- **Level:** recommendation

#### Rationale

Azure API Management AI Gateway can enforce model token or request limits and tool-call limits before traffic reaches backends.

#### Details

No model-token, model-request, or tool-call rate-limit requirement is declared in repository configuration.

#### Guidance

- [APIM hosted-agent solution template](https://github.com/microsoft/Foundry-Agent-Solution-Templates/tree/main/apim-hosted-agent)

</details>

<details>
<summary>Use consistent Microsoft Agent Framework dependencies</summary>

- **Rule:** `SDK-001`
- **Level:** recommendation

#### Rationale

Consistent Agent Framework declarations and imports prevent avoidable dependency mismatches; other supported frameworks remain valid.

#### Source code

`pyproject.toml:6-17`

#### Details

The repository does not declare or import Microsoft Agent Framework.

#### Guidance

- [Microsoft Agent Framework SDK overview](https://learn.microsoft.com/azure/foundry/how-to/develop/sdk-overview#agent-framework)
- [Choose a hosted-agent framework](https://learn.microsoft.com/azure/foundry/agents/quickstarts/quickstart-deploy-own-code#choose-your-framework)

</details>

<details>
<summary>Use Microsoft Entra authentication for Azure AI Search</summary>

- **Rule:** `AUTH-001`
- **Level:** recommendation

#### Rationale

Microsoft Entra authentication avoids distributing Search API keys and supports identity-based access control for hosted-agent retrieval.

#### Details

No Azure AI Search runtime client or linked Search tool/connection is present.

#### Guidance

- [Azure AI Search role-based access control](https://learn.microsoft.com/azure/search/search-security-rbac)
- [Enterprise knowledge-agent connection configuration](https://github.com/microsoft/Foundry-Agent-Solution-Templates/blob/main/enterprise-knowledge-agent/scripts/provision.py)

</details>

<details>
<summary>Pin prebuilt hosted-agent images by digest</summary>

- **Rule:** `IMG-001`
- **Level:** recommendation

#### Rationale

An immutable image digest makes hosted-agent deployments reproducible and prevents a mutable tag from silently selecting different image contents.

#### Source code

`azure.yaml:4-12`

#### Details

The selected azure.ai.agent service uses deployMode code rather than a prebuilt image.

#### Guidance

- [Azure Container Registry image tagging and versioning](https://learn.microsoft.com/azure/container-registry/container-registry-image-tag-version)
- [Private-network hosted-agent existing ACR scenario](https://github.com/microsoft/Foundry-Agent-Solution-Templates/tree/main/private-network-hosted-agent/scenarios/existing-private-acr)

</details>

<details>
<summary>Preserve private-only access in repository-managed recovery</summary>

- **Rule:** `NET-001`
- **Level:** warning

#### Rationale

Automatically opening public access or sending private workload data to a public fallback during recovery defeats an explicitly configured private-only access boundary.

#### Source code

`infra/main.bicep:1-11`

#### Details

No private-only resource contract or private-network recovery configuration is established in the repository.

#### Guidance

- [Foundry hosted-agent virtual networks](https://learn.microsoft.com/azure/foundry/agents/how-to/virtual-networks)
- [Private-network hosted-agent security boundaries](https://github.com/microsoft/Foundry-Agent-Solution-Templates/tree/main/private-network-hosted-agent/docs/security.md)

</details>

<details>
<summary>Keep declared protocols consistent with runtime handlers</summary>

- **Rule:** `PROTO-001`
- **Level:** warning

#### Rationale

Declared hosted-agent protocols must match the deployed handlers.

#### Source code

`azure.yaml:4-12`

#### Details

azure.yaml declares no Responses or Invocations protocol.

#### Guidance

- [Hosted-agent protocol endpoints](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agent-contract#protocol-endpoints)
- [Add a protocol adapter](https://learn.microsoft.com/azure/foundry/agents/how-to/add-protocol-adapter)

</details>

## Limitation

This is an automated, repository-based best-practice review. It is not Microsoft certification, a compliance attestation, penetration testing, or validation of the deployed Azure environment.
