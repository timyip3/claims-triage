import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from google.genai.errors import APIError
from pydantic import BaseModel, field_validator

from claims_triage.agent import AgentRequest, HostedAgent, create_agent
from claims_triage.config import Settings, get_settings
from claims_triage.schemas import TriageDecision
from claims_triage.security import SlidingWindowRateLimiter, check_rate_limit, verify_api_key
from claims_triage.services.observability import configure_observability, get_logger
from claims_triage.services.search.bm25_search import warm_policy_index
from claims_triage.services.search.hybrid_search import warm_hybrid_policy_index

logger = get_logger(__name__)


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank.")
        return stripped

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("conversation_id must not be blank.")
        return stripped


def create_app(
    custom_settings: Settings | None = None,
    custom_agent: HostedAgent | None = None,
) -> FastAPI:
    app_settings = custom_settings or get_settings()
    app_agent = custom_agent or create_agent(app_settings)
    limiter = SlidingWindowRateLimiter(
        max_requests=app_settings.rate_limit_requests,
        window_seconds=app_settings.rate_limit_window_seconds,
    )

    def _auth_dependency(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> None:
        verify_api_key(app_settings, x_api_key=x_api_key, authorization=authorization)

    def _rate_limit_dependency(request: Request) -> None:
        check_rate_limit(request, limiter)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        configure_observability(app_settings)
        try:
            warm_policy_index()
            if app_settings.enable_hybrid_search:
                warm_hybrid_policy_index(app_settings)
            await app_agent.start()
            yield
        finally:
            await app_agent.close()

    application = FastAPI(
        title=app_settings.app_name,
        version="0.2.0",
        lifespan=lifespan,
    )
    application.state.settings = app_settings
    application.state.agent = app_agent

    @application.middleware("http")
    async def add_request_id_header(request: Request, call_next: Any) -> Any:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @application.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "healthy"}

    @application.get("/ready")
    async def ready() -> dict[str, Any]:
        db_ready = app_agent.audit_store.is_ready()
        key_ok = (
            app_settings.llm_mode == "mock"
            or (
                app_settings.gemini_api_key is not None
                and bool(app_settings.gemini_api_key.get_secret_value().strip())
            )
        )
        if not db_ready or not key_ok:
            raise HTTPException(
                status_code=503,
                detail={
                    "status": "not_ready",
                    "database_ready": db_ready,
                    "llm_configured": key_ok,
                },
            )
        return {
            "status": "ready",
            "llm_mode": app_settings.llm_mode,
            "config_version": app_settings.policy_config_version,
        }

    @application.post(
        "/chat",
        response_model=TriageDecision,
        dependencies=[Depends(_auth_dependency), Depends(_rate_limit_dependency)],
    )
    async def chat(request: ChatRequest) -> TriageDecision:
        try:
            return await app_agent.run(
                AgentRequest(message=request.message, conversation_id=request.conversation_id)
            )
        except NotImplementedError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except APIError as exc:
            logger.warning("gemini_api_error", code=exc.code, status=exc.status)
            if exc.code == 429:
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Please try again later.",
                ) from exc
            if exc.code in {400, 404} and request.conversation_id is not None:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or expired conversation_id.",
                ) from exc
            raise HTTPException(
                status_code=502,
                detail="Upstream model service request failed.",
            ) from exc
        except RuntimeError as exc:
            logger.exception("chat_agent_failed", error=str(exc))
            raise HTTPException(
                status_code=502,
                detail="Unable to process chat request.",
            ) from exc

    @application.post(
        "/chat/stream",
        dependencies=[Depends(_auth_dependency), Depends(_rate_limit_dependency)],
    )
    async def chat_stream(request: ChatRequest) -> StreamingResponse:
        async def event_generator() -> AsyncGenerator[str, None]:
            async for event in app_agent.stream(
                AgentRequest(message=request.message, conversation_id=request.conversation_id)
            ):
                yield f"event: {event.event}\ndata: {event.model_dump_json()}\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @application.get(
        "/runs",
        dependencies=[Depends(_auth_dependency)],
    )
    async def list_runs(limit: int = Query(default=20, ge=1, le=200)) -> list[dict[str, Any]]:
        return await app_agent.audit_store.list_runs(limit=limit)

    @application.get(
        "/runs/{trace_id}",
        dependencies=[Depends(_auth_dependency)],
    )
    async def get_run(trace_id: str) -> dict[str, Any]:
        run = await app_agent.audit_store.get_run(trace_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Triage run not found.")
        return run

    return application


settings = get_settings()
agent = create_agent(settings)
app = create_app(custom_settings=settings, custom_agent=agent)
