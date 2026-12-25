"""What protects a public server: visitor limits, a size limit and serving only the page."""

import json

import pytest
from fastapi.testclient import TestClient

from api.demo import CORRECT
from app.config import Settings
from app.limits import MAX_BODY_BYTES, VisitorLimit
from app.main import create_app


def settings(**values):
    return Settings(_env_file=None, **values)


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.limits.monotonic", lambda: now[0])
    return now


def visitor(app, address="203.0.113.1"):
    return TestClient(app, client=(address, 50000))


def post(client, **options):
    return client.post("/demo/run", json={"draft": CORRECT, **options})


def test_a_visitor_is_stopped_then_let_back_in(clock):
    client = visitor(create_app(settings(demo_runs_per_minute=2)))
    assert [post(client).status_code for _ in range(3)] == [200, 200, 429]
    clock[0] += 45
    refused = post(client)
    assert refused.headers["retry-after"] == "15"
    assert "15 seconds" in refused.json()["detail"]
    clock[0] += 16
    assert post(client).status_code == 200


def test_one_visitor_does_not_block_another():
    app = create_app(settings(demo_runs_per_minute=1))
    assert post(visitor(app)).status_code == 200
    assert post(visitor(app)).status_code == 429
    assert post(visitor(app, "203.0.113.2")).status_code == 200


def test_all_visitors_together_are_limited():
    app = create_app(settings(demo_runs_per_minute=5, demo_runs_per_minute_total=2))
    replies = [post(visitor(app, f"203.0.113.{n}")).status_code for n in range(3)]
    assert replies == [200, 200, 429]


def test_a_visitor_cannot_choose_their_own_address():
    client = visitor(create_app(settings(demo_runs_per_minute=1)))
    replies = [
        client.post(
            "/demo/run", json={"draft": CORRECT}, headers={"X-Forwarded-For": f"10.0.0.{n}"}
        )
        for n in range(2)
    ]
    assert [reply.status_code for reply in replies] == [200, 429]


def test_an_ipv6_visitor_cannot_rotate_through_their_network(clock):
    limit = VisitorLimit(1, 10)
    assert limit.wait("2001:db8::1") == 0
    assert limit.wait("2001:db8::ffff") > 0
    assert limit.wait("2001:db8:1::1") == 0


def test_an_ipv4_address_written_as_ipv6_is_the_same_visitor(clock):
    limit = VisitorLimit(1, 10)
    assert limit.wait("::ffff:203.0.113.1") == 0
    assert limit.wait("203.0.113.1") > 0
    assert limit.wait("::ffff:203.0.113.2") == 0


def test_refused_runs_do_not_count_or_use_memory(clock):
    limit = VisitorLimit(1, 3)
    for number in range(1000):
        limit.wait(f"10.0.{number // 256}.{number % 256}")
    assert len(limit.accepted) == 3


def test_zero_turns_the_limits_off(clock):
    limit = VisitorLimit(0, 0)
    assert all(limit.wait("x") == 0 for _ in range(500))
    assert not limit.accepted


def test_looking_at_the_page_is_not_limited():
    client = visitor(create_app(settings(demo_runs_per_minute=1)))
    assert {
        client.get(url).status_code for url in ("/try", "/demo", "/health") for _ in range(5)
    } == {200}


def test_large_requests_are_refused_before_they_are_read():
    client = visitor(create_app(settings()))
    reply = client.post("/demo/run", content=b"x" * (MAX_BODY_BYTES + 1))
    assert reply.status_code == 413
    assert "too large" in reply.json()["detail"]
    streamed = client.post("/demo/run", content=iter([b"{}"]))  # Sent without a length.
    assert streamed.status_code == 411


def test_the_longest_allowed_task_fits():
    body = json.dumps({"task": "\U0001f600" * 20_000}).encode()
    assert len(body) <= MAX_BODY_BYTES


def test_page_only_serves_nothing_but_the_page():
    client = visitor(create_app(settings(page_only=True)))
    assert post(client).status_code == 200
    assert client.get("/").status_code == client.get("/health").status_code == 200
    for method, url in [
        ("POST", "/tasks"),
        ("GET", "/tasks/running"),
        ("GET", "/docs"),
        ("GET", "/redoc"),
        ("GET", "/openapi.json"),
    ]:
        assert client.request(method, url, json={"task": "x"}).status_code == 404


def test_the_api_is_still_served_by_default():
    assert visitor(create_app(settings())).get("/tasks/running").status_code == 200
