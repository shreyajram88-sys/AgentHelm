"""Dependency-aware sequential task selection."""

from orchestration.state import Subtask, TaskStatus


def next_ready_task(tasks: list[Subtask]) -> Subtask | None:
    completed = {task.task_id for task in tasks if task.status == TaskStatus.COMPLETED}
    return next(
        (
            task
            for task in tasks
            if task.status == TaskStatus.PENDING and set(task.dependencies).issubset(completed)
        ),
        None,
    )
