import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from google.genai.errors import APIError
from pydantic import BaseModel, field_validator

from claims_triage.agent import AgentRequest, create_agent
from claims_triage.config import get_settings
from claims_triage.services.search.bm25_search import warm_policy_index

logger = logging.getLogger(__name__)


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


class ChatResponse(BaseModel):
    message: str
    conversation_id: str | None = None


settings = get_settings()
agent = create_agent(settings)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    try:
        warm_policy_index()
        await agent.gemini.start()
        yield
    finally:
        await agent.gemini.close()


app = FastAPI(title=settings.app_name, lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    try:
        result = await agent.run(
            AgentRequest(message=request.message, conversation_id=request.conversation_id)
        )
    except NotImplementedError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc
    except APIError as exc:
        logger.warning("Gemini API error (%s): %s", exc.code, exc.status)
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
        logger.exception("Chat agent failed")
        raise HTTPException(
            status_code=502,
            detail="Unable to process chat request.",
        ) from exc

    return ChatResponse(message=result.message, conversation_id=result.conversation_id)

