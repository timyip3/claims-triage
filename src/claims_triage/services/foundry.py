import json
import logging
from dataclasses import dataclass
from time import perf_counter

from azure.ai.projects.aio import AIProjectClient
from azure.ai.projects.models import PromptAgentDefinition
from azure.identity.aio import DefaultAzureCredential
from openai import AsyncOpenAI
from openai.types.responses.response_input_param import FunctionCallOutput, ResponseInputParam

from claims_triage.config import Settings
from claims_triage.services.citations.citations_service import handle_citation_omission
from claims_triage.tools.policy.policy import lookup_policy, policy_tool

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FoundryResponse:
    message: str
    conversation_id: str | None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    latency_seconds: float = 0.0


class FoundryAgentService:
    """Microsoft Foundry Agents SDK integration boundary."""

    def __init__(self, settings: Settings, instructions: str) -> None:
        self.settings = settings
        self.instructions = instructions
        self.credential: DefaultAzureCredential | None = None
        self.project: AIProjectClient | None = None
        self.agent: AsyncOpenAI | None = None

    async def start(self) -> None:
        if self.agent is not None or not self.settings.project_endpoint:
            return

        project = self.project
        if project is None:
            credential = DefaultAzureCredential()
            try:
                project = AIProjectClient(
                    endpoint=self.settings.project_endpoint,
                    credential=credential,
                )
            except Exception:
                await credential.close()
                raise
            self.credential = credential
            self.project = project

        await project.agents.create_version(
            agent_name=self.settings.agent_name,
            definition=PromptAgentDefinition(
                model=self.settings.model_deployment_name,
                instructions=self.instructions,
                temperature=self.settings.temperature,
                tools=[policy_tool()],
            ),
        )
        self.agent = project.get_openai_client(agent_name=self.settings.agent_name)

    async def close(self) -> None:
        agent = self.agent
        project = self.project
        credential = self.credential
        self.agent = None
        self.project = None
        self.credential = None

        try:
            if agent is not None:
                await agent.close()
        finally:
            try:
                if project is not None:
                    await project.close()
            finally:
                if credential is not None:
                    await credential.close()

    async def run(self, message: str, conversationId: str | None = None) -> FoundryResponse:
        agent = self.agent

        if agent is None:
            raise RuntimeError("Foundry agent has not been initialized.")

        if conversationId is None:
            conversation = await agent.conversations.create()
            conversationId = conversation.id
        else:
            conversation = await agent.conversations.retrieve(conversation_id=conversationId)

        started_at = perf_counter()
        response = await agent.responses.create(
            conversation=conversationId,
            input=message,
            extra_body={
                "agent_reference": {
                    "name": self.settings.agent_name,
                    "type": "agent_reference",
                }
            },
        )

        if response.status == "failed":
            print(f"Response failed: {response.error}")

        tool_results: list[dict] = []
        for _ in range(5):
            outputs: ResponseInputParam = []
            for item in response.output:
                if item.type == "function_call" and item.name == "lookup_policy":
                    args = json.loads(item.arguments)
                    result = await lookup_policy(args["question"])
                    trimmed = {k: result[k] for k in ("answerable", "answer", "citations")}
                    tool_results.append(trimmed)
                    outputs.append(FunctionCallOutput(
                        type="function_call_output",
                        call_id=item.call_id,
                        output=json.dumps(trimmed),
                    ))
            if not outputs:
                break
            response = await agent.responses.create(input=outputs, conversation=conversation.id)

        final_message, citation_error = handle_citation_omission(
            response.output_text,
            tool_results,
        )

        if citation_error is not None:
            logger.warning("Rejecting Foundry response with invalid citations: %s", citation_error)
            final_message = (
                "I couldn't provide a verified answer because the response did not include "
                "valid citations from the policy documents."
            )

        latency_seconds = round(perf_counter() - started_at, 6)

        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "input_tokens", None)
        output_tokens = getattr(usage, "output_tokens", None)
        total_tokens = getattr(usage, "total_tokens", None)

        return FoundryResponse(
            message=final_message,
            conversation_id=conversationId,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            latency_seconds=latency_seconds,
        )

