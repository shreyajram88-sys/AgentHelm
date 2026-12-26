"""Accounts: signing in, staying private from each other, and who may use live mode."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.accounts import COOKIE, Accounts
from app.config import Settings
from app.main import create_app
from tests.test_access import KEY, live
from tests.test_replay import offline  # noqa: F401
from tests.test_workspace import PASSWORD, enter, follow, start


@pytest.fixture
def server(tmp_path):
    apps = []

    def launch(settings=None, **values):
        defaults = {"workspace_dir": str(tmp_path), "mock_step_seconds": 0}
        settings = settings or Settings(_env_file=None, **{**defaults, **values})
        app = create_app(settings)
        apps.append(app)
        return app

    yield launch
    for app in apps:
        app.state.desk.close()


def live_server(server, tmp_path):
    return server(live(access_key=KEY, workspace_dir=str(tmp_path), mock_step_seconds=0))


def test_signing_up_signs_you_in_and_signing_out_ends_it(server):
    client = TestClient(server())
    assert client.get("/api/session").status_code == 401
    enter(client, "Ada@Example.com ")
    assert client.get("/api/session").json()["email"] == "ada@example.com"
    token = client.cookies[COOKIE]
    assert client.post("/api/sign-out").status_code == 200
    client.cookies.set(COOKIE, token)  # A copied cookie must stop working too.
    assert client.get("/api/session").status_code == 401


def test_only_the_right_password_works(server):
    app = server()
    enter(TestClient(app), "ada@example.com")
    client = TestClient(app)

    def sign_in(email, password):
        return client.post("/api/sign-in", json={"email": email, "password": password})

    wrong = sign_in("ada@example.com", "not the password")
    unknown = sign_in("nobody@example.com", PASSWORD)
    assert (wrong.status_code, unknown.status_code) == (401, 401)
    assert wrong.json() == unknown.json()  # Does not tell which emails have accounts.
    assert sign_in("ADA@example.com", PASSWORD).status_code == 200


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("not-an-email", PASSWORD),
        ("a@b", PASSWORD),
        ("a b@example.com", PASSWORD),
        ("a@example.com", "short"),
        ("a@example.com", "x" * 201),
        ("a" * 250 + "@example.com", PASSWORD),
        ("longenough@example.com", "longenough@example.com"),
    ],
)
def test_bad_details_are_refused(server, email, password):
    reply = TestClient(server()).post("/api/sign-up", json={"email": email, "password": password})
    assert reply.status_code == 422
    assert password not in reply.text


def test_an_email_can_have_only_one_account(server):
    app = server()
    enter(TestClient(app), "ada@example.com")
    again = {"email": "ADA@example.com", "password": "another password"}
    assert TestClient(app).post("/api/sign-up", json=again).status_code == 409


def test_guessing_is_slowed_down(server):
    app = server()
    enter(TestClient(app), "ada@example.com")
    body = {"email": "ada@example.com", "password": "wrong password"}
    replies = [TestClient(app).post("/api/sign-in", json=body) for _ in range(12)]
    assert replies[-1].status_code == 429
    assert "retry-after" in replies[-1].headers


def test_passwords_and_sessions_are_not_stored_readably(server, tmp_path):
    client = TestClient(server())
    enter(client, "ada@example.com")
    stored = b"".join(path.read_bytes() for path in tmp_path.glob("*.db*"))
    assert PASSWORD.encode() not in stored
    assert client.cookies[COOKIE].encode() not in stored


def test_the_cookie_is_protected(server):
    client = TestClient(server(), base_url="https://testserver")
    body = {"email": "ada@example.com", "password": PASSWORD}
    cookie = client.post("/api/sign-up", json=body).headers["set-cookie"].lower()
    assert all(part in cookie for part in ("httponly", "samesite=lax", "secure", "path=/"))
    plain = TestClient(server()).post("/api/sign-in", json=body).headers["set-cookie"].lower()
    assert "secure" not in plain  # Otherwise signing in on http://localhost would not work.


def test_sessions_expire(server, monkeypatch):
    client = TestClient(server())
    now = [1_000_000.0]
    monkeypatch.setattr("app.accounts.time", lambda: now[0])
    enter(client)
    now[0] += 29 * 86400
    assert client.get("/api/session").status_code == 200
    now[0] += 2 * 86400
    assert client.get("/api/session").status_code == 401


def test_other_websites_cannot_act_for_you(server):
    client = TestClient(server())
    enter(client)
    headers = {"Sec-Fetch-Site": "cross-site"}
    assert client.post("/api/runs", json={"task": "x"}, headers=headers).status_code == 403
    assert client.post("/api/sign-out", headers=headers).status_code == 403


def test_people_cannot_see_or_touch_each_others_runs(server):
    app = server()
    ada, bob = TestClient(app), TestClient(app)
    enter(ada, "ada@example.com")
    enter(bob, "bob@example.com")
    follow(ada, start(ada, "Private to Ada", require_approval=True)["number"])
    assert bob.get("/api/runs").json()["runs"] == []
    assert bob.get("/api/dashboard").json()["totals"]["runs"] == 0
    assert bob.get("/api/storage").json()["runs"] == []
    for method, url, body in [
        ("GET", "", None),
        ("POST", "/pause", None),
        ("POST", "/resume", None),
        ("POST", "/decision", {"action": "approve"}),
        ("DELETE", "", None),
    ]:
        assert bob.request(method, f"/api/runs/1{url}", json=body).status_code == 404
    assert ada.get("/api/runs/1").json()["status"] == "awaiting_approval"
    assert start(bob, "Bob's own")["number"] == 1  # Everyone counts from one.
    assert ada.get("/api/runs/1").json()["title"] == "Private to Ada"


def test_only_the_owner_can_use_live_mode(server, tmp_path):
    client = TestClient(live_server(server, tmp_path))
    enter(client)
    session = client.get("/api/session").json()
    assert (session["live_available"], session["can_unlock_live"]) == (False, True)
    refused = client.post("/api/runs", json={"task": "x", "mode": "live"})
    assert refused.status_code == 403
    assert client.post("/api/owner", json={"access_key": "wrong"}).status_code == 403
    assert client.get("/api/session").json()["live_available"] is False
    assert client.post("/api/owner", json={"access_key": KEY}).status_code == 200
    session = client.get("/api/session").json()
    assert (session["live_available"], session["can_unlock_live"]) == (True, False)


def test_guessing_the_access_key_is_slowed_down(server, tmp_path):
    client = TestClient(live_server(server, tmp_path))
    enter(client)
    replies = [client.post("/api/owner", json={"access_key": str(n)}) for n in range(7)]
    assert replies[-1].status_code == 429
    assert client.post("/api/owner", json={"access_key": KEY}).status_code == 429


def test_nobody_can_become_owner_on_a_mock_server(server):
    client = TestClient(server())
    enter(client)
    assert client.get("/api/session").json()["can_unlock_live"] is False
    assert client.post("/api/owner", json={"access_key": ""}).status_code == 403


def test_a_new_password_signs_out_every_other_device(server):
    app = server()
    laptop, phone = TestClient(app), TestClient(app)
    enter(laptop)
    enter(phone)
    body = {"current": "wrong password", "new": "a different password"}
    assert laptop.post("/api/password", json=body).status_code == 403
    body["current"] = PASSWORD
    assert laptop.post("/api/password", json=body).status_code == 200
    assert laptop.get("/api/session").status_code == 200
    assert phone.get("/api/session").status_code == 401


def test_deleting_an_account_removes_its_runs_and_no_others(server, tmp_path):
    app = server()
    ada, bob = TestClient(app), TestClient(app)
    enter(ada, "ada@example.com")
    enter(bob, "bob@example.com")
    for client in (ada, bob):
        follow(client, start(client)["number"])
    assert ada.post("/api/account/delete", json={"password": "wrong one"}).status_code == 403
    assert ada.post("/api/account/delete", json={"password": PASSWORD}).status_code == 200
    assert ada.get("/api/session").status_code == 401
    assert len(list(tmp_path.glob("mock/*.recording.jsonl"))) == 1
    assert bob.get("/api/runs/1").json()["status"] == "completed"


def test_runs_made_before_accounts_go_to_the_first_account(server, tmp_path):
    with sqlite3.connect(tmp_path / "runs.db") as database:
        database.execute(
            "CREATE TABLE runs (number INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL "
            "UNIQUE, mode TEXT NOT NULL, title TEXT NOT NULL, created TEXT NOT NULL, "
            "seconds REAL NOT NULL DEFAULT 0)"
        )
        for number, title in ((1, "Old one"), (4, "Old four")):
            database.execute(
                "INSERT INTO runs VALUES (?, ?, 'mock', ?, '2026-12-25T00:00:00+00:00', 1)",
                (number, f"t{number}", title),
            )
    database.close()
    app = server(free_runs=0)
    ada, bob = TestClient(app), TestClient(app)
    enter(ada, "ada@example.com")
    enter(bob, "bob@example.com")
    assert [run["number"] for run in ada.get("/api/runs").json()["runs"]] == [4, 1]
    assert bob.get("/api/runs").json()["runs"] == []
    assert start(ada)["number"] == 5


def test_sign_up_can_be_closed(server):
    client = TestClient(server(open_sign_up=False))
    body = {"email": "a@example.com", "password": PASSWORD}
    assert client.post("/api/sign-up", json=body).status_code == 403


def test_the_link_leads_to_the_login_page_then_the_app(server):
    client = TestClient(server())
    assert client.get("/").url.path == "/login"
    assert client.get("/app").url.path == "/login"
    enter(client)
    assert client.get("/").url.path == "/app"
    assert client.get("/login").url.path == "/app"
    assert client.get("/try").status_code == 200  # Needs no account.


def test_a_forgotten_password_can_be_reset_on_the_server(server, tmp_path):
    client = TestClient(server())
    enter(client)
    assert Accounts(tmp_path).reset_password("ada@example.com", "a new password") is True
    assert client.get("/api/session").status_code == 401
    assert Accounts(tmp_path).reset_password("nobody@example.com", "a new password") is False


@pytest.mark.parametrize("is_open", [True, False])
def test_the_login_page_knows_whether_it_may_offer_sign_up(server, is_open):
    client = TestClient(server(open_sign_up=is_open))
    assert client.get("/api/welcome").json() == {
        "sign_up_open": is_open,
        "reset_by_email": False,
    }


def test_private_pages_are_checked_again_on_every_visit(server):
    client = TestClient(server())
    assert client.get("/login").headers["cache-control"] == "no-cache"
    enter(client)
    assert client.get("/app").headers["cache-control"] == "no-cache"


def test_the_login_page_and_its_script_are_served(server):
    client = TestClient(server())
    assert "/static/login.js" in client.get("/login").text
    script = client.get("/static/login.js").text
    assert "innerHTML" not in script
    assert "localStorage" not in script  # A password must never be kept in the browser's storage.


def here(app, **headers):
    """A browser on the same computer as the server."""
    return TestClient(
        app, base_url="http://localhost:8000", client=("127.0.0.1", 5000), headers=headers
    )


def is_owner(client):
    return client.get("/api/session").json()["owner"]


def test_whoever_runs_the_server_is_its_owner_without_a_key(server, tmp_path):
    app = live_server(server, tmp_path)
    stranger = TestClient(app)
    enter(stranger, "stranger@example.com")
    assert not is_owner(stranger)
    owner = here(app)
    enter(owner, "ada@example.com")
    assert is_owner(owner)
    assert owner.get("/api/session").json()["live_available"] is True
    second = here(app)
    enter(second, "bob@example.com")
    assert not is_owner(second)  # Only one account becomes the owner this way.


def test_an_older_account_becomes_owner_when_it_signs_in_on_this_computer(server):
    app = server()
    enter(TestClient(app), "ada@example.com")
    client = here(app)
    enter(client, "ada@example.com")
    assert is_owner(client)


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-For": "203.0.113.9"},
        {"CF-Connecting-IP": "203.0.113.9"},
        {"Forwarded": "for=203.0.113.9"},
        {"X-Forwarded-Host": "abc.example.com"},
        {"Host": "abc.trycloudflare.com"},
    ],
)
def test_visitors_through_a_public_link_never_become_owner(server, headers):
    client = here(server(), **headers)
    enter(client)
    assert not is_owner(client)


def test_visitors_get_two_runs_and_the_owner_any_number(server):
    app = server()
    owner, visitor = here(app), TestClient(app)
    enter(owner, "ada@example.com")
    enter(visitor, "bob@example.com")
    left = []
    for _ in range(2):
        left.append(visitor.get("/api/session").json()["runs_left"])
        follow(visitor, start(visitor)["number"])
    visitor.delete("/api/runs/1")  # Deleting a run does not give another.
    left.append(visitor.get("/api/session").json()["runs_left"])
    assert left == [2, 1, 0]
    refused = visitor.post("/api/runs", json={"task": "A third one"})
    assert refused.status_code == 403
    assert "your own AgentHelm" in refused.json()["detail"]
    assert visitor.get("/api/runs/2").json()["status"] == "completed"  # Old runs stay readable.
    for _ in range(3):
        follow(owner, start(owner)["number"])
    assert owner.get("/api/session").json()["runs_left"] is None


def test_the_free_runs_can_be_changed_or_unlimited(server):
    client = TestClient(server(free_runs=0))
    enter(client)
    assert client.get("/api/session").json()["runs_left"] is None


def test_no_tool_on_the_app_screen_reaches_the_network(server, tmp_path, offline):  # noqa: F811
    desk = live_server(server, tmp_path).state.desk
    offline()  # Tools are called directly, because the test client opens a local connection.
    for tool in desk.tools():
        numbers = {"integer", "number"}
        values = {item["name"]: 1 if item["type"] in numbers else "x" for item in tool["fields"]}
        assert "leave the recording" not in str(desk.try_tool(tool["name"], values))


def test_the_page_tells_visitors_how_to_get_their_own_copy(server):
    client = TestClient(server())
    enter(client)
    page = client.get("/app").text
    assert "https://github.com/shreyajram88-sys/AgentHelm" in page
    assert "python -m app.setup" in page
    assert "https://console.groq.com/keys" in page
