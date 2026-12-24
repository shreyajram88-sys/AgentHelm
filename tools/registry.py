"""Central authorized tool registry with validated inputs and outputs."""

from typing import Any

from tools.base import BaseTool, ToolExecutionError, ToolResult
from tools.calculator import CalculatorTool
from tools.document_reader import DocumentReaderTool
from tools.research_mock import ResearchMockTool
from tools.text_analysis import TextAnalysisTool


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
        return result

    def available_for(self, agent_name: str) -> list[str]:
        return sorted(
            name for name, tool in self._tools.items() if agent_name in tool.authorized_agents
        )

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
