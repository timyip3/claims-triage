import asyncio
import json
from types import SimpleNamespace

import pytest

from claims_triage.config import Settings
from claims_triage.services import gemini as gemini_module
from claims_triage.services.gemini import GeminiAgentService


class FakeInteractions:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = responses
        self.requests: list[dict[str, object]] = []

    async def create(self, **request: object) -> SimpleNamespace:
        self.requests.append(request)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.interactions = FakeInteractions(responses)
        self.closed = False
        self.aio = self

    async def aclose(self) -> None:
        self.closed = True


def make_interaction(
    interaction_id: str,
    output_text: str,
    steps: list[SimpleNamespace] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=interaction_id,
        output_text=output_text,
        steps=steps or [],
        usage=SimpleNamespace(
            total_input_tokens=20,
            total_output_tokens=10,
            total_tokens=30,
        ),
    )


def make_service(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
) -> GeminiAgentService:
    monkeypatch.setattr(gemini_module.genai, "Client", lambda **_: client)
    return GeminiAgentService(
        Settings(_env_file=None, gemini_api_key="test-key"),
        instructions="Follow the claims triage rules.",
    )


def test_run_uses_gemini_tool_and_stored_interaction_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "What is the hail deductible?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction(
                "interaction-2",
                "The hail deductible is 2% of the dwelling limit [home_4_2].",
            ),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {
            "answerable": True,
            "citations": ["home_4_2"],
            "clauses": [{"id": "home_4_2", "content": "Hail deductible is 2%."}],
        },
    )

    async def run():
        await service.start()
        return await service.run("What is the hail deductible?")

    result = asyncio.run(run())

    assert result.message == "The hail deductible is 2% of the dwelling limit [home_4_2]."
    assert result.conversation_id == "interaction-2"
    assert result.input_tokens == 20
    assert result.output_tokens == 10
    assert len(client.interactions.requests) == 2
    first, second = client.interactions.requests
    assert first["input"] == "What is the hail deductible?"
    assert first["store"] is True
    assert "previous_interaction_id" not in first
    assert second["previous_interaction_id"] == "interaction-1"
    assert second["store"] is True
    assert second["tools"] == first["tools"]
    function_result = second["input"][0]
    assert function_result["type"] == "function_result"
    assert function_result["name"] == "lookup_policy"
    assert function_result["call_id"] == "call-1"
    assert json.loads(function_result["result"][0]["text"])["citations"] == ["home_4_2"]

    asyncio.run(service.close())
    assert client.closed


def test_run_continues_existing_gemini_interaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeClient([make_interaction("interaction-next", "Please share the estimate.")])
    service = make_service(monkeypatch, client)

    async def run():
        await service.start()
        return await service.run("What is still needed?", "interaction-previous")

    result = asyncio.run(run())

    assert result.conversation_id == "interaction-next"
    assert client.interactions.requests[0]["previous_interaction_id"] == "interaction-previous"


def test_run_rejects_unverified_citations(monkeypatch: pytest.MonkeyPatch) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "What is the deductible?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", "The deductible is $500 [home_9_9]."),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {"answerable": True, "citations": ["home_4_2"], "clauses": []},
    )

    async def run():
        await service.start()
        return await service.run("What is the deductible?")

    result = asyncio.run(run())

    assert result.message == (
        "I couldn't provide a verified answer because the response did not include "
        "valid citations from the policy documents."
    )
