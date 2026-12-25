"""Show where a saved run spent its time, from its trace file. Needs no key and no network."""

import argparse
import json
import tempfile
from typing import Any

from evals.scripted import DOI, ScriptedModel, runtime_for
from examples import allow_any_character
from orchestration.run_store import RunStore
from orchestration.tracing import configure_tracing

WIDTH = 30


def _load(directory: str, task_id: str) -> list[dict[str, Any]]:
    path = RunStore(directory).trace_path(task_id)
    if path is None or not path.is_file():
        raise SystemExit("No trace was found for that run.")
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    except (OSError, ValueError):
        raise SystemExit("The trace could not be read; it may be damaged.") from None


def _time(nanoseconds: int) -> str:
    seconds = nanoseconds / 1e9
    return f"{seconds:.1f} s" if seconds >= 1 else f"{seconds * 1000:.0f} ms"


def _details(span: dict[str, Any]) -> str:
    known = span["attributes"]
    calls = known.get("agenthelm.model_calls")
    parts = [
        known.get("agenthelm.status"),
        known.get("agenthelm.review_decision"),
        f"{calls} model calls" if calls is not None else None,
        f"{known['agenthelm.tokens']:,} tokens" if known.get("agenthelm.tokens") else None,
        f"papers: {known['agenthelm.papers']}" if "agenthelm.papers" in known else None,
        f"{known['agenthelm.retries']} retries" if known.get("agenthelm.retries") else None,
        f"error: {span['error']}" if span["error"] else None,
    ]
    return ", ".join(part for part in parts if part)


def show(spans: list[dict[str, Any]]) -> None:
    """Print one timeline per run; a resumed run has more than one."""
    children: dict[str | None, list[dict[str, Any]]] = {}
    for span in sorted(spans, key=lambda item: item["start"]):
        children.setdefault(span["parent_id"], []).append(span)
    for run in (span for span in spans if span["name"] == "agenthelm.run"):
        length = max(run["end"] - run["start"], 1)

        def line(
            span: dict[str, Any], depth: int, run: dict[str, Any] = run, length: int = length
        ) -> None:
            first = min(int((span["start"] - run["start"]) / length * WIDTH), WIDTH - 1)
            size = max(1, round((span["end"] - span["start"]) / length * WIDTH))
            bar = (" " * first + "#" * size)[:WIDTH]
            name = "  " * depth + span["name"].removeprefix("invoke_agent ")
            took = _time(span["end"] - span["start"])
            print(f"{name:<32} |{bar:<{WIDTH}}| {took:>8}  {_details(span)}".rstrip())
            for child in children.get(span["span_id"], []):
                line(child, depth + 1)

        line(run, 0)
        print()


def _demo() -> list[dict[str, Any]]:
    print("Scripted model and paper; the fake citation in the first draft is sent back.\n")
    configure_tracing()
    bad = {"content": f"# Report\n\nChecks cut errors by 41.5% ({DOI}, 10.9999/invented)."}
    with tempfile.TemporaryDirectory() as folder:
        runtime_for(ScriptedModel({"writing": [bad]}), folder).run("Do checks help?", "demo")
        return _load(folder, "demo")


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_id", nargs="?", help="ID of the saved run")
    parser.add_argument("--runs", default="runs", help="folder holding the saved runs")
    parser.add_argument("--demo", action="store_true", help="trace a scripted run instead")
    args = parser.parse_args(arguments)
    if args.demo == bool(args.task_id):
        parser.error("give either a TASK_ID or --demo")
    allow_any_character()
    show(_demo() if args.demo else _load(args.runs, args.task_id))


if __name__ == "__main__":
    main()
