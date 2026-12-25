"""The API needs its access key in live mode, and limits how often live runs start."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.routes.tasks import get_runtime
from app.config import Settings, get_settings
from app.main import app, create_app
from orchestration.graph import RunsLimited
from tests.test_replay import offline, record, scripted  # noqa: F401

KEY = "test-access-key-0123456789"
ROUTES = [
    ("POST", "/tasks"),
    ("GET", "/tasks/running"),
    ("GET", "/tasks/x"),
    ("POST", "/tasks/x/resume"),
    ("POST", "/tasks/x/cancel"),
    ("POST", "/tasks/x/decision"),
]


def live(**values):
    return Settings(
        _env_file=None, mock_mode=False, llm_provider="openai", openai_api_key="test-only", **values
    )


@pytest.fixture
def serve(record):  # noqa: F811
    def start(settings, **overrides):
        runtime = record(scripted(), **overrides)
        app.dependency_overrides[get_runtime] = lambda: runtime
        app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(app)

    yield start
    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "url"), ROUTES)
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": "é"}])
def test_every_task_route_needs_the_key(serve, method, url, headers):
    client = serve(live(access_key=KEY))
    headers = {name: value.encode() for name, value in headers.items()}
    reply = client.request(method, url, headers=headers)
    assert reply.status_code == 401
    assert KEY not in reply.text


def test_every_route_is_covered_above():
    served = {(m, path) for path, item in app.openapi()["paths"].items() for m in item}
    # Open to everyone, because neither can use the model or see a run.
    public = {("get", "/health"), ("get", "/demo"), ("post", "/demo/run")}
    # The app screen's routes have the same check in test_workspace.py.
    served = {(method, path) for method, path in served if not path.startswith("/api/")}
    assert len(served - public) == len(ROUTES)


def test_the_right_key_works(serve):
    client = serve(live(access_key=KEY))
    reply = client.post("/tasks", json={"task": "Investigate"}, headers={"X-API-Key": KEY})
    assert reply.json()["status"] == "completed"


def test_health_needs_no_key(serve):
    assert serve(live(access_key=KEY)).get("/health").status_code == 200


def test_live_mode_without_a_key_serves_nothing(serve):
    assert serve(live()).get("/tasks/running").status_code == 503


def test_mock_mode_is_open_unless_a_key_is_set(serve):
    assert serve(Settings(_env_file=None)).get("/tasks/running").status_code == 200
    locked = serve(Settings(_env_file=None, access_key=KEY))
    assert locked.get("/tasks/running").status_code == 401


def test_the_server_refuses_to_start_live_without_a_key():
    with pytest.raises(RuntimeError, match="AGENTHELM_ACCESS_KEY"), TestClient(create_app(live())):
        pass
    with TestClient(create_app(live(access_key=KEY))):
        pass


def test_short_keys_are_refused_and_blank_means_none():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, access_key="short")
    assert Settings(_env_file=None, access_key="  ").access_key is None
    assert KEY not in repr(Settings(_env_file=None, access_key=KEY))


def test_live_runs_are_limited_per_hour(serve, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("orchestration.graph.monotonic", lambda: now[0])
    client = serve(Settings(_env_file=None), max_live_runs_per_hour=2)

    def post(key):
        return client.post("/tasks", json={"task": "Go"}, headers={"Idempotency-Key": key})

    assert [post("a").status_code, post("a").status_code, post("b").status_code] == [200] * 3
    refused = post("c")
    assert refused.status_code == 429
    assert refused.headers["retry-after"] == "3600"
    assert post("a").status_code == 200  # Returning an earlier run starts nothing.
    now[0] += 3601
    assert post("c").status_code == 200


def test_resuming_counts_and_a_refusal_leaves_the_run_resumable(record, monkeypatch):  # noqa: F811
    now = [1000.0]
    monkeypatch.setattr("orchestration.graph.monotonic", lambda: now[0])
    runtime = record(scripted(fail_on=[4]), max_live_runs_per_hour=1)
    failed = runtime.run("Investigate")
    with pytest.raises(RunsLimited):
        runtime.resume(failed["task_id"])
    assert runtime.running() == []
    now[0] += 3601
    assert runtime.resume(failed["task_id"])["status"] == "completed"


def test_mock_runs_are_not_limited(settings, registry):
    from orchestration.graph import build_workflow

    runtime = build_workflow(settings, registry)
    assert all(runtime.run("Note")["status"] == "completed" for _ in range(20))
