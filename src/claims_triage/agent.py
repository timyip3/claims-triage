from dataclasses import dataclass
from pathlib import Path

from claims_triage.config import Settings
from claims_triage.services.foundry import FoundryAgentService
from claims_triage.tools.example import echo


@dataclass(frozen=True)
class AgentRequest:
    message: str
    conversation_id: str | None = None


@dataclass(frozen=True)
class AgentResult:
    message: str
    conversation_id: str | None = None


class HostedAgent:
    def __init__(self, settings: Settings) -> None:
        prompt_path = Path(__file__).parent / "prompts" / "system_prompt.txt"
        self.instructions = prompt_path.read_text(encoding="utf-8").strip()
        self.settings = settings
        self.tools = {"echo": echo}
        self.foundry = FoundryAgentService(settings, self.instructions)

    async def run(self, request: AgentRequest) -> AgentResult:
        if not self.settings.project_endpoint:
            raise NotImplementedError(
                "Set AZURE_AI_PROJECT_ENDPOINT before sending chat requests."
            )

        response = await self.foundry.run(
            message=request.message,
            conversationId=request.conversation_id,
        )
        return AgentResult(message=response.message, conversation_id=response.conversation_id)


def create_agent(settings: Settings) -> HostedAgent:
    return HostedAgent(settings)

