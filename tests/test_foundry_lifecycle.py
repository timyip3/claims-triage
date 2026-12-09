import asyncio

from fastapi.testclient import TestClient

from claims_triage.app import agent, app
from claims_triage.config import Settings
from claims_triage.services import foundry as foundry_module
from claims_triage.services.foundry import FoundryAgentService


def test_foundry_client_created_and_closed_with_service_lifecycle(monkeypatch,) -> None:
    events: list[str] = []

    class Credential:
        async def close(self) -> None:
            events.append("credential closed")

    class Agents:
        async def create_version(self, *, agent_name: str, definition: object) -> None:
            assert agent_name == "claims-triage"
            events.append("agent version created")

    class AgentClient:
        async def close(self) -> None:
            events.append("agent client closed")

    class ProjectClient:
        def __init__(self, *, endpoint: str, credential: Credential) -> None:
            assert endpoint == "https://example.test"
            assert isinstance(credential, Credential)
            events.append("client created")
            self.agents = Agents()

        async def close(self) -> None:
            events.append("client closed")

        def get_openai_client(self, *, agent_name: str) -> AgentClient:
            assert agent_name == "claims-triage"
            events.append("agent client created")
            return AgentClient()

    monkeypatch.setattr(foundry_module, "DefaultAzureCredential", Credential)
    monkeypatch.setattr(foundry_module, "AIProjectClient", ProjectClient)
    service = FoundryAgentService(
        Settings(project_endpoint="https://example.test", _env_file=None),
        instructions="test instructions",
    )
    assert events == []

    async def exercise_lifecycle() -> None:
        await service.start()
        await service.start()
        assert service.agent is not None
        await service.close()
        await service.close()

    asyncio.run(exercise_lifecycle())

    assert events == [
        "client created",
        "agent version created",
        "agent client created",
        "agent client closed",
        "client closed",
        "credential closed",
    ]
    assert service.agent is None
    assert service.project is None
    assert service.credential is None


def test_start_without_project_endpoint_does_not_create_sdk_clients(monkeypatch) -> None:
    def unexpected_client(**kwargs: object) -> None:
        raise AssertionError("Foundry clients should not be constructed without an endpoint")

    monkeypatch.setattr(foundry_module, "DefaultAzureCredential", unexpected_client)
    monkeypatch.setattr(foundry_module, "AIProjectClient", unexpected_client)
    service = FoundryAgentService(
        Settings(project_endpoint=None, _env_file=None),
        instructions="test",
    )

    async def exercise_lifecycle() -> None:
        await service.start()
        await service.close()

    asyncio.run(exercise_lifecycle())

    assert service.project is None
    assert service.credential is None
    assert service.agent is None


def test_app_lifespan_starts_and_closes_foundry_service(monkeypatch) -> None:
    events: list[str] = []

    async def start() -> None:
        events.append("started")

    async def close() -> None:
        events.append("closed")

    monkeypatch.setattr(agent.foundry, "start", start)
    monkeypatch.setattr(agent.foundry, "close", close)

    with TestClient(app):
        assert events == ["started"]

    assert events == ["started", "closed"]
