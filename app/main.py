"""FastAPI entry point for the AgentHelm orchestration API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from api.routes.tasks import router as tasks_router
from app.config import get_settings
from app.logging_config import configure_logging
from app.security import MISSING_KEY, require_access_key
from orchestration.tracing import configure_tracing

settings = get_settings()
configure_logging(settings.log_level)
configure_tracing()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if not settings.mock_mode and settings.access_key is None:
        raise RuntimeError(MISSING_KEY)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="AgentHelm",
    version="0.1.0",
    description="Phase 1 multi-agent orchestration API",
)
app.include_router(tasks_router, dependencies=[Depends(require_access_key)])


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "healthy", "mode": "mock" if settings.mock_mode else "live"}
