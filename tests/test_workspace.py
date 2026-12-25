"""The app screen's runs: in the background, numbered, followed live, paused and resumed."""

import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.workspace import RunDesk, _active_agent
from tests.test_access import KEY, live

DONE = {"completed", "failed", "paused", "awaiting_approval", "rejected"}


PASSWORD = "only for these tests"


def enter(client, email="ada@example.com"):
    """Sign up, or sign in if the account exists."""
    body = {"email": email, "password": PASSWORD}
    if client.post("/api/sign-up", json=body).status_code != 201:
        assert client.post("/api/sign-in", json=body).status_code == 200


@pytest.fixture
def desk(tmp_path):
    desks = []

    def open_desk(step_seconds=0.0, **values):
        settings = Settings(
            _env_file=None,
            workspace_dir=str(tmp_path),
            mock_step_seconds=step_seconds,
            **{"free_runs": 0, **values},
        )
        app = create_app(settings)
        client = TestClient(app)
        enter(client)
        desks.append(client)
        return client

    yield open_desk
    for client in desks:
        client.app.state.desk.close()


def start(client, task="Are AI answers reliable?", **options):
    reply = client.post("/api/runs", json={"task": task, **options})
    assert reply.status_code == 202, reply.text
    return reply.json()


def follow(client, number, until=DONE):
    limit = time.monotonic() + 15
    while time.monotonic() < limit:
        run = client.get(f"/api/runs/{number}").json()
        if run["status"] in until:
            return run
        time.sleep(0.02)
    raise AssertionError(f"still {run['status']}")


def stage(run, name):
    return next(item for item in run["stages"] if item["agent"] == name)


def test_a_run_starts_at_once_and_finishes_in_the_background(desk):
    client = desk(step_seconds=0.05)
    started = start(client)
    assert started["status"] == "running"
    run = follow(client, started["number"])
    assert run["status"] == "completed"
    assert [item["state"] for item in run["stages"]] == ["done"] * 5


def test_the_sample_run_shows_a_mistake_being_sent_back(desk):
    client = desk()
    run = follow(client, start(client)["number"])
    assert run["iteration"] == 2
    assert "95" in run["sent_back"][0]
    assert "95%" not in run["output"]["text"]
    assert run["citations"][0]["doi"] in run["output"]["text"]
    assert stage(run, "reviewer")["title"] == "3 approved, 1 sent back"
    assert stage(run, "writing")["title"] == "Draft v2"


def test_progress_moves_from_agent_to_agent(desk):
    client = desk(step_seconds=0.05)
    number = start(client)["number"]
    seen = []
    while (run := client.get(f"/api/runs/{number}").json())["status"] == "running":
        active = [item["agent"] for item in run["stages"] if item["state"] == "active"]
        assert len(active) == 1
        if seen[-1:] != active:
            seen += active
        time.sleep(0.01)
    assert seen[:3] == ["supervisor", "research", "reviewer"]
    assert seen.count("writing") == 2


def test_runs_are_numbered_and_the_latest_comes_first(desk):
    client = desk()
    for task in ("First question", "Second question"):
        follow(client, start(client, task)["number"])
    runs = client.get("/api/runs").json()["runs"]
    assert [(run["number"], run["title"]) for run in runs] == [
        (2, "Second question"),
        (1, "First question"),
    ]


def test_pause_and_resume_keep_finished_work(desk):
    client = desk(step_seconds=0.1)
    number = start(client)["number"]
    while stage(client.get(f"/api/runs/{number}").json(), "analysis")["state"] != "active":
        time.sleep(0.01)
    assert client.post(f"/api/runs/{number}/pause").status_code == 202
    paused = follow(client, number)
    assert (paused["status"], stage(paused, "research")["state"]) == ("paused", "done")
    time.sleep(0.2)
    assert client.get(f"/api/runs/{number}").json()["seconds"] == paused["seconds"]
    assert client.post(f"/api/runs/{number}/resume").status_code == 202
    assert follow(client, number)["status"] == "completed"
    assert client.post(f"/api/runs/{number}/resume").status_code == 409
    assert client.post(f"/api/runs/{number}/pause").status_code == 409


def test_history_survives_a_restart_and_an_interrupted_run_can_continue(desk):
    first = desk(step_seconds=0.05)
    done = follow(first, start(first)["number"])
    number = start(first)["number"]
    first.app.state.desk.close()  # Stops the second run where it is.
    second = desk()
    assert second.get("/api/runs/1").json()["output"] == done["output"]
    assert second.get(f"/api/runs/{number}").json()["status"] == "paused"
    assert second.post(f"/api/runs/{number}/resume").status_code == 202
    assert follow(second, number)["status"] == "completed"


