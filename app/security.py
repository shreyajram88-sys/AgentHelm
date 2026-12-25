"""The access key that protects every task route."""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import Settings, get_settings

MISSING_KEY = (
    "Live mode needs an access key, because its API can spend your model allowance. "
    "Set AGENTHELM_ACCESS_KEY to at least 16 random characters."
)
_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_access_key(
    settings: Annotated[Settings, Depends(get_settings)],
    given: Annotated[str | None, Security(_header)] = None,
) -> None:
    """Refuse a request without the key; only mock mode may run without one."""
    if settings.access_key is None:
        if settings.mock_mode:
            return
        raise HTTPException(status_code=503, detail=MISSING_KEY)
    expected = settings.access_key.get_secret_value()
    # Compared as bytes in constant time, so timing does not reveal how much was right.
    if not given or not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="A valid X-API-Key header is required.")
