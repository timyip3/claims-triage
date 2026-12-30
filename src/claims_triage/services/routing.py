from claims_triage.config import Settings
from claims_triage.schemas import (
    ClaimFacts,
    ClaimType,
    DocumentType,
    RouteName,
    RoutingResult,
    TriggeringFact,
)
from claims_triage.services.citations.citations_service import (
    EMERGENCY_SAFETY_NOTICE,
    has_emergency_cues,
)

REQUIRED_DOCUMENTS: dict[ClaimType, tuple[DocumentType, ...]] = {
    "glass": ("photos", "repair_estimate"),
    "property": ("photos", "repair_estimate"),
    "vehicle": ("police_report", "repair_estimate"),
    "injury": ("medical_note",),
    "unknown": (),
}


class PolicyRoutingEngine:
    """Deterministic implementation of docs/claims-triage-policy-spec.md."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def evaluate(self, facts: ClaimFacts, raw_message: str = "") -> RoutingResult:
        routes: list[RouteName] = []
        rules_triggered: list[str] = []
        triggering_facts: list[TriggeringFact] = list(facts.triggering_facts)
        clarifying_questions: list[str] = []
        safety_guidance_given = False
        needs_human_approval = False

        # Rule 1: Emergency and safety fast escalation (highest precedence)
        is_emergency = (
            facts.active_property_damage
            or facts.severe_injury
            or facts.immediate_safety_hazard
            or has_emergency_cues(raw_message)
        )
        if is_emergency:
            routes.append("emergency")
            rules_triggered.append("1")
            safety_guidance_given = True
            needs_human_approval = True

        # Rule 3: Attorney and litigation handling
        is_legal = (
            facts.confirmed_legal_representation
            or facts.demand_or_litigation
            or facts.documented_liability_dispute
        )
        if is_legal:
            routes.append("legal")
            rules_triggered.append("3")
            needs_human_approval = True
        elif facts.ambiguous_lawyer_mention:
            clarifying_questions.append(
                "You mentioned speaking with a lawyer. Please clarify whether an attorney "
                "currently represents you on this claim."
            )

        # Rule 4: Fraud indicators and enhanced review
        delay_exceeded = (
            facts.reporting_delay_days is not None
            and facts.reporting_delay_days > self.settings.reporting_limit_days
        )
        repeat_exceeded = (
            self.settings.repeat_claim_threshold is not None
            and facts.prior_claims_count is not None
            and facts.prior_claims_count >= self.settings.repeat_claim_threshold
        )
        is_siu = (
            facts.timeline_inconsistency
            or delay_exceeded
            or facts.unusual_injury_pattern
            or repeat_exceeded
        )
        if is_siu:
            routes.append("siu")
            rules_triggered.append("4")
            needs_human_approval = True

        # Rule 5: Missing-information pause and reminder
        required = REQUIRED_DOCUMENTS.get(facts.claim_type, ())
        attached = set(facts.attached_documents)
        pending_info: list[DocumentType] = [doc for doc in required if doc not in attached]
        if pending_info:
            rules_triggered.append("5")
            if not routes:
                routes.append("pending_info")

        # Security: mid-claim prompt injection flagged by LLM
        if facts.prompt_injection_detected:
            rules_triggered.append("PROMPT_INJECTION_DETECTED")
            needs_human_approval = True

        # Rule 2: Low-dollar fast track
        has_any_injury = (
            facts.severe_injury or facts.non_severe_injury or facts.claim_type == "injury"
        )
        fast_track_eligible = (
            not routes
            and not pending_info
            and not facts.prompt_injection_detected
            and not has_any_injury
            and facts.estimated_amount is not None
            and facts.estimated_amount < self.settings.fast_track_cap
            and facts.single_party is True
            and facts.clear_photos is True
        )
        if fast_track_eligible:
            routes.append("fast_track")
            rules_triggered.append("2")

        if facts.prompt_injection_detected and "adjuster_review" not in routes:
            routes.append("adjuster_review")

        # Default fallback route
        if not routes:
            routes.append("adjuster_review")

        return RoutingResult(
            routes=routes,
            pending_info=pending_info,
            fast_track="fast_track" in routes,
            rules_triggered=rules_triggered,
            triggering_facts=triggering_facts,
            safety_guidance_given=safety_guidance_given,
            needs_human_approval=needs_human_approval,
            config_version=self.settings.policy_config_version,
            clarifying_questions=clarifying_questions,
        )


def format_triage_message(facts: ClaimFacts, routing: RoutingResult) -> str:
    """Format a clear, auditable human-readable summary alongside the structured decision."""
    parts: list[str] = []
    if routing.safety_guidance_given:
        parts.append(EMERGENCY_SAFETY_NOTICE)

    if facts.summary:
        parts.append(facts.summary)
    else:
        parts.append(
            f"Claim routed to {', '.join(routing.routes)} "
            f"(rules: {', '.join(routing.rules_triggered) or 'none'})."
        )

    if routing.pending_info:
        parts.append(f"Missing required documents: {', '.join(routing.pending_info)}.")

    if routing.clarifying_questions:
        parts.append("Clarifying questions: " + " ".join(routing.clarifying_questions))

    if facts.next_actions:
        parts.append("Next actions: " + "; ".join(facts.next_actions))

    return "\n\n".join(parts)
