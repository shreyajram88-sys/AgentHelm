"""Setting a new password through a link sent by email. No test sends a real email."""

import json
import logging
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

import app.mailer
from app.accounts import Accounts
from app.config import Settings
from app.mailer import EmailNotSent, Mailer
from tests.test_accounts import server  # noqa: F401
from tests.test_workspace import PASSWORD, enter

SITE = "https://helm.example.com"
EMAIL = {"brevo_api_key": "made-up-key", "email_from": "helm@example.com", "public_url": SITE}
NEW = "a different password"


class Outbox:
    """Keeps emails instead of sending them."""

    def __init__(self, broken=False):
        self.sent = []
        self.broken = broken

    def send(self, to, subject, text):
        if self.broken:
            raise EmailNotSent("The email service answered 500.")
        self.sent.append((to, subject, text))

    def token(self):
        [line] = [line for line in self.sent[-1][2].splitlines() if line.startswith("http")]
        address, token = line.split("#")
        assert address == f"{SITE}/reset"
        return token


@pytest.fixture
def site(server):  # noqa: F811
    app = server(**EMAIL)
    app.state.mailer = Outbox()
    return app


def ask(client, email="ada@example.com", **headers):
    return client.post("/api/password/forgot", json={"email": email}, headers=headers)


def renew(client, token, new=NEW):
    return client.post("/api/password/reset", json={"token": token, "new": new})


def sign_in(app, password):
    body = {"email": "ada@example.com", "password": password}
    return TestClient(app).post("/api/sign-in", json=body).status_code


def test_the_link_sets_a_new_password_and_signs_out_every_device(site):
    laptop, visitor = TestClient(site), TestClient(site)
    enter(laptop, "ada@example.com")
    assert ask(visitor, " ADA@example.com ").status_code == 202
    [(to, _, _)] = site.state.mailer.sent
    assert to == "ada@example.com"
    assert laptop.get("/api/session").status_code == 200  # Asking alone changes nothing.
    assert renew(visitor, site.state.mailer.token()).status_code == 200
    assert laptop.get("/api/session").status_code == 401
    assert (sign_in(site, PASSWORD), sign_in(site, NEW)) == (401, 200)


