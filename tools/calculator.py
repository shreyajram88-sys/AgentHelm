"""Safe arithmetic tool. It never evaluates user-supplied code."""

import ast
import math
import operator
from typing import Any

from pydantic import BaseModel, Field

from tools.base import BaseTool


class CalculatorInput(BaseModel):
    expression: str = Field(min_length=1, max_length=200)


class CalculatorOutput(BaseModel):
    expression: str
    result: float


class CalculatorTool(BaseTool[CalculatorInput, CalculatorOutput]):
    name = "calculator"
    description = "Evaluate basic arithmetic expressions using a safe syntax tree."
    input_schema = CalculatorInput
    output_schema = CalculatorOutput
    authorized_agents = frozenset({"analysis"})
    _binary: dict[type[ast.operator], Any] = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.Mod: operator.mod,
    }
    _unary: dict[type[ast.unaryop], Any] = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    @classmethod
    def _evaluate(cls, node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return cls._evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in cls._binary:
            left, right = cls._evaluate(node.left), cls._evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 10:
                raise ValueError("Exponent magnitude must not exceed 10")
            return float(cls._binary[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in cls._unary:
            return float(cls._unary[type(node.op)](cls._evaluate(node.operand)))
        raise ValueError("Expression contains unsupported syntax")

    def execute(self, data: CalculatorInput) -> dict[str, Any]:
        tree = ast.parse(data.expression, mode="eval")
        result = self._evaluate(tree)
        if not math.isfinite(result):
            raise ValueError("Result must be finite")
        return {"expression": data.expression, "result": result}
