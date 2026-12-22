from fastapi.testclient import TestClient

from claims_triage.app import agent, app


def test_health(monkeypatch) -> None:
    async def no_op() -> None:
        pass

    monkeypatch.setattr(agent.gemini, "start", no_op)
    monkeypatch.setattr(agent.gemini, "close", no_op)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_chat_uses_gemini_agent(monkeypatch) -> None:
    async def no_op() -> None:
        pass

    async def run(request):
        assert request.message == "Triage this claim."
        assert request.conversation_id == "previous-interaction"
        return type(
            "AgentResult",
            (),
            {"message": "Please provide a repair estimate.", "conversation_id": "next-interaction"},
        )()

    monkeypatch.setattr(agent.gemini, "start", no_op)
    monkeypatch.setattr(agent.gemini, "close", no_op)
    monkeypatch.setattr(agent, "run", run)

    with TestClient(app) as client:
        response = client.post(
            "/chat",
            json={
                "message": "Triage this claim.",
                "conversation_id": "previous-interaction",
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "message": "Please provide a repair estimate.",
        "conversation_id": "next-interaction",
    }

