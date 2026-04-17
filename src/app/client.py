from dataclasses import dataclass
from types import TracebackType
from typing import Self

import httpx


# Exclusive upper bound for HTTP response status classes (4xx / 5xx ranges).
_HTTP_STATUS_CEILING = 600


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    # Ordered (name, value) pairs.
    headers: tuple[tuple[str, str], ...]
    body: bytes


class HttpxHttpClient:
    """Provider-agnostic async HTTP client using httpx.

    A single :class:`httpx.AsyncClient` is created for the lifetime of this
    object so TCP/TLS connections can be reused across requests. Call
    :meth:`aclose` (or use ``async with``) when the client is no longer needed.
    """

    def __init__(
        self,
        *,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            transport=transport,
            follow_redirects=True,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def request(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
        raise_for_status: bool = True,
    ) -> HttpResponse:
        try:
            response = await self._client.request(
                method,
                url,
                headers=headers,
                content=content,
            )
        except httpx.TimeoutException as e:
            raise Exception(str(e)) from e
        except httpx.RequestError as e:
            raise Exception(str(e)) from e

        hdrs = tuple(response.headers.multi_items())
        body = response.content
        raw = HttpResponse(
            status_code=response.status_code,
            headers=hdrs,
            body=body,
        )
        if response.is_success or not raise_for_status:
            return raw

        detail = body[:512].decode("utf-8", errors="replace") if body else ""
        msg = (
            f"HTTP {response.status_code}: {detail}"
            if detail
            else f"HTTP {response.status_code}"
        )
        err = Exception(msg)
        raise err
