import pytest

import agents.supervisor
from app.config import Settings
from orchestration.graph import build_workflow
from tests.stubs import StubResearch
from tools.registry import build_default_registry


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
