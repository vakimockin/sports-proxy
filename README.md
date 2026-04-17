## Generic Sports Proxy (Moonshot Mini Assignment)

This service exposes a single endpoint:

- `POST /proxy/execute`

It receives:

- `operationType` (string): one of `ListLeagues`, `GetLeagueMatches`, `GetTeam`, `GetMatch`
- `payload` (object): operation-specific fields

The service validates the payload, calls a provider adapter (OpenLiga by default), and returns a normalized response with stable fields.

## Run

create .env from .env.example

Using make:

```bash
make run
```

or

```bash
uv run uvicorn app.main:app --app-dir src --host 0.0.0.0 --port 8000
```

Provider selection (swappable provider):

- `SPORTS_PROVIDER=openliga` (default)

## Request and response contract

All operations use the same top-level request shape:

```json
{
  "operationType": "ListLeagues",
  "payload": {}
}
```

Top-level success response shape:

```json
{
  "operationType": "ListLeagues",
  "provider": "OpenLeagueAdapter",
  "data": {
    "leagues": []
  }
}
```

### 1) ListLeagues

Payload schema:

- `payload` must be an empty object (`{}`); extra fields are rejected.

Request:

```json
{
  "operationType": "ListLeagues",
  "payload": {}
}
```

Normalized response fields:

- `data.leagues[]`: `leagueId`, `leagueName`, `leagueShortcut`, `sport`

### 2) GetLeagueMatches

Payload schema:

- `payload.leagueShortcut`: string, min length `1`
- `payload.season`: integer, `>= 1900`

Request:

```json
{
  "operationType": "GetLeagueMatches",
  "payload": {
    "leagueShortcut": "bl1",
    "season": 2024
  }
}
```

Normalized response fields:

- `data.matches[]`: `matchId`, `leagueId`, `leagueSeason`, `matchDateTime`, `team1`, `team2`, `matchIsFinished`
- `data.matches[].team1`: `teamId`, `teamName`
- `data.matches[].team2`: `teamId`, `teamName`

### 3) GetTeam

Payload schema:

- `payload.teamId`: integer, `> 0`

Request:

```json
{
  "operationType": "GetTeam",
  "payload": {
    "teamId": 1
  }
}
```

Normalized response fields:

- `data.team`: `teamId`, `teamName`, `shortName`, `teamIconUrl`

Note: OpenLiga does not expose a dedicated `getTeam` endpoint in its Swagger. The adapter derives team details from `/getmatchesbyteamid/{teamId}/{weekCountPast}/{weekCountFuture}` and extracts the matching `team1`/`team2` from the first available match.

### 4) GetMatch

Payload schema:

- `payload.matchId`: integer, `> 0`

Request:

```json
{
  "operationType": "GetMatch",
  "payload": {
    "matchId": 12345
  }
}
```

Normalized response fields:

- `data.match`: `matchId`, `leagueId`, `leagueSeason`, `matchDateTime`, `team1`, `team2`, `matchIsFinished`
- `data.match.team1`: `teamId`, `teamName`
- `data.match.team2`: `teamId`, `teamName`

Error response shape (examples):

- Unknown operation -> HTTP `400`:

```json
{
  "error": {
    "code": "UNKNOWN_OPERATION",
    "message": "Unknown operationType",
    "operationType": "Foo"
  }
}
```

- Invalid payload -> HTTP `400` with validation details:

```json
{
  "error": {
    "code": "INVALID_PAYLOAD",
    "message": "Payload validation failed",
    "details": [
      {
        "field": "teamId",
        "message": "Input should be greater than 0"
      }
    ]
  }
}
```

## Decision Mapper (Schema-driven dispatch)

Implemented in `src/app/services/mapper.py`:

1. Validates `payload` according to `operationType` using Pydantic models in `src/app/schemas.py`.
2. Dispatches to the matching provider adapter method (`list_leagues`, `get_league_matches`, `get_team`, `get_match`).
3. Normalizes upstream OpenLiga fields to stable internal fields (for example `matchID` -> `matchId`).
4. Emits audit logs for validation result, selected provider/URL, upstream status+latency, and final outcome.

