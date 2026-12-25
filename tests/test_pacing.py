"""Requests that would exceed the per-minute token limit are held back, not sent and refused."""

import math

import httpx
import openai
import pytest

from app.config import Settings
from llm.factory import create_llm_provider
from llm.pacing import TokenBudget
from tests.test_llm import provider_for

LIMIT = 8000
# (prompt tokens, reply tokens, rejected for its format) for each request of a real run on
# 2026-12-25, in order. Reply sizes of the rejected ones were not recorded and are assumed.
LIVE_RUN = [
    (661, 558, False),
    (2176, 838, False),
    (2887, 158, False),
    (2908, 800, True),
    (2908, 772, False),
    (2916, 800, True),
    (2916, 789, False),
    (2896, 161, False),
    (2847, 945, False),
    (2971, 164, False),
]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class LimitedServer:
    """Refuses a prompt that does not fit in what is left, refilling evenly over a minute."""

    def __init__(self, clock, requests):
        self.clock, self.requests = clock, list(requests)
        self.left, self.updated, self.refused = LIMIT, clock.now, 0

    def invoke(self, messages):
        prompt, reply, rejected = self.requests[0]
        rate = LIMIT / 60
        self.left = min(LIMIT, self.left + (self.clock.now - self.updated) * rate)
        self.updated = self.clock.now
        request = httpx.Request("POST", "https://provider.invalid")
        if prompt > self.left:
            self.refused += 1
            wait = str(math.ceil((prompt - self.left) / rate))
            response = httpx.Response(429, headers={"retry-after": wait}, request=request)
            raise openai.RateLimitError("limit", response=response, body=None)
        self.requests.pop(0)
        self.left -= prompt + reply
        self.clock.now += 1.5
        if rejected:
            raise openai.BadRequestError(
                "bad",
                response=httpx.Response(400, request=request),
                body={"error": {"code": "json_validate_failed"}},
            )
        return type(
            "Reply",
            (),
            {
                "content": "ok",
                "usage_metadata": {
                    "input_tokens": prompt,
                    "output_tokens": reply,
                    "total_tokens": prompt + reply,
                },
            },
        )()


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr("llm.providers.langchain_compatible.time.sleep", fake.sleep)
    return fake


def replay(clock, *, paced, max_wait=90, requests=LIVE_RUN):
    server = LimitedServer(clock, requests)
    provider = provider_for(server, retries=2)
    provider.rate_limit_max_wait_seconds = max_wait
    provider.budget = TokenBudget(LIMIT, clock) if paced else None
    results = []
    while server.requests:
        messages = [("human", "x" * 4 * server.requests[0][0])]
        results.append(provider.generate(messages, agent_name="writing"))
    return server, results


def test_replaying_the_live_run_unpaced_reproduces_its_refusals(clock):
    assert replay(clock, paced=False)[0].refused >= 6


def test_replaying_the_live_run_paced_has_no_refusals_and_is_not_much_slower(clock):
    replay(clock, paced=False)
    unpaced_seconds = clock.now - 1000
    clock.now = 1000.0
    server, results = replay(clock, paced=True)
    assert server.refused == 0
    assert clock.now - 1000 <= unpaced_seconds + 20
    assert sum(result.metadata.rate_limit_wait_seconds for result in results) > 0


def test_nothing_waits_while_there_is_room(clock):
    _, [result] = replay(clock, paced=True, requests=[(3000, 500, False)])
    assert result.metadata.rate_limit_wait_seconds == 0


def test_pacing_never_waits_beyond_the_cap(clock):
    server = LimitedServer(clock, [(3000, 500, False)])
    provider = provider_for(server, retries=2)
    provider.rate_limit_max_wait_seconds = 5
    provider.budget = TokenBudget(LIMIT, clock)
    provider.budget.spend(LIMIT)  # Would need about 22 seconds; the server has room after all.
    result = provider.generate([("human", "x" * 12_000)], agent_name="writing")
    assert result.metadata.rate_limit_wait_seconds == 0
    assert clock.now < 1005


def test_budget_refills_evenly_and_never_above_the_limit():
    clock = Clock()
    budget = TokenBudget(6000, clock)
    budget.spend(6000)
    assert budget.wait_for(1000) == pytest.approx(10)
    clock.now += 10
    assert budget.wait_for(1000) == 0
    clock.now += 600
    budget.spend(6000)
    assert budget.wait_for(100) == pytest.approx(1)


def test_budget_learns_from_a_refusal():
    clock = Clock()
    budget = TokenBudget(6000, clock)
    budget.refused(1000, 20)  # Something else used the limit: 1,000 tokens only after 20 s.
    assert budget.wait_for(1000) == pytest.approx(20)


def test_a_prompt_larger_than_the_limit_waits_at_most_a_full_refill():
    clock = Clock()
    budget = TokenBudget(6000, clock)
    budget.spend(6000)
    assert budget.wait_for(50_000) == pytest.approx(60)


@pytest.mark.parametrize(("limit", "paced"), [(8000, True), (0, False)])
def test_groq_limit_is_configurable(limit, paced):
    settings = Settings(
        _env_file=None,
        mock_mode=False,
        groq_api_key="test-only",
        groq_model="test-model",
        groq_tokens_per_minute=limit,
    )
    assert (create_llm_provider(settings).budget is not None) is paced
