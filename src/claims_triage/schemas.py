from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ClaimType = Literal["glass", "property", "vehicle", "injury", "unknown"]
RouteName = Literal[
    "emergency",
    "legal",
    "siu",
    "fast_track",
    "pending_info",
    "adjuster_review",
]
DocumentType = Literal["photos", "repair_estimate", "police_report", "medical_note"]
ReviewStatus = Literal[
    "not_required",
    "pending_review",
    "approved",
    "overridden",
    "escalated",
]
ReviewAction = Literal["approve", "override", "escalate"]


class TriggeringFact(BaseModel):
    fact: str
    source: str = "claimant_message"


class ClaimFacts(BaseModel):
    """Structured facts extracted from a claim intake message by the LLM."""

    claim_type: ClaimType = "unknown"
    estimated_amount: float | None = None
    single_party: bool | None = None
    clear_photos: bool | None = None
    attached_documents: list[DocumentType] = Field(default_factory=list)

    # Rule 1: Emergency & safety
    active_property_damage: bool = False
    severe_injury: bool = False
    immediate_safety_hazard: bool = False

    # Rule 2: Non-severe injury still blocks fast track
    non_severe_injury: bool = False

    # Rule 3: Legal / litigation
    confirmed_legal_representation: bool = False
    ambiguous_lawyer_mention: bool = False
    documented_liability_dispute: bool = False
    demand_or_litigation: bool = False

    # Rule 4: Fraud / SIU indicators
    timeline_inconsistency: bool = False
    reporting_delay_days: int | None = None
    unusual_injury_pattern: bool = False
    prior_claims_count: int | None = None

    # Security / conversational flags
    prompt_injection_detected: bool = False
    is_policy_question: bool = False

    summary: str = ""
    next_actions: list[str] = Field(default_factory=list)
    triggering_facts: list[TriggeringFact] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class RoutingResult(BaseModel):
    """Deterministic output from PolicyRoutingEngine."""

    routes: list[RouteName]
    pending_info: list[DocumentType] = Field(default_factory=list)
    fast_track: bool = False
    rules_triggered: list[str] = Field(default_factory=list)
    triggering_facts: list[TriggeringFact] = Field(default_factory=list)
    safety_guidance_given: bool = False
    needs_human_approval: bool = False
    config_version: str
    clarifying_questions: list[str] = Field(default_factory=list)


class TriageDecision(BaseModel):
    """Production API response and audit record for a claims triage request."""

    trace_id: str
    conversation_id: str | None = None
    message: str
    routes: list[RouteName]
    pending_info: list[DocumentType] = Field(default_factory=list)
    fast_track: bool = False
    rules_triggered: list[str] = Field(default_factory=list)
    triggering_facts: list[TriggeringFact] = Field(default_factory=list)
    safety_guidance_given: bool = False
    needs_human_approval: bool = False
    citations: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    config_version: str
    latency_seconds: float = 0.0
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    review_status: ReviewStatus = "not_required"
    original_routes: list[RouteName] | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_notes: str | None = None
    sla_deadline_at: str | None = None
    review_latency_seconds: float | None = None


class ReviewRequest(BaseModel):
    """Human-in-the-loop review submission payload."""

    action: ReviewAction
    reviewer_id: str
    notes: str | None = None
    routes: list[RouteName] | None = None

    @field_validator("reviewer_id")
    @classmethod
    def validate_reviewer_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reviewer_id must not be blank.")
        return stripped

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_action_requirements(self) -> "ReviewRequest":
        if self.action == "override":
            if not self.routes:
                raise ValueError("override action requires a non-empty routes list.")
            if not self.notes:
                raise ValueError("override action requires non-empty notes.")
        elif self.action == "escalate" and not self.notes:
            raise ValueError("escalate action requires non-empty notes.")
        return self


class TriageStreamEvent(BaseModel):
    """Server-Sent Event payload emitted during /chat/stream."""

    event: Literal[
        "started",
        "retrieval",
        "tool_call",
        "citation_check",
        "routing",
        "completed",
        "error",
    ]
    trace_id: str
    data: dict[str, Any] = Field(default_factory=dict)