def test_the_reply_does_not_tell_who_has_an_account(site):
    enter(TestClient(site), "ada@example.com")
    known, unknown = ask(TestClient(site)), ask(TestClient(site), "nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert len(site.state.mailer.sent) == 1


def test_a_link_works_once(site):
    client = TestClient(site)
    enter(client, "ada@example.com")
    ask(client)
    ask(client)
    second = site.state.mailer.token()
    site.state.mailer.sent.pop()
    first = site.state.mailer.token()
    assert renew(client, first).status_code == 200
    assert renew(client, first, "yet another password").status_code == 410
    assert renew(client, second, "yet another password").status_code == 410  # Nor an older one.
    assert sign_in(site, NEW) == 200


def test_a_link_ends_after_30_minutes(site, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr("app.accounts.time", lambda: now[0])
    client = TestClient(site)
    enter(client, "ada@example.com")
    ask(client)
    now[0] += 31 * 60
    assert renew(client, site.state.mailer.token()).status_code == 410
    assert sign_in(site, PASSWORD) == 200


def test_a_refused_password_does_not_use_up_the_link(site):
    client = TestClient(site)
    enter(client, "ada@example.com")
    ask(client)
    token = site.state.mailer.token()
    refused = renew(client, token, "short")
    assert refused.status_code == 422
    assert "short" not in refused.text
    assert renew(client, token).status_code == 200


@pytest.mark.parametrize("token", ["", "made up", "x" * 5000])
def test_an_invented_link_is_refused(site, token):
    enter(TestClient(site), "ada@example.com")
    assert renew(TestClient(site), token).status_code == 410


def test_changing_the_password_or_deleting_the_account_ends_its_links(site):
    client = TestClient(site)
    enter(client, "ada@example.com")
    ask(client)
    token = site.state.mailer.token()
    client.post("/api/password", json={"current": PASSWORD, "new": NEW})
    assert renew(client, token).status_code == 410
    ask(client)
    token = site.state.mailer.token()
    assert client.post("/api/account/delete", json={"password": NEW}).status_code == 200
    assert renew(client, token).status_code == 410


def test_links_are_not_stored_readably(site, tmp_path):
    client = TestClient(site)
    enter(client, "ada@example.com")
    ask(client)
    assert site.state.mailer.token().encode() not in (tmp_path / "accounts.db").read_bytes()


def test_nobody_can_flood_an_inbox(site):
    enter(TestClient(site), "ada@example.com")
    replies = [
        ask(TestClient(site, client=(f"203.0.113.{number}", 5000))) for number in range(5)
    ]  # Each from another address.
    assert [reply.status_code for reply in replies] == [202, 202, 202, 429, 429]
    assert "minutes" in replies[-1].json()["detail"]
    assert len(site.state.mailer.sent) == 3


def test_one_visitor_cannot_ask_for_many_emails(site):
    client = TestClient(site)
    codes = [ask(client, f"person{number}@example.com").status_code for number in range(5)]
    assert codes == [202, 202, 202, 429, 429]


def test_the_link_never_points_where_the_visitor_says(site):
    client = TestClient(site)
    enter(client, "ada@example.com")
    ask(client, Host="evil.example", **{"X-Forwarded-Host": "evil.example"})
    assert site.state.mailer.token()  # Checks the address too.


def test_other_websites_cannot_ask(site):
    assert ask(TestClient(site), **{"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_a_failed_email_is_logged_without_the_address_or_link(site, caplog):
    site.state.mailer.broken = True
    enter(TestClient(site), "ada@example.com")
    with caplog.at_level(logging.INFO):
        assert ask(TestClient(site)).status_code == 202
    assert "answered 500" in caplog.text
    assert "ada@example.com" not in caplog.text
    assert "/reset#" not in caplog.text


@pytest.mark.parametrize("missing", sorted(EMAIL))
def test_without_email_set_up_the_page_says_what_to_do(server, missing):  # noqa: F811
    client = TestClient(server(**{**EMAIL, missing: " "}))
    assert client.get("/api/welcome").json()["reset_by_email"] is False
    reply = ask(client)
    assert reply.status_code == 503
    assert "python -m app.accounts reset" in reply.json()["detail"]


def test_the_public_address_must_be_a_whole_one():
    for wrong in ("helm.example.com", "http://helm.example.com"):
        with pytest.raises(ValueError, match="PUBLIC_URL"):
            Settings(_env_file=None, public_url=wrong)
    assert Settings(_env_file=None, public_url="http://localhost:8766/").public_url == (
        "http://localhost:8766"
    )


def test_the_pages_are_served(site):
    client = TestClient(site)
    assert 'href="/forgot"' in client.get("/login").text
    enter(client, "ada@example.com")
    for path in ("/forgot", "/reset"):  # Also for someone who is signed in.
        reply = client.get(path)
        assert "/static/forgot.js" in reply.text
        assert reply.headers["referrer-policy"] == "no-referrer"
    assert "innerHTML" not in client.get("/static/forgot.js").text


def test_a_database_made_before_reset_links_still_works(tmp_path):
    Accounts(tmp_path).create("ada@example.com", PASSWORD)
    old = Accounts(tmp_path)
    old._database.write("DROP TABLE resets")
    accounts = Accounts(tmp_path)
    email, token = accounts.start_reset("ada@example.com")
    assert (email, accounts.finish_reset(token, NEW)) == ("ada@example.com", True)


def test_the_email_goes_to_brevo(monkeypatch):
    asked = []

    def reply(request, timeout):
        asked.append((request, timeout))
        return BytesIO(b"{}")

    monkeypatch.setattr(app.mailer, "urlopen", reply)
    Mailer("made-up-key", "helm@example.com").send("ada@example.com", "Hello", "Some text")
    [(request, timeout)] = asked
    assert request.full_url == "https://api.brevo.com/v3/smtp/email"
    assert request.get_header("Api-key") == "made-up-key"
    assert timeout <= 20
    assert json.loads(request.data) == {
        "sender": {"name": "AgentHelm", "email": "helm@example.com"},
        "to": [{"email": "ada@example.com"}],
        "subject": "Hello",
        "textContent": "Some text",
    }


@pytest.mark.parametrize(
    "problem", [HTTPError("u", 401, "secret", {}, None), TimeoutError("secret"), OSError("secret")]
)
def test_problems_at_brevo_are_reported_without_details(monkeypatch, problem):
    def fail(*_, **__):
        raise problem

    monkeypatch.setattr(app.mailer, "urlopen", fail)
    with pytest.raises(EmailNotSent) as caught:
        Mailer("made-up-key", "helm@example.com").send("ada@example.com", "Hello", "Text")
    assert "secret" not in str(caught.value)
    assert "ada" not in str(caught.value)


def test_the_hosted_app_asks_for_the_email_settings_and_stores_no_key():
    text = (Path(__file__).parent.parent / "render.yaml").read_text(encoding="utf-8")
    assert "- key: AGENTHELM_BREVO_API_KEY\n        sync: false" in text
    assert "- key: AGENTHELM_EMAIL_FROM\n        sync: false" in text
    assert "- key: AGENTHELM_PUBLIC_URL\n        value: https://agenthelm.onrender.com" in text
