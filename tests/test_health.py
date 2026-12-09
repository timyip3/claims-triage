from fastapi.testclient import TestClient

from claims_triage.app import agent, app


def test_health(monkeypatch) -> None:
    async def no_op() -> None:
        pass

    monkeypatch.setattr(agent.foundry, "start", no_op)
    monkeypatch.setattr(agent.foundry, "close", no_op)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}

