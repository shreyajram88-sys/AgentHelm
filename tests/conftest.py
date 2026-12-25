import pytest

import agents.supervisor
from app.config import Settings, get_settings
from orchestration.graph import build_workflow
from tests.stubs import StubResearch
from tools.registry import build_default_registry


@pytest.fixture(autouse=True)
def runs_are_saved_outside_the_project(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTHELM_RUN_STORE_DIR", str(tmp_path / "runs"))


@pytest.fixture(autouse=True)
def the_api_ignores_the_private_env_file(monkeypatch):
    """Serve in open mock mode, whatever this computer's own .env says."""
    monkeypatch.setenv("AGENTHELM_MOCK_MODE", "true")
    monkeypatch.setenv("AGENTHELM_ACCESS_KEY", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return Settings(mock_mode=True)


@pytest.fixture
def registry(settings):
    return build_default_registry(settings)


@pytest.fixture
def runtime(settings, registry):
    return build_workflow(settings, registry)


@pytest.fixture
def run_live(monkeypatch):
    def run(llm, *, research=None, request="Investigate reliability", **overrides):
        settings = Settings(
            _env_file=None,
            mock_mode=False,
            llm_provider="openai",
            openai_api_key="test-only",
            **overrides,
        )
        monkeypatch.setattr(
            agents.supervisor, "create_research_provider", lambda _: research or StubResearch()
        )
        runtime = build_workflow(settings, build_default_registry(settings), llm_provider=llm)
        return runtime.run(request)

    return run
