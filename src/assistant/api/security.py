"""Access protection for a single-user local tool.

* Network: the server only listens on this computer (127.0.0.1); `assistant serve` refuses any
  other address. Requests whose Host header is not a local name are refused too, which stops a
  web page in the browser from reaching the API through DNS tricks ("DNS rebinding").
* Token: every /api request needs "Authorization: Bearer <token>", the ASSISTANT_API_TOKEN from
  .env. It is compared in constant time (no timing hints). There are no users or roles.
* CORS headers go only to the pages listed in `cors_origins` (UI M1: the Lumi frontend while it is
  developed), and only pages on this computer can be listed. Scripts on other websites cannot read
  the answers.
* Rate limit: a token bucket per client. Size limit: requests bigger than max_request_kb are refused
  before they are read into memory.
"""

import hmac
import json
import threading
import time

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from assistant.api.errors import ApiError, error_body

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_bearer = HTTPBearer(auto_error=False, description="The ASSISTANT_API_TOKEN from your .env file")


def host_is_local(host_header: str | None) -> bool:
    if not host_header:
        return False
    host = host_header.strip().lower()
    if host.startswith("["):                                   # [::1]:8765
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host in LOCAL_HOSTS


def require_token(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    expected = request.app.state.api_token
    sent = credentials.credentials if credentials and credentials.scheme.lower() == "bearer" else ""
    if not sent or not hmac.compare_digest(sent.encode(), expected.encode()):
        raise ApiError(401, "unauthorized", "missing or wrong API token (Authorization: Bearer <token>)",
                       headers={"WWW-Authenticate": "Bearer"})


class RateLimiter:
    """Token bucket: up to `per_minute` requests in a burst, refilled at per_minute/60 per second."""

    def __init__(self, per_minute):
        self._per_minute = per_minute                          # a function, so the setting can change live
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def check(self, client: str) -> float:
        """0 if allowed, otherwise how many seconds to wait."""
        capacity = float(self._per_minute())
        rate = capacity / 60.0
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(client, (capacity, now))
            tokens = min(capacity, tokens + (now - last) * rate)
            if tokens >= 1:
                self._buckets[client] = (tokens - 1, now)
                return 0.0
            self._buckets[client] = (tokens, now)
            return (1 - tokens) / rate


class BodySizeLimit:
    """Refuse request bodies over the limit with 413, without reading them into memory first."""

    def __init__(self, app, limit_bytes):
        self.app = app
        self.limit_bytes = limit_bytes                         # a function (live setting)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.limit_bytes()
        headers = dict(scope.get("headers") or [])
        declared = headers.get(b"content-length")
        if declared is not None:
            if declared.isdigit() and int(declared) > limit:
                return await self._refuse(scope, send, limit)
            return await self.app(scope, receive, send)       # the server enforces the declared length
        # No length given (sent in chunks): read it here, at most `limit` bytes, then pass it on.
        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return await self.app(scope, receive, send)   # the client went away
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > limit:
                return await self._refuse(scope, send, limit)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _refuse(scope, send, limit):
        request_id = scope.get("state", {}).get("request_id")
        body = json.dumps(error_body("payload_too_large", f"request body is larger than {limit // 1024} KB",
                                     request_id, {"limit_bytes": limit})).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def raise_if_rate_limited(limiter: RateLimiter, client: str) -> None:
    wait = limiter.check(client)
    if wait:
        seconds = max(1, int(wait + 0.999))
        raise ApiError(429, "rate_limited", f"too many requests; try again in {seconds} s",
                       headers={"Retry-After": str(seconds)}, retry_after_seconds=seconds)
