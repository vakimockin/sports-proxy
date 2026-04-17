from __future__ import annotations

from typing import Any


class ProxyExecutionError(Exception):
    def __init__(self, *, status_code: int, error: Any) -> None:
        super().__init__(str(error))
        self.status_code = status_code
        self.error = error
