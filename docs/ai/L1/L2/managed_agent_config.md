# Managed Agent Config

> **When to Read This:** Load this document when you are changing the agent's prompt, voice, model selection, session options, or changing the Fish Realtime MLLM wiring on the Python side.

## Where It Lives

All managed agent configuration is in `server/src/agent.py`. The browser sends `{ channelName, rtcUid, userUid }` to `POST /startAgent`, which the FastAPI handler forwards to `agent.start(...)`. That method builds an SDK-driven agent and creates an async session.

## The Agent Builder Chain

`AsyncAgora` is constructed once at `Agent.__init__` time and held as `self.client` (or injected: `Agent(client=...)`, which the tests use with an httpx `MockTransport`). Fish Realtime-1 Mini is a speech-to-speech MLLM, so there are no STT/LLM/TTS stages. The prompt and greeting live on `AgoraAgent` (`instructions`, `greeting`); the key, voice and turn detection live on the `FishAudioRealtime` vendor (it sends `vendor: openai` underneath and defaults the Fish URL, `realtime-1-mini` model; caller transcripts are on by default via an empty `input_audio_transcription` object that the SDK sends, Fish uses its own transcription model, one transcript per completed turn). Fish is an early access provider: the SDK starts the session as an ephemeral session and adds `agora-feature: fish-audio`.

```python
from agora_agent import AsyncAgora
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit.vendors import FishAudioRealtime

# --- at __init__ time (FISH_AUDIO_API_KEY / FISH_AUDIO_VOICE_ID required) ---
self.client = client or AsyncAgora(
    app_id=self.app_id,
    app_certificate=self.app_certificate,
)

# --- Agent.configuration() ---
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

# --- Agent.start() ---
session = self.configuration().create_async_session(
    channel=channel_name,
    agent_uid=str(agent_uid),
    remote_uids=[str(user_uid)],
    idle_timeout=30,
    max_duration=3600,  # hard stop after one hour (seconds)
    audio_scenario="chorus",  # web client → ultra-low-latency chorus profile
)
agent_id = await session.start()
return {"agent_id": agent_id, "channel_name": channel_name, "status": "started"}
```

The exact field names track `agora-agents==3.0.0b1`; re-verify them (`cd server && pytest -k dry_run -s` prints the resolved body) if you change the SDK version. The `v2` branch keeps the SDK v2 version of this file.

## Editing Each Surface

### Change the prompt

Edit the `ADA_PROMPT` string constant at the top of `agent.py`. Keep it concise — long prompts amplify LLM latency.

### Change the greeting

Change `DEFAULT_GREETING` in `server/src/agent.py`.

### Change the voice or model

Set `FISH_AUDIO_VOICE_ID` in `server/.env`. The model and URL are `FishAudioRealtime` defaults (SDK constants `FishAudioRealtimeModels.MINI` / `FISH_AUDIO_REALTIME_URL`); the SDK only detects the Fish early access provider (and adds `agora-feature: fish-audio`) for `realtime-1-mini` on `wss://api.fish.audio/v1/realtime`. Turn detection defaults to `pipeline.turn_detection: {"type": "server_vad"}`; `FISH_TURN_DETECTION=agora` sends `{"type": "agora_vad"}` instead (see `turn_detection_from_env`).

### Session-Level Tuning

- `idle_timeout` (seconds, sent as `lifecycle.idle_timeout_ms`) — drop to 15 for short demos.
- `max_duration` (seconds, sent as `lifecycle.max_duration_ms`) — hard stop; keep aligned with `token_expire` in `get_config`. Replaces the v2 `expires_in`.
- `audio_scenario` (sent as `transport.audio_scenario`) — `"chorus"` for the web client.
- `agent_uid` — the UID the agent occupies in the channel; must match the value the browser expects. UIDs are sent as numeric strings and must be at most 2147483647.

The v2 settings `enable_string_uid`, `advanced_features.enable_rtm`, `parameters.data_channel`, `enable_error_message` and `enable_metrics` do not exist in v3 and are not sent.

## Async Lifetime

`Agent` is constructed once at module import (`agent = Agent()` in `server.py`). Every request reuses the same instance. `Agent.start` returns the new session metadata; `Agent.stop(agent_id)` ends the corresponding session.

Do not hold per-request state on `Agent`. If you need correlation, use the returned `agent_id` and pass it through subsequent calls.

## Response Contract

`startAgent` returns:

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "agent_id": "string",
    "channel_name": "string",
    "status": "started"
  }
}
```

The client stores `agent_id` in `agoraData` and later passes it to `/api/stopAgent`.

`agent_id` is the v3 session ID. Stop is idempotent: `Agent.stop` uses `session.stop()` when this process started the session, else `client.stop_agent(agent_id)` (for example after a restart). Both call `POST /v1/projects/{appid}/sessions/{id}:stop` with no feature header. The SDK treats 404 `TaskNotFound` and 409 `TaskNotRunning` as already stopped; any other failure raises (the in-memory session is kept) and the route returns `500`.

## Verification

`cd server && pytest` drives the real SDK through an httpx `MockTransport` and asserts the exact v3 requests (ephemeral URL, `agora-feature` header, pipeline, MLLM credential and params, turn detection, lifecycle, transport, no v2 fields, stop by handle and by ID, already-stopped and failure cases). `bun run verify:backend` runs `py_compile` so syntax errors surface, but it does not exercise behavior. `bun run verify:local:fastapi` runs the FastAPI app with `FakeAgent` patched in to ensure routes match expected shapes without touching the real Agora cloud.

After editing `agent.py`, run:

```bash
(cd server && pytest)
bun run verify:backend
bun run verify:local:fastapi
bun run verify:web:api
```

## Failure Modes

| Symptom                                                | Cause                                                                  |
| ------------------------------------------------------ | ---------------------------------------------------------------------- |
| Routes return `500 Service not properly configured`    | Missing `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, `FISH_AUDIO_API_KEY` or `FISH_AUDIO_VOICE_ID`; `Agent()` raises `ValueError` at import and `agent` stays `None`. |
| `400` from `/startAgent` on a valid request            | `Agent.start` raised `ValueError` — usually missing UID fields, a channel over 64 bytes, or a UID above 2147483647. |
| `500` from `/startAgent` with an upstream 400 or 403   | The Agora project is probably not entitled to the Fish Audio early access feature. |
| Agent joins but never speaks                           | Wrong Fish API key or `FISH_AUDIO_VOICE_ID`.                             |
| Agent state stuck in `IDLE`                            | RTM not logged in or not subscribed to the channel yet.                  |
| Import error on `from agora_agent.agentkit import ...` | SDK install mismatch; re-run `pip install -r server/requirements.txt` (installs the published SDK).          |

## See Also

- [Back to Architecture](../02_architecture.md)
- [Back to Workflows](../05_workflows.md)
- [Session Lifecycle](session_lifecycle.md)
