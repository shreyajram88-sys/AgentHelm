"""FastAPI entry point for the AgentHelm orchestration API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from api.routes.accounts import page_router
from api.routes.accounts import router as accounts_router
from api.routes.demo import WEB
from api.routes.demo import page as demo_page
from api.routes.demo import router as demo_router
from api.routes.tasks import router as tasks_router
from api.routes.workspace import router as workspace_router
from app.accounts import Accounts
from app.config import Settings, get_settings
from app.limits import BodyLimit, VisitorLimit
from app.logging_config import configure_logging
from app.mailer import Mailer
from app.security import MISSING_KEY, require_access_key
from app.workspace import RunDesk
from orchestration.tracing import configure_tracing


def create_app(settings: Settings) -> FastAPI:
    """Build the server: the page alone, or the page with the task API and its docs."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if not settings.page_only and not settings.mock_mode and settings.access_key is None:
            raise RuntimeError(MISSING_KEY)
        yield
        if not settings.page_only:
            app.state.desk.close()
            app.state.accounts.close()

    hidden = {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(
        lifespan=lifespan,
        title="AgentHelm",
        version="0.1.0",
        description="Multi-agent orchestration API",
        **(hidden if settings.page_only else {}),
    )
    app.state.visitor_address_header = settings.visitor_address_header
    app.state.visitor_limit = VisitorLimit(
        settings.demo_runs_per_minute, settings.demo_runs_per_minute_total
    )
    app.state.settings = settings
    app.add_middleware(BodyLimit)
    if not settings.page_only:
        app.state.desk = RunDesk(settings)
        app.include_router(tasks_router, dependencies=[Depends(require_access_key)])
        app.state.accounts = Accounts(settings.workspace_dir, settings.database_address())
        # Attempts per minute: for one address or email, or one account, and for everyone.
        app.state.attempts = {
            "sign_in": VisitorLimit(10, 120),
            "confirm": VisitorLimit(5, 60),
            "forgot": VisitorLimit(3, 60, window=3600),  # Per hour. Each request counts twice.
        }
        app.state.mailer = (
            Mailer(settings.brevo_key(), settings.email_from) if settings.can_email() else None
        )
        app.include_router(accounts_router)
        app.include_router(workspace_router)
        app.include_router(page_router)
    else:
        app.add_api_route("/", demo_page, include_in_schema=False)
    app.include_router(demo_router)
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "healthy", "mode": "mock" if settings.mock_mode else "live"}

    return app


configure_logging(get_settings().log_level)
configure_tracing()
app = create_app(get_settings())
