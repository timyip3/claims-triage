import json
import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from google import genai

from claims_triage.config import Settings
from claims_triage.services.citations.citations_service import handle_citation_omission
from claims_triage.tools.index_search.policy_search_tool import lookup_policy_tool
from claims_triage.tools.policy.policy import lookup_policy

logger = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 5


@dataclass(frozen=True)
class GeminiResponse:
    message: str
    conversation_id: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    latency_seconds: float = 0.0


class GeminiAgentService:
    """Gemini Interactions API integration boundary."""

    def __init__(self, settings: Settings, instructions: str) -> None:
        self.settings = settings
        self.instructions = instructions
        self.client: genai.Client | None = None

    async def start(self) -> None:
        if self.client is not None:
            return
        api_key = self.settings.gemini_api_key
        if api_key is not None and api_key.get_secret_value().strip():
            self.client = genai.Client(api_key=api_key.get_secret_value())

    async def close(self) -> None:
        client = self.client
        self.client = None
        if client is not None:
            await client.aio.aclose()

    async def run(
        self,
        message: str,
        conversation_id: str | None = None,
    ) -> GeminiResponse:
        client = self.client
        if client is None:
            raise RuntimeError("Gemini client has not been initialized.")

        started_at = perf_counter()
        previous_interaction_id = conversation_id
        interaction: Any = None
        tool_results: list[dict[str, Any]] = []
        tool_declaration = lookup_policy_tool()
        pending_input: str | list[dict[str, Any]] = message

        for tool_round in range(MAX_TOOL_ROUNDS + 1):
            request: dict[str, Any] = {
                "model": self.settings.gemini_model,
                "input": pending_input,
                "system_instruction": self.instructions,
                "generation_config": {"temperature": self.settings.temperature},
                "tools": [tool_declaration],
                "store": True,
            }
            if previous_interaction_id is not None:
                request["previous_interaction_id"] = previous_interaction_id

            interaction = await client.aio.interactions.create(**request)
            calls = [
                step for step in (interaction.steps or [])
                if step.type == "function_call"
            ]
            if not calls:
                break
            if tool_round == MAX_TOOL_ROUNDS:
                raise RuntimeError(f"Gemini exceeded the {MAX_TOOL_ROUNDS}-round tool limit.")

            function_results: list[dict[str, Any]] = []
            for call in calls:
                if call.name != "lookup_policy":
                    raise RuntimeError(f"Gemini requested unsupported tool: {call.name}")
                arguments = call.arguments
                question = arguments.get("question") if isinstance(arguments, dict) else None
                if not isinstance(question, str) or not question.strip():
                    raise ValueError("lookup_policy requires a non-empty question.")

                result = lookup_policy(question)
                tool_results.append(result)
                function_results.append(
                    {
                        "type": "function_result",
                        "name": call.name,
                        "call_id": call.id,
                        "result": [{"type": "text", "text": json.dumps(result)}],
                    }
                )

            previous_interaction_id = interaction.id
            pending_input = function_results

        if interaction is None or not interaction.output_text:
            raise RuntimeError("Gemini returned no text output.")
        if not interaction.id:
            raise RuntimeError("Gemini returned no interaction ID.")

        final_message, citation_error = handle_citation_omission(
            interaction.output_text,
            tool_results,
        )
        if citation_error is not None:
            logger.warning("Rejecting Gemini response with invalid citations: %s", citation_error)
            final_message = (
                "I couldn't provide a verified answer because the response did not include "
                "valid citations from the policy documents."
            )

        usage = getattr(interaction, "usage", None)
        return GeminiResponse(
            message=final_message,
            conversation_id=interaction.id,
            input_tokens=getattr(usage, "total_input_tokens", None),
            output_tokens=getattr(usage, "total_output_tokens", None),
            total_tokens=getattr(usage, "total_tokens", None),
            latency_seconds=round(perf_counter() - started_at, 6),
        )
