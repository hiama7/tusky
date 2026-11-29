"""Service-to-service authentication.

Only the website's backend calls this service. It sends a shared token; user logins and
purchases are checked there, never here. With no token (or a short one) configured,
every protected request is refused.
"""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request, status

MIN_TOKEN_LENGTH = 32
HEADER = "X-Internal-Token"


def token_matches(given: str | bytes | None, expected: str) -> bool:
    """False when no long enough token is configured, whatever was sent."""
    if len(expected) < MIN_TOKEN_LENGTH or not given:
        return False
    return hmac.compare_digest(given if isinstance(given, bytes) else given.encode(), expected.encode())


def require_service_token(request: Request, x_internal_token: str | None = Header(default=None)) -> None:
    configured = request.app.state.settings.service_token
    expected = configured.get_secret_value() if configured else ""
    if not token_matches(x_internal_token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authorised")
