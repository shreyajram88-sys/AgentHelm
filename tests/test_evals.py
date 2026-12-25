"""The fault tests must be able to fail, and the published table must match them."""

from pathlib import Path

import pytest

import agents.reviewer_agent
import orchestration.grounding
from evals import __main__ as command
from evals.scenarios import SCENARIOS, run_all
from tests.test_replay import offline  # noqa: F401


@pytest.fixture(scope="module")
def results():
    return run_all()


def test_every_scenario_behaves_as_published(results):
    assert [item.scenario.name for item in results if not item.as_expected] == []
    assert len(results) >= 25
    assert len({item.scenario.name for item in results}) == len(results)


def test_weaknesses_are_listed_too():
    assert any(item.known_gap for item in SCENARIOS)
    assert any(item.known_gap for item in SCENARIOS if item.group == "Good answers")


@pytest.mark.parametrize("check", ["unsupported_dois", "unsupported_numbers", "wording_problem"])
def test_turning_a_check_off_is_noticed(monkeypatch, check):
    for module in (agents.reviewer_agent, orchestration.grounding):
        monkeypatch.setattr(module, check, lambda *_: None)
    broken = [item for item in run_all("Bad content") if not item.as_expected]
    assert len(broken) >= 2


def test_a_scenario_that_crashes_counts_as_not_handled(monkeypatch):
    def crash(_):
        raise RuntimeError("scenario bug")

    monkeypatch.setattr(SCENARIOS[0], "check", crash)
    assert not run_all(SCENARIOS[0].group)[0].handled


def test_published_table_is_current(results):
    published = Path("docs/evals.md").read_text(encoding="utf-8")
    assert published == command.report(results), "Run: python -m evals --write"
    # The README repeats the summary, so it must be updated as well.
    assert "\n".join(command._group_table(results)) in Path("README.md").read_text(encoding="utf-8")


def test_command_fails_when_a_result_changes(monkeypatch, capsys, offline):  # noqa: F811
    offline()
    command.main([])
    assert "as published" in capsys.readouterr().out
    monkeypatch.setattr(SCENARIOS[0], "check", lambda _: SCENARIOS[0].known_gap)
    with pytest.raises(SystemExit) as stopped:
        command.main([])
    assert stopped.value.code == 1
