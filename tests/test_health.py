from pathlib import Path

from fastapi.testclient import TestClient
from google.genai.errors import APIError

from claims_triage import app as app_module
from claims_triage.agent import create_agent
from claims_triage.app import agent, app, create_app
from claims_triage.config import Settings
from claims_triage.schemas import TriageDecision


def _stub_lifecycle(monkeypatch) -> None:
    async def no_op() -> None:
        pass

    monkeypatch.setattr(agent.gemini, "start", no_op)
    monkeypatch.setattr(agent.gemini, "close", no_op)


def _sample_decision(
    message: str = "Please provide a repair estimate.",
    conversation_id: str | None = "next-interaction",
    trace_id: str = "trace-123",
) -> TriageDecision:
    return TriageDecision(
        trace_id=trace_id,
        conversation_id=conversation_id,
        message=message,
        routes=["pending_info"],
        pending_info=["repair_estimate"],
        fast_track=False,
        rules_triggered=["5"],
        config_version="2026.1",
        latency_seconds=0.05,
    )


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
    assert "X-Request-ID" in response.headers


def test_ready_in_mock_mode(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        llm_mode="mock",
        enable_hybrid_search=False,
        database_path=tmp_path / "audit.db",
    )
    test_app = create_app(custom_settings=cfg, custom_agent=create_agent(cfg))
    with TestClient(test_app) as client:
        resp = client.get("/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"
    assert resp.json()["llm_mode"] == "mock"


def test_chat_uses_gemini_agent(monkeypatch) -> None:
    _stub_lifecycle(monkeypatch)

    async def run(request):
        assert request.message == "Triage this claim."
        assert request.conversation_id == "previous-interaction"
        return _sample_decision()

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
    body = response.json()
    assert body["message"] == "Please provide a repair estimate."
    assert body["conversation_id"] == "next-interaction"
    assert body["routes"] == ["pending_info"]
    assert body["pending_info"] == ["repair_estimate"]


def test_chat_stream_and_runs_end_to_end(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        llm_mode="mock",
        enable_hybrid_search=False,
        database_path=tmp_path / "audit.db",
        api_key="secret-token",
    )
    test_app = create_app(custom_settings=cfg, custom_agent=create_agent(cfg))
    headers = {"X-API-Key": "secret-token"}

    with TestClient(test_app) as client:
        # Unauthorized without API key
        assert client.post("/chat", json={"message": "Glass claim"}).status_code == 401

        # SSE stream with API key
        with client.stream(
            "POST",
            "/chat/stream",
            json={
                "message": (
                    "Glass claim. Estimate $1,200; clear photos and repair estimate "
                    "are attached. Nobody else was involved."
                )
            },
            headers=headers,
        ) as resp:
            assert resp.status_code == 200
            raw_text = "".join(resp.iter_text())
        assert "event: started" in raw_text
        assert "event: routing" in raw_text
        assert "event: completed" in raw_text

        runs_resp = client.get("/runs", headers=headers)
        assert runs_resp.status_code == 200
        runs = runs_resp.json()
        assert len(runs) == 1
        assert runs[0]["routes"] == ["fast_track"]


def test_rate_limit_enforced(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        llm_mode="mock",
        enable_hybrid_search=False,
        database_path=tmp_path / "audit.db",
        rate_limit_requests=2,
        rate_limit_window_seconds=60,
    )
    test_app = create_app(custom_settings=cfg, custom_agent=create_agent(cfg))
    with TestClient(test_app) as client:
        assert client.post("/chat", json={"message": "Glass claim"}).status_code == 200
        assert client.post("/chat", json={"message": "Glass claim"}).status_code == 200
        third = client.post("/chat", json={"message": "Glass claim"})
        assert third.status_code == 429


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
