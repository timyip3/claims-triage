from dataclasses import dataclass

from azure.ai.projects.aio import AIProjectClient
from azure.ai.projects.models import PromptAgentDefinition
from azure.identity.aio import DefaultAzureCredential
from openai import AsyncOpenAI

from claims_triage.config import Settings


@dataclass(frozen=True)
class FoundryResponse:
    message: str
    conversation_id: str | None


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

        response = await agent.responses.create(
            conversation=conversationId,
            input=message,
        )

        return FoundryResponse(message=response.output_text, conversation_id=conversationId)

