import pytest

from app.config import Settings
from orchestration.graph import build_workflow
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
