"""Validated tool contract and execution metadata."""

from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="agenthelm-tool")


class ToolExecutionError(RuntimeError):
    """A tool rejected its input or failed during execution."""


class ToolResult(BaseModel, Generic[OutputT]):
    tool_name: str
    success: bool
    output: OutputT | None = None
    error: str | None = None
    duration_seconds: float
    metadata: dict[str, Any] = Field(default_factory=dict)


class BaseTool(ABC, Generic[InputT, OutputT]):
    name: str
    description: str
    input_schema: type[InputT]
    output_schema: type[OutputT]
    authorized_agents: frozenset[str]
    timeout_seconds: float = 10.0

    def run(self, raw_input: dict[str, Any], agent_name: str) -> ToolResult[OutputT]:
        if agent_name not in self.authorized_agents:
            raise ToolExecutionError(f"Agent '{agent_name}' is not authorized for '{self.name}'")
        started = perf_counter()
        try:
            parsed = self.input_schema.model_validate(raw_input)
            raw_output = _EXECUTOR.submit(self.execute, parsed).result(timeout=self.timeout_seconds)
            result = self.output_schema.model_validate(raw_output)
            return ToolResult(
                tool_name=self.name,
                success=True,
                output=result,
                duration_seconds=perf_counter() - started,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=str(exc),
                duration_seconds=perf_counter() - started,
            )

    @abstractmethod
    def execute(self, data: InputT) -> OutputT | dict[str, Any]:
        """Execute an already validated input."""
