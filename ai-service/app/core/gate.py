"""Turns requests away before their body is read.

The routes check the token too. This runs first so that a caller without it cannot make
the service read or parse anything, and so that no request can be arbitrarily large.
"""

from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .security import HEADER, token_matches

# 300 articles at their longest stay well under this
MAX_BODY_BYTES = 10 * 1024 * 1024


class _TooLarge(Exception):
    pass


class Gate:
    def __init__(self, app: ASGIApp, *, expected: str, max_bytes: int = MAX_BODY_BYTES):
        self.app, self.expected, self.max_bytes = app, expected, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v for k, v in scope["headers"]}

        async def refuse(code: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, status_code=code)(scope, receive, send)

        if scope["path"].startswith("/ai") and not token_matches(headers.get(HEADER.lower()), self.expected):
            return await refuse(401, "Not authorised")
        declared = headers.get("content-length", b"0")
        if not declared.isdigit() or int(declared) > self.max_bytes:
            return await refuse(413, "Request too large")

        read, too_large = 0, False

        async def counted() -> Message:  # for requests that declare no length
            nonlocal read, too_large
            message = await receive()
            read += len(message.get("body", b""))
            if read > self.max_bytes:
                too_large = True
                raise _TooLarge
            return message

        async def unless_refused(message: Message) -> None:
            if not too_large:  # the framework may answer the interrupted read itself: drop that
                await send(message)

        try:
            await self.app(scope, counted, unless_refused)
        except _TooLarge:
            pass
        if too_large:
            await refuse(413, "Request too large")