def test_an_answer_can_be_held_and_decided(desk):
    client = desk()
    number = start(client, require_approval=True)["number"]
    held = follow(client, number)
    assert held["status"] == "awaiting_approval"
    bad = {"action": "edit", "text": "See 10.9999/fake."}
    assert client.post(f"/api/runs/{number}/decision", json=bad).status_code == 422
    reply = client.post(f"/api/runs/{number}/decision", json={"action": "approve"})
    assert reply.json()["status"] == "completed"


def test_live_is_refused_unless_the_server_allows_it(desk):
    client = desk()
    session = client.get("/api/session").json()
    assert session["live_available"] is False
    reply = client.post("/api/runs", json={"task": "x", "mode": "live"})
    assert reply.status_code == 403


def test_mock_runs_never_use_the_live_model(tmp_path):
    settings = live(access_key=KEY, workspace_dir=str(tmp_path), mock_step_seconds=0)
    client = TestClient(create_app(settings))
    enter(client)
    run = follow(client, start(client, mode="mock")["number"])
    assert (run["status"], run["mode"], run["tokens"]) == ("completed", "mock", 0)
    client.app.state.desk.close()


def test_only_a_few_runs_work_at_the_same_time(desk):
    client = desk(step_seconds=0.3)
    replies = [client.post("/api/runs", json={"task": "x"}).status_code for _ in range(5)]
    assert replies == [202, 202, 202, 429, 429]


@pytest.mark.parametrize("task", ["", "   ", "x" * 20_001])
def test_bad_tasks_are_refused(desk, task):
    assert desk().post("/api/runs", json={"task": task}).status_code == 422


def test_unknown_runs_are_not_found(desk):
    client = desk()
    for method, url in [("GET", "/9"), ("POST", "/9/pause"), ("POST", "/9/resume")]:
        assert client.request(method, f"/api/runs{url}").status_code == 404


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", "/api/session"),
        ("GET", "/api/runs"),
        ("POST", "/api/runs"),
        ("GET", "/api/runs/1"),
        ("POST", "/api/runs/1/pause"),
        ("POST", "/api/runs/1/resume"),
        ("POST", "/api/runs/1/decision"),
    ],
)
def test_every_workspace_route_needs_an_account(tmp_path, method, url):
    settings = live(access_key=KEY, workspace_dir=str(tmp_path))
    client = TestClient(create_app(settings), headers={"X-API-Key": KEY})
    assert client.request(method, url).status_code == 401


def test_the_public_image_serves_no_workspace(tmp_path):
    settings = Settings(_env_file=None, page_only=True, workspace_dir=str(tmp_path / "none"))
    client = TestClient(create_app(settings))
    assert {
        client.get(url).status_code for url in ("/app", "/login", "/api/runs", "/api/session")
    } == {404}
    assert not (tmp_path / "none").exists()


def test_nothing_is_written_until_someone_signs_up(tmp_path):
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "new"))
    client = TestClient(create_app(settings))
    assert client.get("/api/runs").status_code == 401
    assert not (tmp_path / "new").exists()


def test_the_screen_is_served_with_its_files(desk):
    client = desk()
    page = client.get("/app")
    assert "default-src 'self'" in page.headers["content-security-policy"]
    for name in (
        "common.js",
        "workspace.js",
        "pages.js",
        "workspace.css",
        "icons.svg",
        "logo-192.png",
    ):
        assert client.get(f"/static/{name}").status_code == 200
    script = client.get("/static/workspace.js").text
    assert "innerHTML" not in script  # Model and visitor text stays text.


def test_the_desk_closes_twice_without_harm(tmp_path):
    desk = RunDesk(Settings(_env_file=None, workspace_dir=str(tmp_path)))
    desk.close()
    desk.close()


@pytest.mark.parametrize("status", ["completed", "awaiting_approval"])
def test_a_run_that_is_just_ending_does_not_jump_back_to_the_writer(status):
    assert _active_agent({"status": status, "current_agent": "writing"}) == "supervisor"


def test_sample_answers_are_announced_before_and_after_a_run(desk):
    page = desk().get("/app").text
    assert 'id="sample"' in page.split('id="document"')[0]  # Above the answer.
    assert 'id="sample-note"' in page.split('id="start"')[0]  # Before the start button.
    assert page.count("Your question is not used") == 2
