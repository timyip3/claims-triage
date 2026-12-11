from typing import Any

from azure.ai.projects.aio import AIProjectClient
from azure.identity import DefaultAzureCredential

from claims_triage.config import Settings, get_settings


async def chat(messages: list[dict[str, str]], settings: Settings | None = None,) -> tuple[str, Any | None]:
    """Send messages through the configured Foundry project."""
    settings = settings or get_settings()
    if not settings.project_endpoint:
        raise RuntimeError("Foundry project endpoint is not configured.")

    credential = DefaultAzureCredential()
    project: AIProjectClient | None = None
    try:
        project = AIProjectClient(
            endpoint=settings.project_endpoint,
            credential=credential,
        )
        client = project.get_openai_client()
        prompt = "\n\n".join(
            f"{item.get('role', 'user')}: {item.get('content', '')}"
            for item in messages
        )
        response = await client.responses.create(
            model=settings.model_deployment_name,
            input=prompt,
            extra_body={"temperature": settings.temperature},
        )
        return response.output_text, getattr(response, "usage", None)
    finally:
        if project is not None:
            await project.close()
        credential.close()