"""Local estimate of a provider's tokens-per-minute allowance."""

import time
from collections.abc import Callable

# Charged for the reply when the provider reports no usage, as with rejected replies.
ASSUMED_REPLY_TOKENS = 1000


class TokenBudget:
    """Tracks an allowance that refills evenly, so requests that would be refused can wait.

    An estimate only: other programs may share the limit, so refusals must still be handled.
    """

    def __init__(self, tokens_per_minute: int, clock: Callable[[], float] = time.monotonic):
        self.limit = tokens_per_minute
        self.per_second = tokens_per_minute / 60
        self._clock = clock
        self._left = float(tokens_per_minute)
        self._updated = clock()

    def _refill(self) -> None:
        now = self._clock()
        self._left = min(self.limit, self._left + (now - self._updated) * self.per_second)
        self._updated = now

    def wait_for(self, tokens: float) -> float:
        """Return the seconds until ``tokens`` should be available."""
        self._refill()
        return max(0.0, (min(tokens, self.limit) - self._left) / self.per_second)

    def spend(self, tokens: float) -> None:
        self._refill()
        self._left -= tokens

    def refused(self, tokens: float, wait_seconds: float) -> None:
        """Correct the estimate after the provider said how long ``tokens`` must wait."""
        self._refill()
        self._left = min(self._left, tokens - wait_seconds * self.per_second)
