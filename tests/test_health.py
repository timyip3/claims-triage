from fastapi.testclient import TestClient
from google.genai.errors import APIError

from claims_triage import app as app_module
from claims_triage.app import agent, app


def _stub_lifecycle(monkeypatch) -> None:
    async def no_op() -> None:
        pass

    monkeypatch.setattr(agent.gemini, "start", no_op)
    monkeypatch.setattr(agent.gemini, "close", no_op)


def test_health(monkeypatch) -> None:
    warmed = False

    def fake_warm() -> None:
        nonlocal warmed
        warmed = True

    _stub_lifecycle(monkeypatch)
    monkeypatch.setattr(app_module, "warm_policy_index", fake_warm)

    with TestClient(app) as client:
        response = client.get("/health")

    assert warmed is True
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_chat_uses_gemini_agent(monkeypatch) -> None:
    _stub_lifecycle(monkeypatch)

    async def run(request):
        assert request.message == "Triage this claim."
        assert request.conversation_id == "previous-interaction"
        return type(
            "AgentResult",
            (),
            {"message": "Please provide a repair estimate.", "conversation_id": "next-interaction"},
        )()

    monkeypatch.setattr(agent, "run", run)

    with TestClient(app) as client:
        response = client.post(
            "/chat",
            json={
                "message": "  Triage this claim.  ",
                "conversation_id": "  previous-interaction  ",
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "message": "Please provide a repair estimate.",
        "conversation_id": "next-interaction",
    }


def test_chat_rejects_blank_message_and_conversation_id(monkeypatch) -> None:
    _stub_lifecycle(monkeypatch)

    with TestClient(app) as client:
        blank_msg = client.post("/chat", json={"message": "   "})
        blank_conv = client.post("/chat", json={"message": "Hello", "conversation_id": "   "})

    assert blank_msg.status_code == 422
    assert blank_conv.status_code == 422


def test_chat_maps_not_implemented_to_503(monkeypatch) -> None:
    _stub_lifecycle(monkeypatch)

    async def run(_request):
        raise NotImplementedError("Set GEMINI_API_KEY before sending chat requests.")

    monkeypatch.setattr(agent, "run", run)

    with TestClient(app) as client:
        response = client.post("/chat", json={"message": "Hello"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Set GEMINI_API_KEY before sending chat requests."}


def test_chat_maps_api_and_runtime_errors(monkeypatch) -> None:
    _stub_lifecycle(monkeypatch)

    async def rate_limited(_request):
        raise APIError(
            429,
            {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}},
        )

    monkeypatch.setattr(agent, "run", rate_limited)
    with TestClient(app) as client:
        assert client.post("/chat", json={"message": "Hello"}).status_code == 429

    async def expired_conversation(_request):
        raise APIError(404, {"error": {"message": "Not found", "status": "NOT_FOUND"}})

    monkeypatch.setattr(agent, "run", expired_conversation)
    with TestClient(app) as client:
        bad_conv = client.post("/chat", json={"message": "Hello", "conversation_id": "old-id"})
        assert bad_conv.status_code == 400
        assert client.post("/chat", json={"message": "Hello"}).status_code == 502

    async def runtime_failure(_request):
        raise RuntimeError("Gemini interaction ended with status: incomplete")

    monkeypatch.setattr(agent, "run", runtime_failure)
    with TestClient(app) as client:
        resp = client.post("/chat", json={"message": "Hello"})
        assert resp.status_code == 502
        assert resp.json() == {"detail": "Unable to process chat request."}

