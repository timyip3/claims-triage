import asyncio
from dataclasses import dataclass

import pytest

from claims_triage.config import Settings
from claims_triage.services.foundry import FoundryAgentService, FoundryResponse


@dataclass(frozen=True)
class FakeConversation:
    id: str


@dataclass(frozen=True)
class FakeResponse:
    output_text: str


class FakeConversations:
    def __init__(self, events: list[tuple[str, ...]]) -> None:
        self.events = events

    async def create(self) -> FakeConversation:
        self.events.append(("create_conversation",))
        return FakeConversation(id="conversation-new")

    async def retrieve(self, *, conversation_id: str) -> FakeConversation:
        self.events.append(("retrieve_conversation", conversation_id))
        return FakeConversation(id=conversation_id)


class FakeResponses:
    def __init__(self, events: list[tuple[str, ...]]) -> None:
        self.events = events

    async def create(self, *, conversation: str, input: str) -> FakeResponse:
        self.events.append(("create_response", conversation, input))
        return FakeResponse(output_text="Claim routed to auto")


class FakeAgent:
    def __init__(self, events: list[tuple[str, ...]]) -> None:
        self.conversations = FakeConversations(events)
        self.responses = FakeResponses(events)


def create_service(
    events: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> FoundryAgentService:
    service = FoundryAgentService(
        Settings(project_endpoint="https://example.test", _env_file=None),
        instructions="test instructions",
    )
    monkeypatch.setattr(service, "agent", FakeAgent(events))
    return service


def test_run_creates_conversation_and_returns_response(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, ...]] = []
    service = create_service(events, monkeypatch)

    result = asyncio.run(service.run("Please triage this claim"))

    assert result == FoundryResponse(
        message="Claim routed to auto",
        conversation_id="conversation-new",
    )
    assert events == [
        ("create_conversation",),
        ("create_response", "conversation-new", "Please triage this claim"),
    ]


def test_run_reuses_existing_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, ...]] = []
    service = create_service(events, monkeypatch)

    result = asyncio.run(
        service.run("What is the claim status?", conversationId="conversation-existing")
    )

    assert result == FoundryResponse(
        message="Claim routed to auto",
        conversation_id="conversation-existing",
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
