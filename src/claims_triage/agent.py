import asyncio
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any, Literal, cast

from claims_triage.config import Settings
from claims_triage.schemas import ReviewStatus, TriageDecision, TriageStreamEvent
from claims_triage.services.audit_store import AuditStore
from claims_triage.services.gemini import GeminiAgentService
from claims_triage.services.guardrails import (
    GuardrailResult,
    GuardrailViolationError,
    apply_input_guardrails,
)
from claims_triage.services.llm_protocol import EventCallback, LLMProvider, MockLLMService
from claims_triage.services.observability import (
    bind_trace_id,
    estimate_cost_usd,
    get_logger,
    get_tracer,
)
from claims_triage.services.routing import PolicyRoutingEngine, format_triage_message

logger = get_logger(__name__)
tracer = get_tracer(__name__)


@dataclass(frozen=True)
class AgentRequest:
    message: str
    conversation_id: str | None = None


class HostedAgent:
    """Two-stage claims triage agent: LLM fact extraction + deterministic policy routing."""

    def __init__(self, settings: Settings) -> None:
        prompt_path = Path(__file__).parent / "prompts" / "system_prompt.txt"
        self.instructions = prompt_path.read_text(encoding="utf-8").strip()
        self.settings = settings
        self.gemini: LLMProvider = (
            MockLLMService()
            if settings.llm_mode == "mock"
            else GeminiAgentService(settings, self.instructions)
        )
        self.routing_engine = PolicyRoutingEngine(settings)
        self.audit_store = AuditStore(settings.database_path)

    async def start(self) -> None:
        await self.audit_store.initialize()
        await self.gemini.start()

    async def close(self) -> None:
        await self.gemini.close()
        await self.audit_store.close()

    def _validate_api_key(self) -> None:
        if self.settings.llm_mode == "mock":
            return
        api_key = self.settings.gemini_api_key
        if api_key is None or not api_key.get_secret_value().strip():
            raise NotImplementedError("Set GEMINI_API_KEY before sending chat requests.")

    @staticmethod
    def _extract_meta(meta: Any) -> dict[str, Any]:
        if isinstance(meta, dict):
            return meta
        return {
            "conversation_id": getattr(meta, "conversation_id", None),
            "input_tokens": getattr(meta, "input_tokens", None),
            "output_tokens": getattr(meta, "output_tokens", None),
            "total_tokens": getattr(meta, "total_tokens", None),
            "latency_seconds": getattr(meta, "latency_seconds", 0.0),
        }

    def prepare_request(self, request: AgentRequest) -> GuardrailResult:
        """Validate, screen for prompt injection, and mask PII on an incoming request."""
        try:
            result = apply_input_guardrails(
                message=request.message,
                conversation_id=request.conversation_id,
                settings=self.settings,
            )
        except GuardrailViolationError as exc:
            logger.warning(
                "guardrail_blocked",
                code=exc.code,
                status_code=exc.status_code,
            )
            raise

        if result.pii_redacted:
            logger.info("pii_masked", categories=list(result.pii_redacted))
        return result

    async def _execute(
        self,
        request: AgentRequest,
        trace_id: str,
        event_callback: EventCallback | None = None,
        prepared: GuardrailResult | None = None,
    ) -> TriageDecision:
        self._validate_api_key()
        guardrail_result = prepared or self.prepare_request(request)
        started_at = perf_counter()

        with tracer.start_as_current_span("triage.run") as span:
            span.set_attribute("triage.trace_id", trace_id)
            span.set_attribute("triage.llm_mode", self.settings.llm_mode)
            if guardrail_result.pii_redacted:
                span.set_attribute(
                    "guardrail.pii_redacted", list(guardrail_result.pii_redacted)
                )

            with tracer.start_as_current_span("llm.extract_facts"):
                facts, raw_meta = await self.gemini.extract_facts(
                    message=guardrail_result.message,
                    conversation_id=guardrail_result.conversation_id,
                    event_callback=event_callback,
                )

            if facts.prompt_injection_detected:
                span.set_attribute("guardrail.prompt_injection_flagged", True)
                logger.warning("prompt_injection_flagged_by_llm")

            meta = self._extract_meta(raw_meta)
            with tracer.start_as_current_span("policy.route"):
                routing = self.routing_engine.evaluate(
                    facts, raw_message=guardrail_result.message
                )

            if event_callback is not None:
                res = event_callback(
                    "routing",
                    {
                        "routes": routing.routes,
                        "pending_info": routing.pending_info,
                        "rules_triggered": routing.rules_triggered,
                        "fast_track": routing.fast_track,
                    },
                )
                if res is not None:
                    await res

            in_tokens = meta.get("input_tokens")
            out_tokens = meta.get("output_tokens")
            total_tokens = meta.get("total_tokens")
            cost_usd = estimate_cost_usd(in_tokens, out_tokens, self.settings)
            total_latency = round(perf_counter() - started_at, 6)
            review_status: ReviewStatus = (
                "pending_review" if routing.needs_human_approval else "not_required"
            )
            sla_deadline_at: str | None = None
            if "emergency" in routing.routes:
                sla_deadline_at = (
                    datetime.now(UTC) + timedelta(minutes=self.settings.emergency_ack_minutes)
                ).isoformat()

            decision = TriageDecision(
                trace_id=trace_id,
                conversation_id=meta.get("conversation_id"),
                message=format_triage_message(facts, routing),
                routes=routing.routes,
                pending_info=routing.pending_info,
                fast_track=routing.fast_track,
                rules_triggered=routing.rules_triggered,
                triggering_facts=routing.triggering_facts,
                safety_guidance_given=routing.safety_guidance_given,
                needs_human_approval=routing.needs_human_approval,
                citations=facts.citations,
                clarifying_questions=routing.clarifying_questions,
                config_version=routing.config_version,
                latency_seconds=total_latency,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                total_tokens=total_tokens,
                estimated_cost_usd=cost_usd,
                review_status=review_status,
                sla_deadline_at=sla_deadline_at,
            )

            with tracer.start_as_current_span("audit.save"):
                await self.audit_store.save_run(decision, guardrail_result.message)

            logger.info(
                "triage_completed",
                conversation_id=decision.conversation_id,
                routes=decision.routes,
                fast_track=decision.fast_track,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                total_tokens=total_tokens,
                estimated_cost_usd=cost_usd,
                latency_seconds=total_latency,
            )
            return decision

    async def run(
        self,
        request: AgentRequest,
        prepared: GuardrailResult | None = None,
    ) -> TriageDecision:
        trace_id = uuid.uuid4().hex
        with bind_trace_id(trace_id):
            return await self._execute(request, trace_id=trace_id, prepared=prepared)

    async def stream(
        self,
        request: AgentRequest,
        prepared: GuardrailResult | None = None,
    ) -> AsyncGenerator[TriageStreamEvent, None]:
        trace_id = uuid.uuid4().hex
        queue: asyncio.Queue[TriageStreamEvent | None] = asyncio.Queue()

        async def _emit(event_name: str, data: dict[str, Any]) -> None:
            event_literal = cast(
                Literal[
                    "started",
                    "retrieval",
                    "tool_call",
                    "citation_check",
                    "routing",
                    "completed",
                    "error",
                ],
                event_name,
            )
            await queue.put(
                TriageStreamEvent(
                    event=event_literal,
                    trace_id=trace_id,
                    data=data,
                )
            )

        async def _worker() -> None:
            with bind_trace_id(trace_id):
                await _emit("started", {"llm_mode": self.settings.llm_mode})
                try:
                    decision = await self._execute(
                        request,
                        trace_id=trace_id,
                        event_callback=_emit,
                        prepared=prepared,
                    )
                    await _emit("completed", decision.model_dump())
                except Exception as exc:
                    await _emit("error", {"detail": str(exc)})
                finally:
                    await queue.put(None)

        task = asyncio.create_task(_worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            await task


def create_agent(settings: Settings) -> HostedAgent:
    return HostedAgent(settings)
