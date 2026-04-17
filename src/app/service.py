from __future__ import annotations

import os
from functools import lru_cache

from app.providers.base import SportsProvider
from app.providers.openleague_adapter import OpenLeagueAdapter


@lru_cache(maxsize=1)
def get_provider() -> SportsProvider:
    provider_name = os.getenv("SPORTS_PROVIDER", "openliga").strip().lower()

    if provider_name == "openliga":
        return OpenLeagueAdapter()

    raise ValueError(f"Unsupported SPORTS_PROVIDER: {provider_name}")
