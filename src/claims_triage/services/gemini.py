import json
import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from google import genai

from claims_triage.config import Settings
from claims_triage.services.citations.citations_service import (
    NOT_SURE_POLICY_MESSAGE,
    build_citation_retry_prompt,
    build_not_sure_response,
    is_retryable_citation_error,
    validate_citations,
)
from claims_triage.tools.index_search.policy_search_tool import lookup_policy_tool
from claims_triage.tools.policy.policy import lookup_policy

logger = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 5
MAX_CITATION_RETRIES = 1


@dataclass(frozen=True)
class GeminiResponse:
    message: str
    conversation_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    latency_seconds: float = 0.0


def _add_tokens(current: int | None, value: int | None) -> int | None:
    if value is None:
        return current
    return (current or 0) + value


def _build_error_function_result(name: str, call_id: str, error: str) -> dict[str, Any]:
    return {
        "type": "function_result",
        "name": name,
        "call_id": call_id,
        "is_error": True,
        "result": [{"type": "text", "text": json.dumps({"error": error})}],
    }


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
        else:
            logger.warning("GEMINI_API_KEY is not set; /chat requests will return 503.")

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
        original_conversation_id = conversation_id
        previous_interaction_id = conversation_id
        interaction: Any = None
        tool_results: list[dict[str, Any]] = []
        tool_declaration = lookup_policy_tool()
        tool_rounds = 0
        citation_retries = 0
        input_tokens: int | None = None
        output_tokens: int | None = None
        total_tokens: int | None = None
        pending_input: str | list[dict[str, Any]] = message

        while True:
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
            if not interaction.id:
                raise RuntimeError("Gemini returned no interaction ID.")

            usage = getattr(interaction, "usage", None)
            input_tokens = _add_tokens(input_tokens, getattr(usage, "total_input_tokens", None))
            output_tokens = _add_tokens(output_tokens, getattr(usage, "total_output_tokens", None))
            total_tokens = _add_tokens(total_tokens, getattr(usage, "total_tokens", None))

            status = getattr(interaction, "status", None)
            calls = [
                step for step in (interaction.steps or [])
                if step.type == "function_call"
            ]
            if calls:
                if status is not None and status not in {"requires_action", "completed"}:
                    raise RuntimeError(f"Gemini interaction ended with status: {status}")
                if tool_rounds == MAX_TOOL_ROUNDS:
                    raise RuntimeError(f"Gemini exceeded the {MAX_TOOL_ROUNDS}-round tool limit.")
                tool_rounds += 1

                function_results: list[dict[str, Any]] = []
                for call in calls:
                    if call.name != "lookup_policy":
                        raise RuntimeError(f"Gemini requested unsupported tool: {call.name}")
                    arguments = call.arguments
                    question = arguments.get("question") if isinstance(arguments, dict) else None
                    if not isinstance(question, str) or not question.strip():
                        function_results.append(
                            _build_error_function_result(
                                call.name,
                                call.id,
                                "lookup_policy requires a non-empty question.",
                            )
                        )
                        continue

                    doc_id = arguments.get("doc_id") if isinstance(arguments, dict) else None
                    if doc_id is not None and (not isinstance(doc_id, str) or not doc_id.strip()):
                        function_results.append(
                            _build_error_function_result(
                                call.name,
                                call.id,
                                "doc_id must be a non-empty string when provided.",
                            )
                        )
                        continue

                    try:
                        if doc_id is not None:
                            result = lookup_policy(question, doc_id=doc_id.strip())
                        else:
                            result = lookup_policy(question)
                    except ValueError as exc:
                        function_results.append(
                            _build_error_function_result(call.name, call.id, str(exc))
                        )
                        continue

                    tool_results.append(result)
                    logger.info(
                        "lookup_policy completed doc_id=%s answerable=%s citations=%s",
                        doc_id.strip() if doc_id is not None else None,
                        result.get("answerable"),
                        result.get("citations"),
                    )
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
                continue

            if status is not None and status != "completed":
                raise RuntimeError(f"Gemini interaction ended with status: {status}")
            if not interaction.output_text:
                raise RuntimeError("Gemini returned no text output.")

            citation_error = validate_citations(interaction.output_text, tool_results)
            if citation_error is None:
                if interaction.output_text.strip() == NOT_SURE_POLICY_MESSAGE:
                    final_message = build_not_sure_response(message)
                else:
                    final_message = interaction.output_text
                response_conversation_id = interaction.id
                break

            if (
                is_retryable_citation_error(citation_error)
                and citation_retries < MAX_CITATION_RETRIES
            ):
                citation_retries += 1
                logger.info("Retrying Gemini response for citation error: %s", citation_error)
                previous_interaction_id = interaction.id
                pending_input = build_citation_retry_prompt(citation_error)
                continue

            logger.warning("Rejecting Gemini response with invalid citations: %s", citation_error)
            final_message = build_not_sure_response(message)
            response_conversation_id = original_conversation_id
            break

        return GeminiResponse(
            message=final_message,
            conversation_id=response_conversation_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            latency_seconds=round(perf_counter() - started_at, 6),
        )
