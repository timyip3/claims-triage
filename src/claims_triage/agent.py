from dataclasses import dataclass
from pathlib import Path

from claims_triage.config import Settings
from claims_triage.services.gemini import GeminiAgentService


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
        self.gemini = GeminiAgentService(settings, self.instructions)

    async def run(self, request: AgentRequest) -> AgentResult:
        api_key = self.settings.gemini_api_key
        if api_key is None or not api_key.get_secret_value().strip():
            raise NotImplementedError(
                "Set GEMINI_API_KEY before sending chat requests."
            )

        response = await self.gemini.run(
            message=request.message,
            conversation_id=request.conversation_id,
        )
        return AgentResult(message=response.message, conversation_id=response.conversation_id)


def create_agent(settings: Settings) -> HostedAgent:
    return HostedAgent(settings)

