"""FastAPI entry point for the AgentHelm orchestration API."""

from fastapi import FastAPI

from api.routes.tasks import router as tasks_router
from app.config import get_settings
from app.logging_config import configure_logging

settings = get_settings()
configure_logging(settings.log_level)

app = FastAPI(
    title="AgentHelm",
    version="0.1.0",
    description="Phase 1 multi-agent orchestration API",
)
app.include_router(tasks_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "healthy", "mode": "mock" if settings.mock_mode else "live"}
