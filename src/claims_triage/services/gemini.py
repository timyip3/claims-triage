import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from google import genai
from google.genai.errors import APIError

from claims_triage.config import Settings
from claims_triage.schemas import ClaimFacts
from claims_triage.services.citations.citations_service import (
    NOT_SURE_POLICY_MESSAGE,
    build_citation_retry_prompt,
    build_not_sure_response,
    is_retryable_citation_error,
    validate_citations,
)
from claims_triage.services.llm_protocol import EventCallback
from claims_triage.services.observability import get_logger
from claims_triage.tools.index_search.policy_search_tool import lookup_policy_tool
from claims_triage.tools.policy.policy import lookup_policy

logger = get_logger(__name__)
MAX_TOOL_ROUNDS = 5
MAX_CITATION_RETRIES = 1
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class GeminiResponse:
    message: str
    conversation_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    latency_seconds: float = 0.0
    citations: tuple[str, ...] = ()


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


def _strip_json_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped


class GeminiAgentService:
    """Gemini Interactions API integration boundary with retries, timeouts, and streaming hooks."""

    def __init__(self, settings: Settings, instructions: str) -> None:
        self.settings = settings
        self.instructions = instructions
        extraction_prompt_path = (
            Path(__file__).resolve().parents[1] / "prompts" / "extraction_prompt.txt"
        )
        self.extraction_instructions = (
            extraction_prompt_path.read_text(encoding="utf-8").strip()
            if extraction_prompt_path.is_file()
            else instructions
        )
        self.client: genai.Client | None = None

    async def start(self) -> None:
        if self.client is not None:
            return
        api_key = self.settings.gemini_api_key
        if api_key is not None and api_key.get_secret_value().strip():
            self.client = genai.Client(api_key=api_key.get_secret_value())
        else:
            logger.warning("gemini_api_key_missing_requests_will_fail_503")

    async def close(self) -> None:
        client = self.client
        self.client = None
        if client is not None:
            await client.aio.aclose()

    async def _emit(
        self,
        callback: EventCallback | None,
        event: str,
        data: dict[str, Any],
    ) -> None:
        if callback is None:
            return
        res = callback(event, data)
        if res is not None:
            await res

    async def _create_interaction_with_retry(
        self,
        client: genai.Client,
        request: dict[str, Any],
    ) -> Any:
        attempts = max(1, self.settings.llm_max_retries)
        for attempt in range(1, attempts + 1):
            try:
                return await asyncio.wait_for(
                    client.aio.interactions.create(**request),
                    timeout=self.settings.llm_timeout_seconds,
                )
            except APIError as exc:
                is_retryable = exc.code in RETRYABLE_STATUS_CODES
                if not is_retryable or attempt >= attempts:
                    raise
                delay = self.settings.llm_retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    "gemini_transient_api_error_retrying",
                    code=exc.code,
                    attempt=attempt,
                    delay_seconds=delay,
                )
                await asyncio.sleep(delay)
            except TimeoutError:
                if attempt >= attempts:
                    raise RuntimeError(
                        f"Gemini request timed out after {self.settings.llm_timeout_seconds}s."
                    ) from None
                delay = self.settings.llm_retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    "gemini_timeout_retrying",
                    attempt=attempt,
                    delay_seconds=delay,
                )
                await asyncio.sleep(delay)
        raise RuntimeError("Gemini interaction failed after retries.")

    async def _run_loop(
        self,
        message: str,
        instructions: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
        validate_reply_citations: bool = True,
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
                "system_instruction": instructions,
                "generation_config": {"temperature": self.settings.temperature},
                "tools": [tool_declaration],
                "store": True,
            }
            if previous_interaction_id is not None:
                request["previous_interaction_id"] = previous_interaction_id

            interaction = await self._create_interaction_with_retry(client, request)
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
                            result = await asyncio.to_thread(
                                lookup_policy, question, doc_id=doc_id.strip()
                            )
                        else:
                            result = await asyncio.to_thread(lookup_policy, question)
                    except ValueError as exc:
                        function_results.append(
                            _build_error_function_result(call.name, call.id, str(exc))
                        )
                        continue

                    tool_results.append(result)
                    raw_citations = result.get("citations")
                    citations_found = (
                        [str(c) for c in raw_citations]
                        if isinstance(raw_citations, list)
                        else []
                    )
                    logger.info(
                        "lookup_policy_completed",
                        doc_id=doc_id.strip() if doc_id is not None else None,
                        answerable=result.get("answerable"),
                        citations=citations_found,
                    )
                    await self._emit(
                        event_callback,
                        "tool_call",
                        {
                            "tool": "lookup_policy",
                            "doc_id": doc_id.strip() if doc_id is not None else None,
                            "answerable": bool(result.get("answerable")),
                            "citations": citations_found,
                        },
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

            if validate_reply_citations:
                citation_error = validate_citations(interaction.output_text, tool_results)
                await self._emit(
                    event_callback,
                    "citation_check",
                    {"valid": citation_error is None, "error": citation_error},
                )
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
                    logger.info("retrying_gemini_citation_error", error=citation_error)
                    previous_interaction_id = interaction.id
                    pending_input = build_citation_retry_prompt(citation_error)
                    continue

                logger.warning("rejecting_gemini_invalid_citations", error=citation_error)
                final_message = build_not_sure_response(message)
                response_conversation_id = original_conversation_id
                break
            else:
                final_message = interaction.output_text
                response_conversation_id = interaction.id
                break

        allowed_citations = tuple(
            sorted({str(c) for r in tool_results for c in r.get("citations", [])})
        )
        return GeminiResponse(
            message=final_message,
            conversation_id=response_conversation_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            latency_seconds=round(perf_counter() - started_at, 6),
            citations=allowed_citations,
        )

    async def run(
        self,
        message: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
    ) -> GeminiResponse:
        return await self._run_loop(
            message=message,
            instructions=self.instructions,
            conversation_id=conversation_id,
            event_callback=event_callback,
            validate_reply_citations=True,
        )

    async def extract_facts(
        self,
        message: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
    ) -> tuple[ClaimFacts, GeminiResponse]:
        response = await self._run_loop(
            message=message,
            instructions=self.extraction_instructions,
            conversation_id=conversation_id,
            event_callback=event_callback,
            validate_reply_citations=False,
        )
        raw_json = _strip_json_fences(response.message)
        try:
            facts = ClaimFacts.model_validate_json(raw_json)
        except Exception as exc:
            logger.warning("claim_facts_json_parse_fallback", error=str(exc))
            facts = ClaimFacts(
                summary=response.message,
                citations=list(response.citations),
            )
        # Keep only citations actually returned by lookup_policy in this turn
        allowed = set(response.citations)
        facts.citations = [c for c in facts.citations if c in allowed] if allowed else []
        await self._emit(
            event_callback,
            "citation_check",
            {"valid": True, "citations": facts.citations},
        )
        return facts, response
