import asyncio
from dataclasses import dataclass, field

import pytest

from claims_triage.config import Settings
from claims_triage.services import foundry as foundry_module
from claims_triage.services.foundry import FoundryAgentService, FoundryResponse


@dataclass(frozen=True)
class FakeConversation:
    id: str


@dataclass(frozen=True)
class FakeUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


@dataclass(frozen=True)
class FakeResponse:
    output_text: str
    usage: object | None = None
    status: str = "completed"
    output: list[object] = field(default_factory=list)
    error: object | None = None


@dataclass(frozen=True)
class FakeFunctionCall:
    type: str
    name: str
    arguments: str
    call_id: str


class FakeConversations:
    def __init__(self, events: list[tuple[object, ...]]) -> None:
        self.events = events

    async def create(self) -> FakeConversation:
        self.events.append(("create_conversation",))
        return FakeConversation(id="conversation-new")

    async def retrieve(self, *, conversation_id: str) -> FakeConversation:
        self.events.append(("retrieve_conversation", conversation_id))
        return FakeConversation(id=conversation_id)


class FakeResponses:
    def __init__(
        self,
        events: list[tuple[object, ...]],
        responses: list[FakeResponse] | None = None,
    ) -> None:
        self.events = events
        self.responses = responses or [
            FakeResponse(
                output_text="Claim routed to auto",
                usage=FakeUsage(input_tokens=12, output_tokens=7, total_tokens=19),
            )
        ]

    async def create(
        self,
        *,
        conversation: str,
        input: str | object,
        extra_body: object | None = None,
    ) -> FakeResponse:
        self.events.append(("create_response", conversation, input))
        return self.responses.pop(0)


class FakeAgent:
    def __init__(
        self,
        events: list[tuple[object, ...]],
        responses: list[FakeResponse] | None = None,
    ) -> None:
        self.name = "claims-triage"
        self.conversations = FakeConversations(events)
        self.responses = FakeResponses(events, responses)


def create_service(
    events: list[tuple[object, ...]],
    monkeypatch: pytest.MonkeyPatch,
    responses: list[FakeResponse] | None = None,
) -> FoundryAgentService:
    service = FoundryAgentService(
        Settings(project_endpoint="https://example.test", _env_file=None),
        instructions="test instructions",
    )
    monkeypatch.setattr(service, "agent", FakeAgent(events, responses))
    return service


def test_run_creates_conversation_and_returns_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[object, ...]] = []
    service = create_service(events, monkeypatch)
    timings = iter((10.0, 10.425))
    monkeypatch.setattr(foundry_module, "perf_counter", lambda: next(timings))

    result = asyncio.run(service.run("Please triage this claim"))

    assert result == FoundryResponse(
        message="Claim routed to auto",
        conversation_id="conversation-new",
        input_tokens=12,
        output_tokens=7,
        total_tokens=19,
        latency_seconds=0.425,
    )
    assert events == [
        ("create_conversation",),
        ("create_response", "conversation-new", "Please triage this claim"),
    ]


def test_run_reuses_existing_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[object, ...]] = []
    service = create_service(events, monkeypatch)
    timings = iter((20.0, 20.2))
    monkeypatch.setattr(foundry_module, "perf_counter", lambda: next(timings))

    result = asyncio.run(
        service.run("What is the claim status?", conversationId="conversation-existing")
    )

    assert result == FoundryResponse(
        message="Claim routed to auto",
        conversation_id="conversation-existing",
        input_tokens=12,
        output_tokens=7,
        total_tokens=19,
        latency_seconds=0.2,
    )
    assert events == [
        ("retrieve_conversation", "conversation-existing"),
        ("create_response", "conversation-existing", "What is the claim status?"),
    ]


def test_run_requires_initialized_agent() -> None:
    service = FoundryAgentService(
        Settings(project_endpoint="https://example.test", _env_file=None),
        instructions="test instructions",
    )

    with pytest.raises(RuntimeError, match="Foundry agent has not been initialized\\."):
        asyncio.run(service.run("Please triage this claim"))


@pytest.mark.parametrize(
    "final_message",
    [
        "Required documents are a police report and repair estimate. [home_9_9]",
    ],
)
def test_run_rejects_unrecognized_citations(
    final_message: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[object, ...]] = []
    responses = [
        FakeResponse(
            output_text="",
            output=[
                FakeFunctionCall(
                    type="function_call",
                    name="lookup_policy",
                    arguments='{"question":"Which documents do I need for a car collision claim?"}',
                    call_id="lookup-1",
                )
            ],
        ),
        FakeResponse(output_text=final_message),
    ]
    service = create_service(events, monkeypatch, responses)

    async def lookup_policy(_: str) -> dict[str, object]:
        return {
            "answerable": True,
            "answer": "Police report and repair estimate.",
            "citations": ["auto_5_2"],
        }

    monkeypatch.setattr(foundry_module, "lookup_policy", lookup_policy)

    result = asyncio.run(service.run("Which documents do I need for a car collision claim?"))

    assert result.message == (
        "I couldn't provide a verified answer because the response did not include "
        "valid citations from the policy documents."
    )


def test_run_adds_verified_citation_when_final_reply_omits_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[object, ...]] = []
    responses = [
        FakeResponse(
            output_text="",
            output=[
                FakeFunctionCall(
                    type="function_call",
                    name="lookup_policy",
                    arguments='{"question":"Is a slow leak under the sink covered?"}',
                    call_id="lookup-1",
                )
            ],
        ),
        FakeResponse(output_text="Gradual leaks over 14 days are excluded."),
    ]
    service = create_service(events, monkeypatch, responses)

    async def lookup_policy(_: str) -> dict[str, object]:
        return {
            "answerable": True,
            "answer": "Gradual leaks over 14 days are excluded.",
            "citations": ["home_3_1"],
        }

    monkeypatch.setattr(foundry_module, "lookup_policy", lookup_policy)

    result = asyncio.run(service.run("Is a slow leak under the sink covered?"))

    assert result.message == "Gradual leaks over 14 days are excluded. [home_3_1]"


def test_run_accepts_citation_returned_by_policy_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[object, ...]] = []
    responses = [
        FakeResponse(
            output_text="",
            output=[
                FakeFunctionCall(
                    type="function_call",
                    name="lookup_policy",
                    arguments='{"question":"Which documents do I need for a car collision claim?"}',
                    call_id="lookup-1",
                )
            ],
        ),
        FakeResponse(
            output_text="Required documents are a police report and repair estimate. [auto_5_2]"
        ),
    ]
    service = create_service(events, monkeypatch, responses)

    async def lookup_policy(_: str) -> dict[str, object]:
        return {
            "answerable": True,
            "answer": "Police report and repair estimate.",
            "citations": ["auto_5_2"],
        }

    monkeypatch.setattr(foundry_module, "lookup_policy", lookup_policy)

    result = asyncio.run(service.run("Which documents do I need for a car collision claim?"))

    assert result.message.endswith("[auto_5_2]")