Unknown `operationType` or validation failures return HTTP `400` with a structured error object.

## Adapter interface and OpenLiga implementation

Provider-agnostic interface in `src/app/providers/base.py`:

- `SportsProvider` defines:
  - `list_leagues()`
  - `get_league_matches(league_shortcut, season)`
  - `get_team(team_id)`
  - `get_match(match_id)`

OpenLiga adapter implementation:

- `src/app/providers/openleague_adapter.py` implements `SportsProvider`.
- Endpoints used:
  - `list_leagues`: `/api/getavailableleagues`
  - `get_league_matches`: `/api/getmatchdata/{leagueShortcut}/{season}`
  - `get_match`: `/api/getmatchdata/{matchId}`
  - `get_team`: `/api/getmatchesbyteamid/{teamId}/{pastWeeks}/{futureWeeks}` (team info is derived from returned matches)
- Provider selection happens in `src/app/service.py` via `SPORTS_PROVIDER` (currently supports `openliga`).

## Rate limiting and backoff configuration

Configured from environment variables in `src/app/providers/openleague_adapter.py`:

- Rate limiting:
  - `OPENLIGA_RATE_MAX_PER_SECOND` (default: `5`)
  - `OPENLIGA_RATE_MAX_PER_MINUTE` (default: `0`, disabled)
- Retries/backoff:
  - `OPENLIGA_BACKOFF_MAX_ATTEMPTS` (default: `4`)
  - `OPENLIGA_BACKOFF_BASE_DELAY_MS` (default: `200`)
  - `OPENLIGA_BACKOFF_MAX_DELAY_MS` (default: `2000`)
  - `OPENLIGA_BACKOFF_JITTER_FRACTION` (default: `0.2`)

- GetTeam derivation range (matches window):
  - `OPENLIGA_TEAM_MATCHES_PAST_WEEKS` (default: `5`)
  - `OPENLIGA_TEAM_MATCHES_FUTURE_WEEKS` (default: `0`)

Behavior in `src/app/providers/base.py`:

- Retries happen for upstream `429` and `5xx`, and on transport errors/timeouts.
- Delay uses exponential backoff with jitter:
  - `delay = min(max_delay, base_delay * 2^(attempt-1)) + jitter`
- Rate limiter uses a sliding window and prefers per-second config when both second and minute limits are set.

## Logging and audit

Request/response middleware (`src/app/middleware.py`) logs:

- inbound: method, path, headers (sanitized), body size, truncated body preview
- outbound: status code, response body size
- correlation via `requestId`

Structured log output configuration:

- `APP_LOG_LEVEL` (default: `INFO`)
- `LOG_TO_STDOUT` (default: `true`)
- `LOG_TO_FILE` (default: `false`)
- `LOG_FILE_PATH` (default: `logs/app.log`)
- `LOG_FILE_MAX_BYTES` (default: `10485760`)
- `LOG_FILE_BACKUP_COUNT` (default: `5`)

To enable file logging, set:

```bash
LOG_TO_FILE=true
```

The file logger uses rotation (`RotatingFileHandler`) so logs are split by size and old files are retained based on `LOG_FILE_BACKUP_COUNT`.

Audit events (`src/app/services/mapper.py`) include:

- requestId, timestamp, operationType
- validation outcome + reasons
- selected provider + target URL
- upstream status code + latency
- final outcome + HTTP status code

### Log sample (short)

```json
{"event":"http_inbound","requestId":"...","timestamp":"...","method":"POST","path":"/proxy/execute","headers":{"content-type":"application/json"},"bodySize":57,"bodyPreview":"{\"operationType\":\"ListLeagues\",\"payload\":{}}"}
{"event":"audit","requestId":"...","timestamp":"...","operationType":"ListLeagues","validation":{"outcome":"pass","reasons":[]},"selectedProvider":"OpenLeagueAdapter","targetUrl":"https://www.openligadb.de/api/getavailableleagues","upstream":{"statusCode":200,"latencyMs":123.4},"final":{"outcome":"success","statusCode":200}}
```

Use the header `x-request-id` to provide your own request correlation ID; otherwise the service generates one.
