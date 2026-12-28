import secrets
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request

from claims_triage.config import Settings


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by client IP."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, client_key: str) -> None:
        if self.max_requests <= 0 or self.window_seconds <= 0:
            return
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._hits[client_key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(self.window_seconds)},
            )
        bucket.append(now)


def _check_secret(
    expected: str,
    x_api_key: str | None,
    authorization: str | None,
) -> None:
    if not expected:
        return

    provided = x_api_key
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()

    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


def verify_api_key(
    settings: Settings,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    expected = settings.api_key.get_secret_value().strip() if settings.api_key else ""
    _check_secret(expected, x_api_key=x_api_key, authorization=authorization)


def verify_reviewer_key(
    settings: Settings,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Authenticate reviewer endpoints using reviewer_api_key, falling back to api_key."""
    reviewer_secret = (
        settings.reviewer_api_key.get_secret_value().strip()
        if settings.reviewer_api_key
        else ""
    )
    fallback_secret = settings.api_key.get_secret_value().strip() if settings.api_key else ""
    _check_secret(
        reviewer_secret or fallback_secret,
        x_api_key=x_api_key,
        authorization=authorization,
    )


def check_rate_limit(request: Request, limiter: SlidingWindowRateLimiter) -> None:
    client_host = request.client.host if request.client else "unknown"
    limiter.check(client_host)
