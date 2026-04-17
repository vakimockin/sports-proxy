from __future__ import annotations

import json
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Mapping


_SENSITIVE_HEADER_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-api_token",
    "x-auth-token",
    "proxy-authorization",
}

_logger = logging.getLogger("app.audit")
_logger.propagate = False


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return max(minimum, default)
    try:
        return max(minimum, int(raw))
    except ValueError:
        return max(minimum, default)


def _setup_logger() -> None:
    if _logger.handlers:
        return

    level_name = os.getenv("APP_LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    _logger.setLevel(level)

    if _env_bool("LOG_TO_STDOUT", True):
        stdout_handler = logging.StreamHandler()
        stdout_handler.setLevel(level)
        stdout_handler.setFormatter(logging.Formatter("%(message)s"))
        _logger.addHandler(stdout_handler)

    if _env_bool("LOG_TO_FILE", False):
        file_path = Path(os.getenv("LOG_FILE_PATH", "logs/app.log"))
        file_path.parent.mkdir(parents=True, exist_ok=True)

        max_bytes = _env_int("LOG_FILE_MAX_BYTES", 10 * 1024 * 1024, 1)
        backup_count = _env_int("LOG_FILE_BACKUP_COUNT", 5, 1)

        file_handler = RotatingFileHandler(
            filename=file_path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(logging.Formatter("%(message)s"))
        _logger.addHandler(file_handler)

    if not _logger.handlers:
        fallback_handler = logging.StreamHandler()
        fallback_handler.setLevel(level)
        fallback_handler.setFormatter(logging.Formatter("%(message)s"))
        _logger.addHandler(fallback_handler)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_headers(headers: Mapping[str, str]) -> dict[str, str]:
    sanitized: dict[str, str] = {}
    for k, v in headers.items():
        lk = k.lower()
        if lk in _SENSITIVE_HEADER_KEYS or "token" in lk:
            continue
        sanitized[k] = v
    return sanitized


def log_json(event: dict[str, Any]) -> None:
    _setup_logger()
    _logger.info(json.dumps(event, default=str, ensure_ascii=False))


def audit_event(
    *,
    request_id: str,
    operation_type: str,
    validation_outcome: str,
    validation_reasons: list[dict[str, Any]] | list[str],
    provider_name: str | None,
    target_url: str | None,
    upstream_status_code: int | None,
    upstream_latency_ms: float | None,
    final_outcome: str,
    final_status_code: int,
) -> None:
    log_json(
        {
            "event": "audit",
            "requestId": request_id,
            "timestamp": _now_iso(),
            "operationType": operation_type,
            "validation": {
                "outcome": validation_outcome,
                "reasons": validation_reasons,
            },
            "selectedProvider": provider_name,
            "targetUrl": target_url,
            "upstream": {
                "statusCode": upstream_status_code,
                "latencyMs": upstream_latency_ms,
            },
            "final": {
                "outcome": final_outcome,
                "statusCode": final_status_code,
            },
        }
    )


def inbound_http_log(
    *,
    request_id: str,
    method: str,
    path: str,
    headers: Mapping[str, str],
    body_size: int,
    body_preview: str,
) -> None:
    log_json(
        {
            "event": "http_inbound",
            "requestId": request_id,
            "timestamp": _now_iso(),
            "method": method,
            "path": path,
            "headers": sanitize_headers(headers),
            "bodySize": body_size,
            "bodyPreview": body_preview,
        }
    )


def outbound_http_log(
    *,
    request_id: str,
    status_code: int,
    body_size: int,
) -> None:
    log_json(
        {
            "event": "http_outbound",
            "requestId": request_id,
            "timestamp": _now_iso(),
            "statusCode": status_code,
            "bodySize": body_size,
        }
    )
