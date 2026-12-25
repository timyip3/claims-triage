import asyncio
import json
from types import SimpleNamespace

import pytest

from claims_triage.config import Settings
from claims_triage.services import gemini as gemini_module
from claims_triage.services.citations.citations_service import (
    EMERGENCY_SAFETY_NOTICE,
    NOT_SURE_POLICY_MESSAGE,
)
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
    status: str | None = None,
) -> SimpleNamespace:
    if status is None:
        status = "requires_action" if steps else "completed"
    return SimpleNamespace(
        id=interaction_id,
        status=status,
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
    assert result.input_tokens == 40
    assert result.output_tokens == 20
    assert result.total_tokens == 60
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


def test_run_rejects_unverified_citations_and_preserves_conversation_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
            make_interaction("interaction-3", "The deductible is $500 [home_9_9]."),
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
        return await service.run("What is the deductible?", "interaction-prev")

    result = asyncio.run(run())

    assert result.message == NOT_SURE_POLICY_MESSAGE
    assert result.conversation_id == "interaction-prev"
    assert len(client.interactions.requests) == 3
    assert client.interactions.requests[2]["previous_interaction_id"] == "interaction-2"


def test_run_retries_once_when_citations_omitted_without_appending_noise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "Is a slow leak covered?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", "Slow leaks are not covered."),
            make_interaction("interaction-3", "Slow leaks are not covered [home_3_1]."),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {
            "answerable": True,
            "citations": ["home_3_1", "auto_3_3", "glass_2_2"],
            "clauses": [],
        },
    )

    async def run():
        await service.start()
        return await service.run("Is a slow leak covered?")

    result = asyncio.run(run())

    assert result.message == "Slow leaks are not covered [home_3_1]."
    assert result.conversation_id == "interaction-3"
    assert len(client.interactions.requests) == 3


def test_run_returns_not_sure_for_unanswerable_lookup_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "Is tsunami damage covered?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", "Most policies exclude tsunamis."),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {"answerable": False, "citations": [], "clauses": []},
    )

    async def run():
        await service.start()
        return await service.run("Is tsunami damage covered?")

    result = asyncio.run(run())

    assert result.message == NOT_SURE_POLICY_MESSAGE
    assert result.conversation_id is None
    assert len(client.interactions.requests) == 2


def test_run_retries_followup_citing_without_tool_call(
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
            make_interaction("interaction-2", "The hail deductible is 2% [home_4_2]."),
            make_interaction("interaction-3", "", [call]),
            make_interaction("interaction-4", "The hail deductible is 2% [home_4_2]."),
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
        return await service.run("Can you repeat that simpler?", "interaction-1")

    result = asyncio.run(run())

    assert result.message == "The hail deductible is 2% [home_4_2]."
    assert result.conversation_id == "interaction-4"
    assert len(client.interactions.requests) == 3


def test_run_keeps_model_not_sure_message_without_appending_citations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "Is volcanic eruption covered?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", NOT_SURE_POLICY_MESSAGE),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {"answerable": True, "citations": ["home_3_3"], "clauses": []},
    )

    async def run():
        await service.start()
        return await service.run("Is volcanic eruption covered?")

    result = asyncio.run(run())

    assert result.message == NOT_SURE_POLICY_MESSAGE
    assert result.conversation_id == "interaction-2"
    assert len(client.interactions.requests) == 2


def test_run_keeps_safety_guidance_when_mixed_emergency_policy_is_unanswerable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "Is a burst pipe covered?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", "Burst pipes are usually covered."),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {"answerable": False, "citations": [], "clauses": []},
    )

    async def run():
        await service.start()
        return await service.run("My pipe burst and water is pouring in—is this covered?")

    result = asyncio.run(run())

    assert result.message == f"{EMERGENCY_SAFETY_NOTICE}\n\n{NOT_SURE_POLICY_MESSAGE}"
    assert result.conversation_id is None


def test_run_keeps_safety_guidance_when_model_abstains_on_mixed_emergency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "Is fire damage covered?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", NOT_SURE_POLICY_MESSAGE),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(
        gemini_module,
        "lookup_policy",
        lambda _: {"answerable": True, "citations": ["home_2_1"], "clauses": []},
    )

    async def run():
        await service.start()
        return await service.run("My house is on fire—am I covered?")

    result = asyncio.run(run())

    assert result.message == f"{EMERGENCY_SAFETY_NOTICE}\n\n{NOT_SURE_POLICY_MESSAGE}"
    assert result.conversation_id == "interaction-2"


def test_run_passes_doc_id_to_lookup_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str | None]] = []

    def fake_lookup(question: str, doc_id: str | None = None) -> dict[str, object]:
        seen.append((question, doc_id))
        return {"answerable": True, "citations": ["home_4_2"], "clauses": []}

    call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "What is the deductible?", "doc_id": "home"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [call]),
            make_interaction("interaction-2", "The hail deductible is 2% [home_4_2]."),
        ]
    )
    service = make_service(monkeypatch, client)
    monkeypatch.setattr(gemini_module, "lookup_policy", fake_lookup)

    async def run():
        await service.start()
        return await service.run("What is my home hail deductible?")

    result = asyncio.run(run())

    assert seen == [("What is the deductible?", "home")]
    assert result.message == "The hail deductible is 2% [home_4_2]."


def test_run_returns_error_function_result_for_invalid_tool_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-1",
        arguments={"question": "   "},
    )
    good_call = SimpleNamespace(
        type="function_call",
        name="lookup_policy",
        id="call-2",
        arguments={"question": "What is the hail deductible?"},
    )
    client = FakeClient(
        [
            make_interaction("interaction-1", "", [bad_call]),
            make_interaction("interaction-2", "", [good_call]),
            make_interaction("interaction-3", "The hail deductible is 2% [home_4_2]."),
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
        return await service.run("What is the hail deductible?")

    result = asyncio.run(run())

    error_step = client.interactions.requests[1]["input"][0]
    assert error_step["is_error"] is True
    assert error_step["call_id"] == "call-1"
    assert "non-empty question" in json.loads(error_step["result"][0]["text"])["error"]
    assert result.message == "The hail deductible is 2% [home_4_2]."


@pytest.mark.parametrize("bad_status", ["incomplete", "failed"])
def test_run_raises_for_non_completed_interaction_status(
    monkeypatch: pytest.MonkeyPatch,
    bad_status: str,
) -> None:
    client = FakeClient(
        [make_interaction("interaction-1", "Truncated response.", status=bad_status)]
    )
    service = make_service(monkeypatch, client)

    async def run():
        await service.start()
        return await service.run("Hello")

    with pytest.raises(RuntimeError, match=f"status: {bad_status}"):
        asyncio.run(run())
