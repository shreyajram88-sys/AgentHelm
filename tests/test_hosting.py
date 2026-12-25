"""What render.yaml puts online: Mock only, no open task API, and accounts that last."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).parent.parent


def test_the_hosted_app_is_mock_only_and_keeps_its_task_api_closed():
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    entries = text.split("- key: ")[1:]
    values = {item.split("\n")[0].strip(): item.split("\n")[1].strip() for item in entries}
    assert values["AGENTHELM_MOCK_MODE"] == 'value: "true"'
    assert values["AGENTHELM_PAGE_ONLY"] == 'value: "false"'
    assert values["AGENTHELM_ACCESS_KEY"] == "generateValue: true"
    assert values["AGENTHELM_DATABASE_URL"] == "sync: false"
    assert "GROQ" not in text
    assert "plan: free" in text


def test_a_visitor_cannot_dodge_the_limit_by_inventing_an_address(tmp_path):
    values = {"workspace_dir": str(tmp_path), "mock_mode": True, "demo_runs_per_minute": 1}
    app = create_app(Settings(_env_file=None, visitor_address_header="CF-Connecting-IP", **values))
    client = TestClient(app)

    def run(real, invented):
        headers = {"CF-Connecting-IP": real, "X-Forwarded-For": invented}
        return client.post("/demo/run", json={"draft": "Hello."}, headers=headers).status_code

    assert run("203.0.113.7", "198.51.100.1") == 200
    assert run("203.0.113.7", "198.51.100.2") == 429
    assert run("203.0.113.8", "198.51.100.2") == 200


def test_render_names_the_header_that_visitors_cannot_change():
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "- key: AGENTHELM_VISITOR_ADDRESS_HEADER\n        value: CF-Connecting-IP" in text
