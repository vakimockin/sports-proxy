from __future__ import annotations

import os
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.schemas import ExecuteRequest, ExecuteResponse
from app.service import get_provider
from app.middleware import record_request_response
from app.services.errors import ProxyExecutionError
from app.services.mapper import execute_operation

app = FastAPI()

app.middleware("http")(record_request_response)


@app.post("/proxy/execute", response_model=ExecuteResponse)
async def proxy_execute(
    request: Request, body: ExecuteRequest
) -> ExecuteResponse | JSONResponse:
    provider = get_provider()
    try:
        return await execute_operation(
            request_id=request.state.request_id,
            operation_type=body.operationType,
            payload=body.payload,
            provider=provider,
        )
    except ProxyExecutionError as e:
        return JSONResponse(status_code=e.status_code, content={"error": e.error})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
