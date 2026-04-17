from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


OperationType = Literal["ListLeagues", "GetLeagueMatches", "GetTeam", "GetMatch"]


class ExecuteRequest(BaseModel):
    operationType: str
    payload: dict[str, Any]


class ExecuteResponse(BaseModel):
    operationType: str
    provider: str
    data: dict[str, Any]


class ListLeaguesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetLeagueMatchesPayload(BaseModel):
    leagueShortcut: str = Field(min_length=1)
    season: int = Field(ge=1900)


class GetTeamPayload(BaseModel):
    teamId: int = Field(gt=0)


class GetMatchPayload(BaseModel):
    matchId: int = Field(gt=0)
