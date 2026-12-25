"""Central authorized tool registry with validated inputs and outputs."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from tools.base import BaseTool, ToolExecutionError, ToolResult
from tools.calculator import CalculatorTool
from tools.document_reader import DocumentReaderTool
from tools.research_mock import ResearchMockTool
from tools.text_analysis import TextAnalysisTool

# Context-local, so concurrent runs sharing one registry never see each other's calls.
_captured: ContextVar[list[ToolResult[Any]] | None] = ContextVar("captured_tools", default=None)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, BaseTool[Any, Any]] = {}
        self._history: list[ToolResult[Any]] = []

    def register(self, tool: BaseTool[Any, Any]) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered")
        self._tools[tool.name] = tool

    def execute(self, name: str, payload: dict[str, Any], agent_name: str) -> ToolResult[Any]:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolExecutionError(f"Unknown tool: {name}")
        result = tool.run(payload, agent_name)
        self._history.append(result)
        captured = _captured.get()
        if captured is not None:
            captured.append(result)
        return result

    @contextmanager
    def capture(self, results: list[ToolResult[Any]]) -> Iterator[None]:
        """Append only the calls made in the current execution context to ``results``."""
        token = _captured.set(results)
        try:
            yield
        finally:
            _captured.reset(token)

    def available_for(self, agent_name: str) -> list[str]:
        return sorted(
            name for name, tool in self._tools.items() if agent_name in tool.authorized_agents
        )

    def tools(self) -> list[BaseTool[Any, Any]]:
        return [self._tools[name] for name in sorted(self._tools)]

    @property
    def history(self) -> list[ToolResult[Any]]:
        return list(self._history)


def build_default_registry(settings: Any) -> ToolRegistry:
    registry = ToolRegistry()
    for tool_type in (CalculatorTool, TextAnalysisTool, DocumentReaderTool, ResearchMockTool):
        tool = tool_type()
        tool.timeout_seconds = settings.tool_timeout_seconds
        registry.register(tool)
    return registry
