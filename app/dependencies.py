"""Dependency construction shared by API handlers and the demo."""

from functools import lru_cache

from app.config import get_settings
from orchestration.graph import WorkflowRuntime, build_workflow
from tools.registry import build_default_registry


@lru_cache
def get_runtime() -> WorkflowRuntime:
    settings = get_settings()
    return build_workflow(settings, build_default_registry(settings))
