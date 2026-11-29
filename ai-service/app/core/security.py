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


def require_service_token(request: Request, x_internal_token: str | None = Header(default=None)) -> None:
    configured = request.app.state.settings.service_token
    expected = configured.get_secret_value() if configured else ""
    if len(expected) < MIN_TOKEN_LENGTH or not x_internal_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authorised")
    if not hmac.compare_digest(x_internal_token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authorised")
