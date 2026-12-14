# Managed Agent Config

> **When to Read This:** Load this document when you are changing the agent's prompt, voice, model selection, session options, or changing the Fish Realtime MLLM wiring on the Python side.

## Where It Lives

All managed agent configuration is in `server/src/agent.py`. The browser sends `{ channelName, rtcUid, userUid }` to `POST /startAgent`, which the FastAPI handler forwards to `agent.start(...)`. That method builds an SDK-driven agent and creates an async session.

## The Agent Builder Chain

`AsyncAgora` is constructed once at `Agent.__init__` time and held as `self.client`. Fish Realtime-1 Mini is a speech-to-speech MLLM, so there are no STT/LLM/TTS stages. The prompt, greeting and voice live on the `FishAudioRealtime` vendor (it sends `vendor: openai` underneath and defaults the Fish URL, `realtime-1-mini` model; caller transcripts are on by default via an empty `input_audio_transcription` object that the SDK sends, Fish uses its own transcription model, one transcript per completed turn); `advanced_features` and `parameters` live on `AgoraAgent`. The SDK (local `agora-agents-python` checkout) routes the session to the preview endpoint (`agora-feature: fish-audio`).

```python
from agora_agent import Area, AsyncAgora
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit.vendors import FishAudioRealtime

# --- at __init__ time (FISH_AUDIO_API_KEY / FISH_AUDIO_VOICE_ID required) ---
self.client = AsyncAgora(area=Area.US, app_id=self.app_id, app_certificate=self.app_certificate)

# --- at start() time ---
mllm = FishAudioRealtime(
    api_key=self.fish_api_key,
    voice=self.fish_voice_id,
    greeting_message=self.greeting,
    messages=[{"role": "system", "content": ADA_PROMPT}],
)
agora_agent = AgoraAgent(
    client=self.client,
    advanced_features={"enable_rtm": True},
    parameters={"data_channel": "rtm", "enable_error_message": True, "enable_metrics": True},
).with_mllm(mllm)

session = agora_agent.create_async_session(
    channel=channel_name,
    agent_uid=str(agent_uid),
    remote_uids=[str(user_uid)],
    enable_string_uid=False,
    idle_timeout=30,
    expires_in=3600,
)
agent_id = await session.start()
return {"agent_id": agent_id, "channel_name": channel_name, "status": "started"}
```

The exact field names track `agora-agents>=2.17.0`; re-verify them if you change the SDK version.

## Editing Each Surface

### Change the prompt

Edit the `ADA_PROMPT` string constant at the top of `agent.py`. Keep it concise — long prompts amplify LLM latency.

### Change the greeting

Change `DEFAULT_GREETING` in `server/src/agent.py`.

### Change the voice or model

Set `FISH_AUDIO_VOICE_ID` in `server/.env`. The model and URL are `FishAudioRealtime` defaults (SDK constants `FishAudioRealtimeModels.MINI` / `FISH_AUDIO_REALTIME_URL`); the SDK only routes to the preview endpoint for `realtime-1-mini` on `wss://api.fish.audio/v1/realtime`. Turn detection defaults to `{"mode":"server_vad"}`; `FISH_TURN_DETECTION=agora` sends `agora_vad` instead (see `turn_detection_from_env`).

### Session-Level Tuning

- `idle_timeout` (seconds) — drop to 15 for short demos.
- `expires_in` (seconds) — keep aligned with `token_expire` in `get_config`.
- `agent_uid` — the UID the agent occupies in the channel; must match the value the browser expects.
- `enable_string_uid` — `False` keeps UIDs numeric for both RTC and RTM. Flipping to `True` requires matching changes in the browser join path.

`data_channel`, `enable_error_message`, and `enable_metrics` are session-level parameters but live in the `parameters=` dict on `AgoraAgent`, not in `create_async_session`.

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

Stop is idempotent: `Agent.stop` tries `session.stop()` on the in-memory session first, and falls back to stop-by-ID through `create_preview_session_clients(client, [PreviewFeatures.FISH_AUDIO])` with a ConvoAI token header if the session is stale or unknown (`client.stop_agent` only reaches production and cannot stop preview agents). Both paths succeed without error.

## Verification

`bun run verify:backend` runs `py_compile` so syntax errors surface, but it does not exercise behavior. `bun run verify:local:fastapi` runs the FastAPI app with `FakeAgent` patched in to ensure routes match expected shapes without touching the real Agora cloud.

After editing `agent.py`, run:

```bash
bun run verify:backend
bun run verify:local:fastapi
bun run verify:web:api
```

## Failure Modes

| Symptom                                                | Cause                                                                  |
| ------------------------------------------------------ | ---------------------------------------------------------------------- |
| Routes return `500 Service not properly configured`    | Missing `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, `FISH_AUDIO_API_KEY` or `FISH_AUDIO_VOICE_ID`; `Agent()` raises `ValueError` at import and `agent` stays `None`. |
| `400` from `/startAgent` on a valid request            | `Agent.start` raised `ValueError` — usually missing UID fields.         |
| Agent joins but never speaks                           | Wrong Fish API key or `FISH_AUDIO_VOICE_ID`.                             |
| Agent state stuck in `IDLE`                            | `enable_rtm` missing from `advanced_features` or RTM not subscribed yet. |
| Transcript fragments arrive but no metrics             | `parameters.enable_metrics` not set.                                     |
| Import error on `from agora_agent.agentkit import ...` | SDK install mismatch; re-run `pip install -r server/requirements.txt` (installs the published SDK).          |

## See Also

- [Back to Architecture](../02_architecture.md)
- [Back to Workflows](../05_workflows.md)
- [Session Lifecycle](session_lifecycle.md)
