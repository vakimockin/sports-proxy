from __future__ import annotations

import asyncio
import json
import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Optional

from app.client import HttpResponse, HttpxHttpClient


@dataclass(frozen=True)
class ProviderResult:
    data: Any
    status_code: int
    url: str
    latency_ms: float


class UpstreamAPIError(Exception):
    def __init__(
        self,
        *,
        message: str = "Upstream API failed",
        status_code: int = 0,
        url: str = "",
        latency_ms: float = 0.0,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.url = url
        self.latency_ms = latency_ms


class SportsProvider(ABC):
    """Provider-agnostic interface for sports data operations."""

    @abstractmethod
    async def list_leagues(self) -> ProviderResult:
        raise NotImplementedError

    @abstractmethod
    async def get_league_matches(
        self, league_shortcut: str, season: int
    ) -> ProviderResult:
        raise NotImplementedError

    @abstractmethod
    async def get_team(self, team_id: int) -> ProviderResult:
        raise NotImplementedError

    @abstractmethod
    async def get_match(self, match_id: int) -> ProviderResult:
        raise NotImplementedError


class SlidingWindowRateLimiter:
    """Simple per-process rate limiter using a sliding time window."""

    def __init__(self, *, max_calls: int, window_seconds: float) -> None:
        self._max_calls = max_calls
        self._window_seconds = window_seconds
        self._lock = asyncio.Lock()
        self._timestamps: list[float] = []

    async def acquire(self) -> None:
        if self._max_calls <= 0:
            return

        while True:
            async with self._lock:
                now = time.monotonic()
                window_start = now - self._window_seconds
                self._timestamps = [t for t in self._timestamps if t >= window_start]

                if len(self._timestamps) < self._max_calls:
                    self._timestamps.append(now)
                    return

                oldest = min(self._timestamps) if self._timestamps else now
                sleep_s = max(0.0, (oldest + self._window_seconds) - now)

            # Sleep outside the lock.
            await asyncio.sleep(sleep_s)


class BaseAdapter:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._rate_limiter = self._build_rate_limiter()

    def _build_url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    async def request_raw(
        self, *, method: str, path: str
    ) -> tuple[HttpResponse, str, float]:
        url = self._build_url(path)
        async with HttpxHttpClient() as client:
            start = time.monotonic()
            response = await client.request(
                method=method,
                url=url,
                raise_for_status=False,
            )
            latency_ms = (time.monotonic() - start) * 1000.0

        return response, url, latency_ms

    def _rate_limit_max_per_second(self) -> int:
        return 0

    def _rate_limit_max_per_minute(self) -> int:
        return 0

    def _backoff_max_attempts(self) -> int:
        return 1

    def _backoff_base_delay_ms(self) -> int:
        return 0

    def _backoff_max_delay_ms(self) -> int:
        return 0

    def _backoff_jitter_fraction(self) -> float:
        return 0.0

    def _build_rate_limiter(self) -> Optional[SlidingWindowRateLimiter]:
        # Prefer max-per-second if configured; otherwise fallback to max-per-minute.
        max_per_second = max(0, self._rate_limit_max_per_second())
        if max_per_second > 0:
            return SlidingWindowRateLimiter(
                max_calls=max_per_second,
                window_seconds=1.0,
            )

        max_per_minute = max(0, self._rate_limit_max_per_minute())
        if max_per_minute > 0:
            return SlidingWindowRateLimiter(
                max_calls=max_per_minute,
                window_seconds=60.0,
            )
        return None

    def _should_retry_status(self, status_code: int) -> bool:
        if status_code == 429:
            return True
        return 500 <= status_code <= 599

    def _backoff_delay_s(self, attempt: int) -> float:
        # attempt is 1-based.
        exp = 2 ** (attempt - 1)
        delay_ms = min(
            max(0, self._backoff_max_delay_ms()),
            max(0, self._backoff_base_delay_ms()) * exp,
        )
        jitter = (
            delay_ms
            * max(0.0, self._backoff_jitter_fraction())
            * random.random()
        )
        return max(0.0, (delay_ms + jitter) / 1000.0)

    async def _call_upstream_json(self, *, method: str, path: str) -> ProviderResult:
        last_status_code = 0
        total_latency_ms = 0.0
        url = self._build_url(path)
        max_attempts = max(1, self._backoff_max_attempts())

        for attempt in range(1, max_attempts + 1):
            try:
                if self._rate_limiter is not None:
                    await self._rate_limiter.acquire()

                raw, _, latency_ms = await self.request_raw(method=method, path=path)
                last_status_code = raw.status_code
                total_latency_ms += latency_ms

                if 200 <= raw.status_code <= 299:
                    if not raw.body:
                        raise UpstreamAPIError(
                            status_code=raw.status_code,
                            url=url,
                            latency_ms=total_latency_ms,
                        )
                    try:
                        data: Any = json.loads(raw.body.decode("utf-8"))
                    except Exception as e:
                        raise UpstreamAPIError(
                            message="Upstream API failed",
                            status_code=raw.status_code,
                            url=url,
                            latency_ms=total_latency_ms,
                        ) from e
                    return ProviderResult(
                        data=data,
                        status_code=raw.status_code,
                        url=url,
                        latency_ms=total_latency_ms,
                    )

                # Non-2xx
                if self._should_retry_status(raw.status_code) and attempt < max_attempts:
                    await asyncio.sleep(self._backoff_delay_s(attempt))
                    continue

                raise UpstreamAPIError(
                    status_code=raw.status_code,
                    url=url,
                    latency_ms=total_latency_ms,
                )

            except UpstreamAPIError:
                if attempt >= max_attempts:
                    raise
                if self._should_retry_status(last_status_code):
                    await asyncio.sleep(self._backoff_delay_s(attempt))
                    continue
                raise
            except Exception as e:
                if attempt < max_attempts:
                    await asyncio.sleep(self._backoff_delay_s(attempt))
                    continue
                raise UpstreamAPIError(
                    message="Upstream API failed",
                    status_code=last_status_code,
                    url=url,
                    latency_ms=total_latency_ms,
                ) from e

        raise UpstreamAPIError(
            status_code=last_status_code, url=url, latency_ms=total_latency_ms
        )
