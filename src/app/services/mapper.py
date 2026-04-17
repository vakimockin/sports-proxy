from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.providers.base import SportsProvider, UpstreamAPIError
from app.services.audit import audit_event
from app.services.errors import ProxyExecutionError
from app.schemas import (
    GetLeagueMatchesPayload,
    GetMatchPayload,
    GetTeamPayload,
    ListLeaguesPayload,
)


def _normalize_list_leagues(raw: list[dict[str, Any]]) -> dict[str, Any]:
    leagues = [
        {
            "leagueId": item.get("leagueId"),
            "leagueName": item.get("leagueName"),
            "leagueShortcut": item.get("leagueShortcut"),
            "sport": item.get("sport"),
        }
        for item in raw
    ]
    return {"leagues": leagues}


def _normalize_league_matches(raw: list[dict[str, Any]]) -> dict[str, Any]:
    matches = [
        {
            "matchId": match.get("matchID"),
            "leagueId": match.get("leagueId"),
            "leagueSeason": match.get("leagueSeason"),
            "matchDateTime": match.get("matchDateTime"),
            "team1": {
                "teamId": (match.get("team1") or {}).get("teamId"),
                "teamName": (match.get("team1") or {}).get("teamName"),
            },
            "team2": {
                "teamId": (match.get("team2") or {}).get("teamId"),
                "teamName": (match.get("team2") or {}).get("teamName"),
            },
            "matchIsFinished": match.get("matchIsFinished"),
        }
        for match in raw
    ]
    return {"matches": matches}


def _normalize_team(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "team": {
            "teamId": raw.get("teamId"),
            "teamName": raw.get("teamName"),
            "shortName": raw.get("shortName"),
            "teamIconUrl": raw.get("teamIconUrl"),
        }
    }


def _normalize_match(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "match": {
            "matchId": raw.get("matchID"),
            "leagueId": raw.get("leagueId"),
            "leagueSeason": raw.get("leagueSeason"),
            "matchDateTime": raw.get("matchDateTime"),
            "team1": {
                "teamId": (raw.get("team1") or {}).get("teamId"),
                "teamName": (raw.get("team1") or {}).get("teamName"),
            },
            "team2": {
                "teamId": (raw.get("team2") or {}).get("teamId"),
                "teamName": (raw.get("team2") or {}).get("teamName"),
            },
            "matchIsFinished": raw.get("matchIsFinished"),
        }
    }


async def execute_operation(
    *,
    request_id: str,
    operation_type: str,
    payload: dict[str, Any],
    provider: SportsProvider,
) -> dict[str, Any]:
    operation_type = (operation_type or "").strip()
    provider_name = provider.__class__.__name__

    allowed_ops = {"ListLeagues", "GetLeagueMatches", "GetTeam", "GetMatch"}
    if operation_type not in allowed_ops:
        audit_event(
            request_id=request_id,
            operation_type=operation_type,
            validation_outcome="fail",
            validation_reasons=[
                {
                    "code": "UNKNOWN_OPERATION",
                    "message": "Unknown operationType",
                    "operationType": operation_type,
                }
            ],
            provider_name=provider_name,
            target_url=None,
            upstream_status_code=None,
            upstream_latency_ms=None,
            final_outcome="error",
            final_status_code=400,
        )
        raise ProxyExecutionError(
            status_code=400,
            error={
                "code": "UNKNOWN_OPERATION",
                "message": "Unknown operationType",
                "operationType": operation_type,
            },
        )

    # Validate payload for the requested operation.
    try:
        if operation_type == "ListLeagues":
            ListLeaguesPayload.model_validate(payload)
        elif operation_type == "GetLeagueMatches":
            parsed = GetLeagueMatchesPayload.model_validate(payload)
            payload = {"leagueShortcut": parsed.leagueShortcut, "season": parsed.season}
        elif operation_type == "GetTeam":
            parsed = GetTeamPayload.model_validate(payload)
            payload = {"teamId": parsed.teamId}
        else:  # GetMatch
            parsed = GetMatchPayload.model_validate(payload)
            payload = {"matchId": parsed.matchId}

    except ValidationError as e:
        reasons = []
        for item in e.errors():
            # Example: {'loc': ('payload', 'teamId'), 'msg': '...', 'type': '...'}
            loc = ".".join(str(x) for x in item.get("loc", []))
            reasons.append({"field": loc or "payload", "message": item.get("msg")})

        audit_event(
            request_id=request_id,
            operation_type=operation_type,
            validation_outcome="fail",
            validation_reasons=reasons,
            provider_name=provider_name,
            target_url=None,
            upstream_status_code=None,
            upstream_latency_ms=None,
            final_outcome="error",
            final_status_code=400,
        )
        raise ProxyExecutionError(
            status_code=400,
            error={
                "code": "INVALID_PAYLOAD",
                "message": "Payload validation failed",
                "details": reasons,
            },
        )

    # Invoke provider adapter + normalize response.
    try:
        if operation_type == "ListLeagues":
            provider_result = await provider.list_leagues()
            normalized = _normalize_list_leagues(provider_result.data)
        elif operation_type == "GetLeagueMatches":
            provider_result = await provider.get_league_matches(
                payload["leagueShortcut"], payload["season"]
            )
            normalized = _normalize_league_matches(provider_result.data)
        elif operation_type == "GetTeam":
            provider_result = await provider.get_team(payload["teamId"])
            if (
                isinstance(provider_result.data, dict)
                and provider_result.data.get("_teamNotFound") is True
            ):
                audit_event(
                    request_id=request_id,
                    operation_type=operation_type,
                    validation_outcome="pass",
                    validation_reasons=[],
                    provider_name=provider_name,
                    target_url=provider_result.url,
                    upstream_status_code=provider_result.status_code,
                    upstream_latency_ms=provider_result.latency_ms,
                    final_outcome="error",
                    final_status_code=404,
                )
                raise ProxyExecutionError(
                    status_code=404,
                    error={"code": "TEAM_NOT_FOUND", "message": "Team not found"},
                )
            normalized = _normalize_team(provider_result.data)
        else:  # GetMatch
            provider_result = await provider.get_match(payload["matchId"])
            normalized = _normalize_match(provider_result.data)

        audit_event(
            request_id=request_id,
            operation_type=operation_type,
            validation_outcome="pass",
            validation_reasons=[],
            provider_name=provider_name,
            target_url=provider_result.url,
            upstream_status_code=provider_result.status_code,
            upstream_latency_ms=provider_result.latency_ms,
            final_outcome="success",
            final_status_code=200,
        )
        return {
            "operationType": operation_type,
            "provider": provider_name,
            "data": normalized,
        }
    except UpstreamAPIError as e:
        audit_event(
            request_id=request_id,
            operation_type=operation_type,
            validation_outcome="pass",
            validation_reasons=[],
            provider_name=provider_name,
            target_url=e.url or None,
            upstream_status_code=e.status_code or None,
            upstream_latency_ms=e.latency_ms,
            final_outcome="error",
            final_status_code=502,
        )
        raise ProxyExecutionError(status_code=502, error="Upstream API failed")
