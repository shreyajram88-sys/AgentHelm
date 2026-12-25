"""Show AgentHelm catching a fake citation, a made-up number and a crash.

The workflow, checks, recording and resume are the real ones. The model replies and the paper are
scripted for this demo, so it needs no key and no network, and says nothing about a real paper.
"""

import tempfile

from evals.scripted import DOI, ScriptedModel, runtime_for
from examples import allow_any_character
from examples.fork_run import show
from orchestration.replay import Fork, fork

WRITING_STEP = 7


def _was_caught(result: Fork, bad_text: str) -> bool:
    after = result.after.result
    reviews = " ".join(item.feedback for item in after["reviewer_feedback"])
    return bad_text in reviews and bad_text not in after["final_response"]


def main() -> None:
    allow_any_character()
    print("Model replies and the paper are scripted; the workflow and its checks are real.\n")
    passed = 0
    with tempfile.TemporaryDirectory() as folder:
        model = ScriptedModel()
        good = runtime_for(model, folder).run("Do automatic checks make AI answers more reliable?")
        print(f"A normal run: {good['status']}\n\n{good['final_response']}\n")

        for title, old, new in (
            ("1. The writer invents a citation", DOI, "10.9999/invented"),
            ("2. The writer exaggerates a result", "41.5", "95.5"),
        ):
            print(f"{title}: {old} becomes {new}")
            result = fork(folder, good["task_id"], WRITING_STEP, old, new)
            show(result)
            print()
            passed += _was_caught(result, new)

        print("3. The program is closed halfway through")
        crashing = ScriptedModel(crash_on=6)
        try:
            runtime_for(crashing, folder).run("Do automatic checks help?", "crashed-run")
        except KeyboardInterrupt:
            print(f"Stopped after {len(crashing.calls)} finished steps.")
        fresh = ScriptedModel()
        resumed = runtime_for(fresh, folder).resume("crashed-run")
        repeated = len(crashing.calls) + len(fresh.calls) - len(model.calls)
        print(f"Resumed: {resumed['status']}, {repeated} finished steps repeated.\n")
        passed += resumed["status"] == "completed" and repeated == 0

    print(f"{passed} of 3 problems handled, with 0 API requests.")
    if passed != 3:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
