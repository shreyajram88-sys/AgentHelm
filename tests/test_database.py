"""Accounts and runs survive a host that loses its files, when they are kept in Postgres.

These need a database: set AGENTHELM_TEST_DATABASE_URL. Each test uses its own schema in it.
"""

import os
import shutil
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.accounts import Accounts, EmailTaken
from app.config import Settings
from app.main import create_app
from tests.test_workspace import PASSWORD, enter, follow, start

URL = os.environ.get("AGENTHELM_TEST_DATABASE_URL", "")
needs_database = pytest.mark.skipif(not URL, reason="AGENTHELM_TEST_DATABASE_URL is not set")


@pytest.fixture
def url():
    import psycopg

    name = f"test_{uuid4().hex}"
    with psycopg.connect(URL, autocommit=True) as database:
        database.execute(f"CREATE SCHEMA {name}")
        yield f"{URL}{'&' if '?' in URL else '?'}options=-csearch_path%3D{name}"
        database.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def host(url, tmp_path):
    """Start the server as on a host that empties its disk each time it starts."""
    running = []

    def launch(**values):
        for app in running:
            app.state.desk.close()
            app.state.accounts.close()
        running.clear()
        folder = tmp_path / "disk"
        shutil.rmtree(folder, ignore_errors=True)
        values = {"mock_step_seconds": 0, "workspace_dir": str(folder), **values}
        running.append(create_app(Settings(_env_file=None, database_url=url, **values)))
        return running[0]

    yield launch
    for app in running:
        app.state.desk.close()
        app.state.accounts.close()


@needs_database
def test_accounts_runs_and_the_free_run_count_survive_an_empty_disk(host):
    client = TestClient(host())
    enter(client)
    before = follow(client, start(client, "Still here?")["number"])
    cookies = dict(client.cookies)
    client = TestClient(host(), cookies=cookies)
    session = client.get("/api/session").json()
    assert (session["email"], session["runs_left"]) == ("ada@example.com", 1)
    assert client.get("/api/runs/1").json() == before
    assert client.get("/api/storage").json()["bytes"] > 0
    assert client.get("/api/dashboard").json()["totals"]["completed"] == 1
    assert start(client)["number"] == 2


@needs_database
def test_a_run_waiting_for_approval_can_be_approved_after_an_empty_disk(host):
    client = TestClient(host())
    enter(client)
    follow(client, start(client, require_approval=True)["number"])
    cookies = dict(client.cookies)
    client = TestClient(host(), cookies=cookies)
    assert client.get("/api/runs/1").json()["status"] == "awaiting_approval"
    reply = client.post("/api/runs/1/decision", json={"action": "approve"})
    assert reply.json()["status"] == "completed"
    client = TestClient(host(), cookies=cookies)
    assert client.get("/api/runs/1").json()["status"] == "completed"


@needs_database
def test_a_run_cut_off_by_a_shutdown_can_be_resumed(host):
    client = TestClient(host(mock_step_seconds=0.3))
    enter(client)
    start(client)
    cookies = dict(client.cookies)
    client = TestClient(host(), cookies=cookies)
    assert client.get("/api/runs/1").json()["status"] == "paused"
    assert client.post("/api/runs/1/resume").status_code == 202
    assert follow(client, 1)["status"] == "completed"


@needs_database
def test_deleting_an_account_empties_the_database_too(host, url):
    import psycopg

    client = TestClient(host())
    enter(client)
    follow(client, start(client)["number"])
    assert client.post("/api/account/delete", json={"password": PASSWORD}).status_code == 200
    with psycopg.connect(url) as database:
        for table in ("accounts", "sessions", "resets", "runs", "saved_files"):
            assert database.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


@needs_database
def test_an_email_has_one_account_in_postgres_too(url, tmp_path):
    accounts = Accounts(tmp_path, url)
    first = accounts.create("ada@example.com", PASSWORD)
    with pytest.raises(EmailTaken):
        accounts.create("ADA@example.com", PASSWORD)
    accounts.claim(first)
    assert accounts.check("ada@example.com", PASSWORD).owner is True
    accounts.close()


@needs_database
def test_a_reset_link_works_once_in_postgres_too(url, tmp_path):
    accounts = Accounts(tmp_path, url)
    accounts.create("ada@example.com", PASSWORD)
    _, token = accounts.start_reset("ADA@example.com")
    assert accounts.finish_reset(token, "a different password") is True
    assert accounts.finish_reset(token, "yet another password") is False
    assert accounts.check("ada@example.com", "a different password")
    accounts.close()


def test_the_database_address_is_never_shown():
    settings = Settings(_env_file=None, database_url="postgresql://me:secret@db/x")
    assert "secret" not in repr(settings)
