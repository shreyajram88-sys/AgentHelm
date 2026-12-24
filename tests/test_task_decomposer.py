import pytest
from pydantic import ValidationError

from orchestration.state import ExecutionPlan, Specialist, Subtask
from orchestration.task_decomposer import TaskDecomposer


def test_decomposer_generates_structured_plan(settings):
    plan = TaskDecomposer(settings).decompose(
        "Research and compare approaches, then write a summary"
    )
    assert len(plan.subtasks) == 5
    assert plan.subtasks[-1].assigned_specialist == Specialist.WRITING
    assert plan.subtasks[-1].dependencies == [
        "research-1",
        "research-2",
        "research-3",
        "analysis-1",
    ]


def test_empty_and_invalid_plans_rejected(settings):
    with pytest.raises(ValueError):
        TaskDecomposer(settings).decompose("  ")
    with pytest.raises(ValidationError):
        ExecutionPlan(subtasks=[])
    with pytest.raises(ValidationError):
        ExecutionPlan(
            subtasks=[
                Subtask(
                    task_id="a",
                    description="a",
                    assigned_specialist="analysis",
                    expected_output="x",
                    dependencies=["missing"],
                )
            ]
        )
    with pytest.raises(ValidationError):
        Subtask(
            task_id="bad",
            description="bad",
            assigned_specialist="unregistered",
            expected_output="x",
        )


def test_dependency_cycles_rejected():
    with pytest.raises(ValidationError, match="acyclic"):
        ExecutionPlan(
            subtasks=[
                Subtask(
                    task_id="a",
                    description="a",
                    assigned_specialist="analysis",
                    expected_output="x",
                    dependencies=["b"],
                ),
                Subtask(
                    task_id="b",
                    description="b",
                    assigned_specialist="writing",
                    expected_output="x",
                    dependencies=["a"],
                ),
            ]
        )
