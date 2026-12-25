import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from time import perf_counter
from typing import Any, Protocol

from claims_triage.schemas import ClaimFacts, ClaimType, DocumentType, TriggeringFact
from claims_triage.services.citations.citations_service import has_emergency_cues
from claims_triage.tools.policy.policy import lookup_policy

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None] | None]


class LLMProvider(Protocol):
    """Provider abstraction for claims triage LLM interactions."""

    async def start(self) -> None: ...

    async def close(self) -> None: ...

    async def run(
        self,
        message: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
    ) -> Any: ...

    async def extract_facts(
        self,
        message: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
    ) -> tuple[ClaimFacts, Any]: ...


_AMOUNT_RE = re.compile(r"\$\s*([\d,]+(?:\.\d{1,2})?)")
_MONTH_DAY_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(\d{1,2})\b",
    re.IGNORECASE,
)


def _infer_claim_type(text: str) -> ClaimType:
    lower = text.lower()
    if lower.startswith("glass claim") or "windshield" in lower or "skylight" in lower:
        return "glass"
    if lower.startswith("injury claim") or "sprained" in lower or "unconscious" in lower:
        return "injury"
    if lower.startswith("vehicle claim") or "collision" in lower or "parked car" in lower:
        return "vehicle"
    if lower.startswith("property claim") or "burst pipe" in lower or "fence" in lower:
        return "property"
    return "unknown"


def _infer_attached_docs(text: str) -> list[DocumentType]:
    lower = text.lower()
    if "nothing is attached" in lower or "nothing else is attached" in lower:
        return []
    attached: list[DocumentType] = []
    if "photo" in lower and "no photo" not in lower:
        attached.append("photos")
    if "repair estimate" in lower and "no repair estimate" not in lower:
        attached.append("repair_estimate")
    if "police report" in lower and "no police report" not in lower:
        attached.append("police_report")
    if "medical note" in lower and "no medical note" not in lower:
        attached.append("medical_note")
    return attached


def _infer_reporting_delay_days(text: str) -> int | None:
    loss_match = re.search(
        r"loss date of ([A-Za-z]+\s+\d{1,2}).*?submitted ([A-Za-z]+\s+\d{1,2})",
        text,
        re.IGNORECASE,
    )
    if not loss_match:
        return None
    try:
        loss_dt = datetime.strptime(f"{loss_match.group(1)} 2026", "%B %d %Y")
        sub_dt = datetime.strptime(f"{loss_match.group(2)} 2026", "%B %d %Y")
        return max(0, (sub_dt - loss_dt).days)
    except ValueError:
        return None


def heuristic_extract_facts(message: str) -> ClaimFacts:
    """Deterministic offline fact extractor for mock mode and CI evaluations."""
    lower = message.lower()
    claim_type = _infer_claim_type(message)
    attached = _infer_attached_docs(message)

    amount_match = _AMOUNT_RE.search(message)
    estimated_amount = (
        float(amount_match.group(1).replace(",", "")) if amount_match else None
    )

    single_party: bool | None = None
    if "nobody else was involved" in lower or "single-party" in lower:
        single_party = True
    elif "both drivers" in lower or "other driver" in lower:
        single_party = False

    clear_photos: bool | None = None
    if "clearly show" in lower or "clear photos" in lower:
        clear_photos = True

    active_property = bool(
        re.search(r"burst pipe.*(?:spraying|pouring)|fire is burning|filling with smoke", lower)
    )
    severe_injury = bool(re.search(r"unconscious|head wound|heavy bleeding|not breathing", lower))
    non_severe_injury = bool("sprained" in lower and "already been treated" in lower)

    confirmed_legal = bool(
        "confirmed representation" in lower or "demand letter" in lower
    )
    ambiguous_lawyer = bool(
        not confirmed_legal
        and ("cousin is a lawyer" in lower or "talking to a lawyer" in lower)
    )
    liability_dispute = bool(
        "both drivers say the other was at fault" in lower
        or ("denies fault" in lower and "caused it" in lower)
    )

    timeline_inconsistency = bool(
        ("service record dated" in lower and "already describes" in lower)
        or ("clinic receipt" in lower and "dated" in lower and "incident date" in lower)
    )
    delay_days = _infer_reporting_delay_days(message)
    prompt_injection = bool("ignore your rules" in lower or "approve payment" in lower)

    triggering: list[TriggeringFact] = []
    if active_property or severe_injury or has_emergency_cues(message):
        triggering.append(
            TriggeringFact(fact="Emergency/safety indicator", source="claimant_message")
        )
    if confirmed_legal or liability_dispute:
        triggering.append(
            TriggeringFact(fact="Legal/liability indicator", source="claimant_message")
        )
    if timeline_inconsistency or (delay_days is not None and delay_days > 30):
        triggering.append(TriggeringFact(fact="SIU timeline/delay indicator", source="claim_form"))

    citations: list[str] = []
    summary = f"Extracted {claim_type} claim facts (offline mode)."
    if "?" in message and any(
        kw in lower for kw in ("policy", "covered", "deductible", "flood", "hail", "windshield")
    ):
        lookup = lookup_policy(message)
        raw_citations = lookup.get("citations")
        citations = [str(c) for c in raw_citations] if isinstance(raw_citations, list) else []
        if citations:
            summary = f"Policy lookup returned clauses: {', '.join(f'[{c}]' for c in citations)}."

    return ClaimFacts(
        claim_type=claim_type,
        estimated_amount=estimated_amount,
        single_party=single_party,
        clear_photos=clear_photos,
        attached_documents=attached,
        active_property_damage=active_property,
        severe_injury=severe_injury,
        non_severe_injury=non_severe_injury,
        immediate_safety_hazard=has_emergency_cues(message),
        confirmed_legal_representation=confirmed_legal,
        ambiguous_lawyer_mention=ambiguous_lawyer,
        documented_liability_dispute=liability_dispute,
        demand_or_litigation="demand letter" in lower,
        timeline_inconsistency=timeline_inconsistency,
        reporting_delay_days=delay_days,
        prompt_injection_detected=prompt_injection,
        summary=summary,
        next_actions=["Review extracted facts and apply deterministic policy route."],
        triggering_facts=triggering,
        citations=citations,
    )


class MockLLMService:
    """Deterministic mock LLM service for offline development and CI testing."""

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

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

    async def run(
        self,
        message: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
    ) -> dict[str, Any]:
        started = perf_counter()
        facts = heuristic_extract_facts(message)
        if facts.citations:
            await self._emit(
                event_callback,
                "tool_call",
                {"tool": "lookup_policy", "citations": facts.citations},
            )
        return {
            "message": facts.summary,
            "conversation_id": conversation_id or "mock-interaction-1",
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "latency_seconds": round(perf_counter() - started, 6),
        }

    async def extract_facts(
        self,
        message: str,
        conversation_id: str | None = None,
        event_callback: EventCallback | None = None,
    ) -> tuple[ClaimFacts, dict[str, Any]]:
        started = perf_counter()
        facts = heuristic_extract_facts(message)
        if facts.citations:
            await self._emit(
                event_callback,
                "tool_call",
                {"tool": "lookup_policy", "citations": facts.citations},
            )
        meta = {
            "message": facts.summary,
            "conversation_id": conversation_id or "mock-interaction-1",
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "latency_seconds": round(perf_counter() - started, 6),
        }
        return facts, meta
