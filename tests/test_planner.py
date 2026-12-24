from orchestration.retry import retries_exhausted
from orchestration.routing import next_ready_task
from orchestration.state import Specialist, Subtask, TaskStatus


def test_dependencies_are_respected():
    first = Subtask(
        task_id="first",
        description="first",
        assigned_specialist=Specialist.RESEARCH,
        expected_output="x",
    )
    second = Subtask(
        task_id="second",
        description="second",
        assigned_specialist=Specialist.ANALYSIS,
        expected_output="y",
        dependencies=["first"],
    )
    assert next_ready_task([first, second]).task_id == "first"
    completed = first.model_copy(update={"status": TaskStatus.COMPLETED})
    assert next_ready_task([completed, second]).task_id == "second"


def test_retries_are_bounded():
    assert not retries_exhausted(1, 2)
    assert retries_exhausted(2, 2)
