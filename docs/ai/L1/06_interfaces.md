# 06 Interfaces

> Boundary contracts: FastAPI routes, Next rewrites, environment variables, and managed agent payload.

## Python Backend Routes

`server/src/server.py` registers these on an `APIRouter`:

| Path           | Method | Request                                                                              | Success (200)                                                                                | Errors                                                          |
| -------------- | ------ | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `/get_config`  | GET    | Query: optional `channel`, optional `uid`                                            | `{ "code": 0, "msg": "success", "data": { app_id, token, uid, channel_name, agent_uid } }`   | `400` if `channel` > 64 bytes or `uid` > 2147483647; `500` if `agent is None`; exceptions via `_to_http_error` |
| `/startAgent`  | POST   | JSON `StartAgentRequest`: `channelName`, `rtcUid`, `userUid`                         | `{ "code": 0, "msg": "success", "data": { agent_id, channel_name, status } }`                | `400` validation (`ValueError`, including channel > 64 bytes or UID > 2147483647); `500` runtime / generic |
| `/stopAgent`   | POST   | JSON `StopAgentRequest`: `agentId`                                                   | `{ "code": 0, "msg": "success" }`                                                            | Same shape; an already-stopped session succeeds, other stop failures return `500` |

CORS middleware: `allow_origins=["*"]`, `allow_credentials=True`.

`StartAgentRequest` has no `parameters` field. Unknown fields (such as `parameters.output_audio_codec` from an older client) are ignored; v3 has no such setting. `data.agent_id` is the v3 session ID.

`get_config` treats missing, zero, and negative UIDs as "generate a random user UID" and returns the generated value. This keeps the single RTC+RTM token usable for RTM, where `0` is not a valid login subject.

## Next.js Rewrites

`web/next.config.ts` registers these only when `AGENT_BACKEND_URL` is set:

| Source             | Destination                                  |
| ------------------ | -------------------------------------------- |
| `/api/get_config`  | `${AGENT_BACKEND_URL}/get_config`             |
| `/api/startAgent`  | `${AGENT_BACKEND_URL}/startAgent`             |
| `/api/stopAgent`   | `${AGENT_BACKEND_URL}/stopAgent`              |

`verify-api-contracts.ts` asserts that no `web/app/api/**/route.ts` files exist. Adding one would create a competing handler in front of the rewrite — don't.

## Environment Variables

| Scope                  | Variable                                  |
| ---------------------- | ----------------------------------------- |
| Python server (required) | `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, `FISH_AUDIO_API_KEY`, `FISH_AUDIO_VOICE_ID` |
| Python server (optional) | `FISH_TURN_DETECTION`, `PORT`            |
| Next build             | `AGENT_BACKEND_URL`                       |
| Browser                | `NEXT_PUBLIC_AGENT_UID` (optional)        |

`AGENT_BACKEND_URL` is a Next **server**-time env var (used inside `next.config.ts`), not a `NEXT_PUBLIC_*` value — do not prefix it.

## Token Shape

`get_config` returns:

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "app_id": "string",
    "token": "string",          // built by generate_client_token, token_expire=3600
    "uid": "string",            // serialized number
    "channel_name": "string",
    "agent_uid": "string"
  }
}
```

The same token grants RTC and RTM privileges. It carries no Conversational AI REST privilege.

## Managed Agent Payload

`server/src/agent.py` does not POST a hand-written JSON payload to Agora — it uses the SDK builder chain in `Agent.configuration()`:

```python
mllm = FishAudioRealtime(
    api_key=self.fish_api_key,
    voice=self.fish_voice_id,
    turn_detection=self.turn_detection,
)
return AgoraAgent(
    client=self.client,
    instructions=ADA_PROMPT,
    greeting=self.greeting,
).with_mllm(mllm)
```

`Agent.start` then runs it as an ephemeral session:

```python
session = self.configuration().create_async_session(
    channel=channel_name,
    agent_uid=str(agent_uid),
    remote_uids=[str(user_uid)],
    idle_timeout=30,
    max_duration=3600,  # hard stop after one hour (seconds)
    audio_scenario="chorus",  # web client → ultra-low-latency chorus profile
)
agent_id = await session.start()
```

The SDK turns this into the v3 requests the tests assert:

| Call | Request |
| ---- | ------- |
| Start | `POST https://agents.api.agora.io/v1/projects/{appid}/sessions/ephemeral` with `agora-feature: fish-audio` (added by the SDK) |
| Stop | `POST https://agents.api.agora.io/v1/projects/{appid}/sessions/{id}:stop`, no feature header; 404 `TaskNotFound` / 409 `TaskNotRunning` count as stopped |

Start body highlights: `agent.instructions`, `agent.greeting` (`{"mode": "text", "text": ...}`), `agent.pipeline.mode: "realtime"` with one `mllm` (`vendor: openai`, Fish URL, `model: realtime-1-mini`, `credential: {mode: byok, fields: {api_key}}`, `params: {voice, input_audio_transcription: {}}`), `agent.pipeline.turn_detection: {"type": "server_vad"}` (or `agora_vad`), `lifecycle: {idle_timeout_ms: 30000, max_duration_ms: 3600000}`, and `transport` (`type: rtc`, `channel`, `uid`, `subscribe_uids`, `audio_scenario: chorus`, token). No v2 fields (`properties`, `advanced_features`, `enable_rtm`, `data_channel`, `enable_metrics`, `enable_error_message`, `enable_string_uid`, `expires_in`, `greeting_message`, `output_audio_codec`) are sent.

## RTM Event Shapes (Client-Side)

`AgoraVoiceAI` emits the same toolkit events as other Agora client apps:

- `TRANSCRIPT_UPDATED` — `{ uid, text, status, timestamp }[]`
- `AGENT_STATE_CHANGED` — `AgentState`
- `AGENT_METRICS` — `{ type, name, value, timestamp }`
- `MESSAGE_ERROR` — `{ module, code, message, send_ts }`
- `MESSAGE_SAL_STATUS` — `{ status, timestamp }`
- `AGENT_ERROR` — SDK error info

`ConversationComponent.tsx` also attaches a raw RTM `message` listener as a fallback for the same `message.error` / `message.sal_status` payloads.

## Internal Types

| Type                          | Lives in                                       | Notes                                            |
| ----------------------------- | ---------------------------------------------- | ------------------------------------------------ |
| `StartAgentRequest`           | `server/src/server.py`                         | pydantic, camelCase fields                       |
| `StopAgentRequest`            | `server/src/server.py`                         | pydantic, `agentId`                              |
| `AgoraTokenData`              | `web/src/types/conversation.ts`                | Used by `LandingPage` + `ConversationComponent`  |
| `AgoraRenewalTokens`          | `web/src/types/conversation.ts`                | Renewal handler payload                          |
| `ConversationComponentProps`  | `web/src/types/conversation.ts`                | Includes RTM client + data                       |
| `GetConfigResponse`           | `web/src/services/api.ts`                      | Browser shape for `data` field                   |

## Related Deep Dives

- [Managed Agent Config](L2/managed_agent_config.md) — Detailed field reference.
- [Verification Scripts](L2/verification_scripts.md) — How the contracts above are enforced by local pre-ship checks.
