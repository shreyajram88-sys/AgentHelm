"""Small helpers for bounded reviewer-driven retries."""


def retries_exhausted(retry_count: int, max_retries: int) -> bool:
    return retry_count >= max_retries
