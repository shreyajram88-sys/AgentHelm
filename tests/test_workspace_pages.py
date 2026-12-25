"""The pages beside the runs: dashboard, tools, storage, fault tests and settings."""

import pytest

from evals.scenarios import SCENARIOS, run_all
from tests.test_access import KEY, live
from tests.test_workspace import desk, follow, start  # noqa: F401


def test_the_dashboard_counts_real_runs(desk):  # noqa: F811
    client = desk()
    assert client.get("/api/dashboard").json()["runs"] == []
    follow(client, start(client)["number"])
    follow(client, start(client, require_approval=True)["number"])
    data = client.get("/api/dashboard").json()
    assert data["totals"] == {"runs": 2, "completed": 1, "waiting": 1, "sent_back": 2, "tokens": 0}
    assert data["runs"][0]["iteration"] == 2


def test_the_tool_page_lists_tools_with_who_may_use_them(desk):  # noqa: F811
    tools = {item["name"]: item for item in desk().get("/api/tools").json()["tools"]}
    assert tools["calculator"]["agents"] == sorted(tools["calculator"]["agents"])
    assert tools["calculator"]["agents"]
    assert [field["name"] for field in tools["calculator"]["fields"]] == ["expression"]


def test_a_tool_can_be_tried_with_its_own_checks(desk):  # noqa: F811
    client = desk()

    def use(name, **values):
        return client.post(f"/api/tools/{name}", json={"values": values})

    assert "42" in str(use("calculator", expression="6 * 7").json()["output"])
    refused = use("calculator", expression="__import__('os')").json()
    assert (refused["success"], bool(refused["error"])) == (False, True)
    assert use("nothing").status_code == 404
    assert use("calculator", expression="9" * 50_001).status_code == 422


def test_storage_lists_sizes_and_deletes_every_file_of_a_run(desk, tmp_path):  # noqa: F811
    client = desk()
    for _ in range(2):
        follow(client, start(client)["number"])
    saved = client.get("/api/storage").json()
    assert [item["number"] for item in saved["runs"]] == [2, 1]
    assert saved["bytes"] == sum(item["bytes"] for item in saved["runs"]) > 1000
    assert len(list(tmp_path.glob("mock/*"))) == 6
    assert client.delete("/api/runs/1").status_code == 200
    assert len(list(tmp_path.glob("mock/*"))) == 3
    assert client.get("/api/runs/1").status_code == 404
    assert client.delete("/api/runs/1").status_code == 404
    assert start(client)["number"] == 3  # A number is never used twice.


def test_a_working_run_cannot_be_deleted(desk):  # noqa: F811
    client = desk(step_seconds=0.2)
    number = start(client)["number"]
    assert client.delete(f"/api/runs/{number}").status_code == 409


def test_the_evaluator_reports_misses_too(desk, monkeypatch):  # noqa: F811
    results = run_all("Broken steps") + [
        item for item in run_all("Good answers") if not item.handled
    ]
    monkeypatch.setattr("app.workspace.run_all", lambda: results)
    client = desk()
    assert client.get("/api/evaluator").json() == {"result": None, "tests": len(SCENARIOS)}
    result = client.post("/api/evaluator").json()["result"]
    assert (result["handled"], result["total"]) == (len(results) - 1, len(results))
    assert [item["group"] for item in result["groups"]] == ["Broken steps", "Good answers"]
    assert [item["handled"] for item in result["missed"]] == [False]
    assert client.get("/api/evaluator").json()["result"] == result


def test_settings_never_show_a_secret(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = live(access_key=KEY, workspace_dir=str(tmp_path))
    text = TestClient(create_app(settings), headers={"X-API-Key": KEY}).get("/api/settings").text
    assert KEY not in text
    assert "test-only" not in text
    assert '"key_set":true' in text


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", "/api/dashboard"),
        ("GET", "/api/tools"),
        ("POST", "/api/tools/calculator"),
        ("GET", "/api/storage"),
        ("DELETE", "/api/runs/1"),
        ("GET", "/api/evaluator"),
        ("POST", "/api/evaluator"),
        ("GET", "/api/settings"),
    ],
)
def test_every_page_needs_the_key_in_live_mode(tmp_path, method, url):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    settings = live(access_key=KEY, workspace_dir=str(tmp_path))
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    assert TestClient(app).request(method, url).status_code == 401
