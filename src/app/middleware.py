import os
import uuid

from collections.abc import Awaitable, Callable
from fastapi import Request
from fastapi.responses import Response
from app.services.audit import inbound_http_log, outbound_http_log

_LOG_BODY_PREVIEW_CHARS = int(os.getenv("LOG_BODY_PREVIEW_CHARS", "200"))


async def record_request_response(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    request.state.request_id = request_id

    body = await request.body()
    body_preview = body[:_LOG_BODY_PREVIEW_CHARS].decode("utf-8", errors="replace")
    inbound_http_log(
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        headers=request.headers,
        body_size=len(body),
        body_preview=body_preview,
    )

    response = await call_next(request)
    outbound_body = getattr(response, "body", b"") or b""
    outbound_http_log(
        request_id=request_id,
        status_code=response.status_code,
        body_size=len(outbound_body),
    )

    return response