from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from app.providers.base import BaseAdapter, ProviderResult, SportsProvider


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class OpenLigaConfig:
    # Rate limiting
    max_per_second: int
    max_per_minute: int
    # Retries / backoff
    max_attempts: int
    base_delay_ms: int
    max_delay_ms: int
    jitter_fraction: float
    team_matches_week_count_past: int
    team_matches_week_count_future: int

    @staticmethod
    def from_env() -> "OpenLigaConfig":
        return OpenLigaConfig(
            max_per_second=max(0, _env_int("OPENLIGA_RATE_MAX_PER_SECOND", 5)),
            max_per_minute=max(0, _env_int("OPENLIGA_RATE_MAX_PER_MINUTE", 0)),
            max_attempts=max(1, _env_int("OPENLIGA_BACKOFF_MAX_ATTEMPTS", 4)),
            base_delay_ms=max(0, _env_int("OPENLIGA_BACKOFF_BASE_DELAY_MS", 200)),
            max_delay_ms=max(0, _env_int("OPENLIGA_BACKOFF_MAX_DELAY_MS", 2000)),
            jitter_fraction=float(os.getenv("OPENLIGA_BACKOFF_JITTER_FRACTION", "0.2")),
            team_matches_week_count_past=max(
                0, _env_int("OPENLIGA_TEAM_MATCHES_PAST_WEEKS", 5)
            ),
            team_matches_week_count_future=max(
                0, _env_int("OPENLIGA_TEAM_MATCHES_FUTURE_WEEKS", 0)
            ),
        )


class OpenLeagueAdapter(BaseAdapter, SportsProvider):
    def __init__(self) -> None:
        self._config = OpenLigaConfig.from_env()
        super().__init__(base_url="https://www.openligadb.de")

    def _rate_limit_max_per_second(self) -> int:
        return self._config.max_per_second

    def _rate_limit_max_per_minute(self) -> int:
        return self._config.max_per_minute

    def _backoff_max_attempts(self) -> int:
        return self._config.max_attempts

    def _backoff_base_delay_ms(self) -> int:
        return self._config.base_delay_ms

    def _backoff_max_delay_ms(self) -> int:
        return self._config.max_delay_ms

    def _backoff_jitter_fraction(self) -> float:
        return self._config.jitter_fraction

    async def list_leagues(self) -> ProviderResult:
        return await self._call_upstream_json(
            method="GET", path="/api/getavailableleagues"
        )

    async def get_league_matches(
        self, league_shortcut: str, season: int
    ) -> ProviderResult:
        path = f"/api/getmatchdata/{league_shortcut}/{season}"
        return await self._call_upstream_json(method="GET", path=path)

    async def get_team(self, team_id: int) -> ProviderResult:
        path = f"/api/getmatchesbyteamid/{team_id}/{self._config.team_matches_week_count_past}/{self._config.team_matches_week_count_future}"
        matches_result = await self._call_upstream_json(method="GET", path=path)

        team: dict[str, Any] = {
            "teamId": team_id,
            "teamName": None,
            "shortName": None,
            "teamIconUrl": None,
            "_teamNotFound": True,
        }

        matches = matches_result.data
        if isinstance(matches, list):
            for match in matches:
                if not isinstance(match, dict):
                    continue
                team1 = match.get("team1") or {}
                if isinstance(team1, dict) and team1.get("teamId") == team_id:
                    team = team1
                    team["_teamNotFound"] = False
                    break
                team2 = match.get("team2") or {}
                if isinstance(team2, dict) and team2.get("teamId") == team_id:
                    team = team2
                    team["_teamNotFound"] = False
                    break

        return ProviderResult(
            data=team,
            status_code=matches_result.status_code,
            url=matches_result.url,
            latency_ms=matches_result.latency_ms,
        )

    async def get_match(self, match_id: int) -> ProviderResult:
        path = f"/api/getmatchdata/{match_id}"
        return await self._call_upstream_json(method="GET", path=path)
