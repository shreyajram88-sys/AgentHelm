"""The public page runs the real workflow on scripted replies, with no key and no saved data."""

import time

import pytest
from fastapi.testclient import TestClient

from api.demo import CORRECT, PRESETS, DemoRequest, run_demo
from api.routes.demo import WEB
from app.config import Settings, get_settings
from app.limits import limit_visitors
from app.main import app, create_app
from evals.scripted import DOI
from tests.test_access import KEY, live
from tests.test_replay import offline  # noqa: F401

FAKE = "10.9999/invented"
client = TestClient(app)


@pytest.fixture(autouse=True)
def unlimited():
    app.dependency_overrides[limit_visitors] = lambda: None
    yield
    app.dependency_overrides.clear()


def run(draft=CORRECT, **options):
    reply = client.post("/demo/run", json={"draft": draft, **options})
    assert reply.status_code == 200, reply.text
    return reply.json()


def agents(result):
    return [step["agent"] for step in result["steps"]]


def test_a_good_draft_is_published_at_once():
    result = run()
    assert result["status"] == "completed"
    assert CORRECT in result["answer"]
    assert result["first_draft_published"] is True
    assert agents(result) == [
        "supervisor", "research", "reviewer", "analysis", "reviewer", "writing", "reviewer",
        "supervisor",
    ]  # fmt: skip


def test_a_visitors_fake_citation_is_sent_back_with_the_reason():
    result = run(f"Checks reduced errors by 41.5% ({FAKE}).")
    [caught] = [step for step in result["steps"] if step["outcome"] == "sent_back"]
    assert caught["agent"] == "reviewer"
    assert caught["checked_by"] == "code"
    assert FAKE in caught["text"]
    assert FAKE not in result["answer"]
    assert result["first_draft_published"] is False


def test_steps_show_what_each_agent_wrote():
    draft = f"Checks reduced errors by 95% ({DOI})."
    writing = [step for step in run(draft)["steps"] if step["agent"] == "writing"]
    assert [draft in writing[0]["text"], CORRECT in writing[1]["text"]] == [True, True]


def test_steps_have_times_for_the_timeline():
    result = run()
    starts = [step["start_ms"] for step in result["steps"]]
    assert starts == sorted(starts)
    assert all(0 <= step["start_ms"] <= result["total_ms"] for step in result["steps"])


@pytest.mark.parametrize("preset", PRESETS, ids=lambda item: item["id"])
def test_every_preset_does_what_its_label_says(preset):
    assert run(preset["draft"])["first_draft_published"] is (preset["expect"] == "published")


def test_the_presets_include_a_mistake_that_gets_through():
    assert any(item["expect"] == "published" and item["is_mistake"] for item in PRESETS)


def test_closing_the_program_repeats_no_finished_step():
    result = run(crash=True)
    assert result["status"] == "completed"
    [stopped] = [step for step in result["steps"] if step["outcome"] == "interrupted"]
    assert stopped["agent"] == "writing"
    assert agents(result).count("research") == 1
    assert "kept" in [step["outcome"] for step in result["steps"]]


def test_approval_holds_the_answer():
    result = run(approval=True)
    assert (result["status"], result["answer"]) == ("awaiting_approval", "")
    assert CORRECT in result["pending_answer"]


@pytest.mark.parametrize(
    ("decision", "status"),
    [
        ({"action": "approve"}, "completed"),
        ({"action": "reject", "reason": "No."}, "rejected"),
        ({"action": "edit", "text": f"Shorter ({DOI})."}, "completed"),
    ],
)
def test_decisions(decision, status):
    result = run(approval=True, decision=decision)
    assert result["status"] == status
    assert bool(result["answer"]) is (status == "completed")
    assert result["steps"][-1]["outcome"] == "decided"  # No longer waiting.


def test_a_persons_edit_is_checked_too():
    decision = {"action": "edit", "text": f"See {FAKE}."}
    body = {"draft": CORRECT, "approval": True, "decision": decision}
    reply = client.post("/demo/run", json=body)
    assert reply.status_code == 422
    assert "not retrieved" in reply.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {"draft": ""},
        {"draft": "x" * 1501},
        {"draft": CORRECT, "decision": {"action": "approve"}},
        {"draft": CORRECT, "approval": True, "decision": {"action": "reject"}},
        {"draft": CORRECT, "approval": True, "decision": {"action": "edit", "text": "y" * 1501}},
    ],
)
def test_bad_requests_are_refused(body):
    assert client.post("/demo/run", json=body).status_code == 422


@pytest.mark.parametrize(
    "unit", ["1 (", "a hundred ", "one two ", "9 of ", "never ", "10.1000/", "1,", "- ", "é", "\n#"]
)
def test_awkward_text_cannot_make_the_server_slow(unit):
    text = (unit * 1500)[:1500]
    started = time.perf_counter()
    client.post("/demo/run", json={"draft": text})
    assert time.perf_counter() - started < 2


def test_the_demo_ignores_server_settings_and_saves_nothing(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENTHELM_REQUIRE_APPROVAL", "true")
    monkeypatch.setenv("AGENTHELM_MAX_LLM_REQUESTS_PER_RUN", "1")
    assert run()["status"] == "completed"
    assert not (tmp_path / "runs").exists()


def test_the_demo_never_uses_the_network_or_a_live_model(offline):  # noqa: F811
    offline()  # Called directly, because the test client itself opens a local connection.
    assert run_demo(DemoRequest(draft=CORRECT))["status"] == "completed"


def test_the_demo_is_open_while_the_real_api_stays_locked():
    app.dependency_overrides[get_settings] = lambda: live(access_key=KEY)
    try:
        assert run()["status"] == "completed"
        assert client.get("/tasks/running").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_the_page_loads_only_its_own_files():
    page = client.get("/try")
    assert page.status_code == 200
    assert "default-src 'self'" in page.headers["content-security-policy"]
    for path in ("/static/app.js", "/static/common.js", "/static/workspace.css"):
        assert path in page.text
        assert client.get(path).status_code == 200
    assert "https://" not in client.get("/static/app.js").text
    assert "innerHTML" not in client.get("/static/app.js").text  # Visitors' text stays text.


def test_the_page_gets_its_examples_from_the_server():
    data = client.get("/demo").json()
    assert data["paper"]["doi"] == DOI
    assert [item["id"] for item in data["presets"]] == [item["id"] for item in PRESETS]


def test_every_page_uses_the_same_design():
    pages = {path.name: path.read_text(encoding="utf-8") for path in WEB.glob("*.html")}
    names = {"index", "login", "forgot", "offline", "workspace"}
    assert set(pages) == {f"{name}.html" for name in names}
    for text in pages.values():
        assert text.count('rel="stylesheet"') == 1
        assert "/static/workspace.css" in text
    for part in ('class="side"', 'id="pipeline"', 'class="output"', 'id="new-run"'):
        assert part in pages["index.html"]
        assert part in pages["workspace.html"]


@pytest.mark.parametrize("page_only", [True, False])
def test_the_demo_offers_an_account_only_where_there_are_accounts(page_only, tmp_path):
    settings = Settings(_env_file=None, page_only=page_only, workspace_dir=str(tmp_path))
    data = TestClient(create_app(settings)).get("/demo").json()
    assert data["accounts"] is not page_only
