---
recipe_version: 0.1.0
recipe_slug: agora-fish-audio-python
recipe_name: Fish Audio Realtime Voice Agent for Python
recipe_status: experimental
extension_points:
  - id: api.routes
    name: Browser-facing API routes
  - id: agent.managed-config
    name: Agent prompt, greeting, voice and turn detection
  - id: web.conversation-ui
    name: Conversation UI panels and controls
  - id: verification.contracts
    name: Contract and local smoke verification
invariants:
  - id: api.rewrite-boundary
    summary: Browser calls stay on /api/* and Next rewrites to FastAPI.
  - id: secrets.server-only
    summary: Agora App Certificate and Fish Audio API key stay in the Python backend.
  - id: token.uid-concrete
    summary: Backend resolves missing, zero, or negative UIDs before issuing RTC+RTM tokens.
  - id: fish.early-access
    summary: Never override the Fish URL or model; the SDK detects the Fish early access provider (and adds agora-feature fish-audio to the ephemeral start) only for the default Fish URL and model.
  - id: audio.mute-sends-silence
    summary: muting sends silence before releasing the mic so server-side turn detection can end the user's turn
stable_contracts:
  - id: env.required
    summary: AGORA_APP_ID, AGORA_APP_CERTIFICATE, FISH_AUDIO_API_KEY and FISH_AUDIO_VOICE_ID are required by FastAPI; FISH_TURN_DETECTION is optional; AGENT_BACKEND_URL is required by deployed web rewrites.
  - id: api.core-routes
    summary: GET /api/get_config, POST /api/startAgent, and POST /api/stopAgent remain the browser-facing contract.
  - id: response.envelope
    summary: Successful backend responses use { code, msg, data }.
---

# Fish Audio Realtime Voice Agent (Python)

## Goal

Add a voice agent that runs on Fish Audio Realtime-1 Mini (`realtime-1-mini`), a speech-to-speech model, to a Python application. The user talks in the browser, the agent hears the audio directly (no separate speech recognition, LLM and text-to-speech stages) and replies in a Fish voice. The browser shows live transcripts, agent state and latency metrics. A FastAPI backend issues Agora tokens and starts and stops the agent with the Agora Python Agent SDK. A Next.js client handles audio and the UI. Fish Realtime is an early access provider: each start is an ephemeral session and the SDK adds the feature header automatically.

If you are adding this to an existing Python app, you need the backend half (token generation, `FishAudioRealtime` agent, start and stop). The web client in `web/` is the reference for the browser half.

## Stack and prerequisites

- Python 3.10 or newer (FastAPI, uvicorn) for `server/`.
- [bun](https://bun.sh), Node.js 22+; Next.js 16 and React 19 for `web/`.
- SDK: `pip install "agora-agents==3.0.0b1"` (import name `agora_agent`). The exact pin installs this pre-release. The `v2` branch keeps the SDK v2 version (`agora-agents>=2.17.0,<3.0.0`).
- An Agora project with an App ID and App Certificate, with Conversational AI enabled and entitled to the Fish Audio early access feature ([Agora Console](https://console.agora.io)).
- A Fish Audio API key.
- A Fish voice ID: a 32-hex ID from the Fish voice library at https://fish.audio, for example Reese `2321552f1b0d4120b89e59a108bfa9d7`.

## Quick start

With the Agora CLI (clones the repo and writes `server/.env` with the Agora values):

```bash
agora init my-fish-agent --recipe agora-fish-audio-python
cd my-fish-agent
```

Without it:

```bash
git clone https://github.com/AgoraIO-Community/agora-fish-audio-python
cd agora-fish-audio-python
cp server/.env.example server/.env
agora project use <your-project>        # or pass --project <name-or-id> below
agora project env write server/.env     # or: agora quickstart env write .
```

Add the Fish values to `server/.env`, then install and run:

| Variable | Required | Purpose |
| -------- | -------- | ------- |
| `AGORA_APP_ID` | yes | Agora project App ID. |
| `AGORA_APP_CERTIFICATE` | yes | Signs tokens. Server-only. |
| `FISH_AUDIO_API_KEY` | yes | Fish Audio API key. Server-only. |
| `FISH_AUDIO_VOICE_ID` | yes | 32-hex Fish voice ID. |
| `FISH_TURN_DETECTION` | no | Unset or `server_vad` (default, Fish turn-taking) or `agora` (Agora VAD). Anything else raises at startup. |
| `PORT` | no | FastAPI port, default `8000`. |

```bash
bun run setup
bun run dev
```

Open http://localhost:3000, allow the microphone and click Start conversation. `bun run dev` sets `AGENT_BACKEND_URL=http://localhost:8000` for the web process. `server/src/server.py` loads `server/.env` with `python-dotenv`; the Agent constructor raises (and the routes return 500) if any of the four required variables is missing.

## Architecture

Two processes: `web/` (Next.js client) and `server/` (FastAPI). The browser only calls `/api/*`; Next.js rewrites those paths to FastAPI (`AGENT_BACKEND_URL`).

1. `GET /api/get_config`: FastAPI returns the App ID, one RTC+RTM token for a concrete user UID, a channel name and the agent UID.
2. The browser joins the RTC channel, logs in to RTM with the same token and publishes the microphone.
3. `POST /api/startAgent` with `{ channelName, rtcUid, userUid }`: FastAPI builds the agent and starts it as an ephemeral session (`POST /v1/projects/{appid}/sessions/ephemeral`). `data.agent_id` is the session ID.
4. The agent subscribes to the user's audio, talks to Fish, and publishes the reply into the channel.
5. Transcripts and agent state arrive in the browser over RTM.
6. `POST /api/stopAgent` with `{ agentId }` ends the session (`POST /v1/projects/{appid}/sessions/{id}:stop`).

Key files:

- [server/src/server.py](../../server/src/server.py): routes, request models, token generation, error mapping.
- [server/src/agent.py](../../server/src/agent.py): builds (`configuration()`), starts and stops the Fish agent.
- [server/tests/test_agent.py](../../server/tests/test_agent.py): asserts the exact v3 requests through an httpx mock transport.
- [web/next.config.ts](../../web/next.config.ts): the `/api/*` rewrites.
- [web/src/services/api.ts](../../web/src/services/api.ts): browser fetch helpers.
- [web/src/components/LandingPage.tsx](../../web/src/components/LandingPage.tsx): config fetch, agent start, RTM login, token renewal, teardown.
- [web/src/components/ConversationComponent.tsx](../../web/src/components/ConversationComponent.tsx): RTC join, microphone, `AgoraVoiceAI`, transcript, state and metrics listeners.

## How the agent is configured

### Tokens

The browser gets one user token (RTC and RTM in one string) from `get_config`, issued for a concrete non-zero UID (RTM rejects UID 0) with `generate_client_token` from `agora_agent`. It can join the channel and read agent events over RTM, but carries no Conversational AI REST privilege:

```python
token = generate_client_token(
    app_id=app_id,
    app_certificate=app_certificate,
    channel_name=channel_name,
    uid=user_uid,
    token_expire=3600,
)
```

`get_config` returns 400 for a channel name longer than 64 bytes or a `uid` above 2147483647. The agent's own token and the REST authentication come from `AsyncAgora(app_id=..., app_certificate=...)`; the SDK handles both. The client uses the default global host, `https://agents.api.agora.io`.

### Building and starting the agent

From `server/src/agent.py`. The prompt and greeting live on the agent, not on the Fish vendor:

```python
def configuration(self) -> AgoraAgent:
    """The Fish Realtime-1 Mini speech-to-speech agent (no STT, LLM or TTS stages)."""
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

`Agent.start` validates its arguments (empty channel, channel over 64 bytes, UIDs that are not positive or are above 2147483647 raise `ValueError`), then:

```python
# An ephemeral session runs this configuration once without saving it.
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

Imports: `from agora_agent import AsyncAgora`, `from agora_agent.agentkit import Agent as AgoraAgent`, `from agora_agent.agentkit.vendors import FishAudioRealtime`, `from agora_agent.types.mllm_turn_detection import MllmTurnDetection`. Keep the `AsyncAgora` client for the process lifetime and the session objects by `agent_id` so you can stop them later. `Agent(client=...)` accepts an injected client; the tests pass one with an httpx mock transport.

### What the SDK does for you

- Starts an ephemeral session: `POST /v1/projects/{appid}/sessions/ephemeral`. The configuration is used once and not saved.
- Detects Fish Realtime as an early access provider and adds the `agora-feature: fish-audio` header to the start request. Early access providers run as ephemeral sessions only; the SDK refuses to save them as reusable agents.
- Sends `agent.instructions` (the prompt), `agent.greeting` (`{"mode": "text", "text": ...}`) and `agent.pipeline` with `mode: realtime` and one `mllm`.
- Sends `vendor: openai` with the Fish URL (`wss://api.fish.audio/v1/realtime`) and model `realtime-1-mini`. Do not set the URL or model.
- Sends the Fish key as `credential: {mode: byok, fields: {api_key}}` and the voice ID as `params.voice`.
- Caller transcription is always on. The SDK sends an empty `input_audio_transcription` object; Fish uses its own model and the field is not user-settable.
- Maps `idle_timeout` and `max_duration` to `lifecycle.idle_timeout_ms` and `lifecycle.max_duration_ms`, and `audio_scenario` to `transport.audio_scenario`.

The resolved start request, abridged (print the full body with `cd server && pytest -k dry_run -s`):

```json
{
  "agent": {
    "instructions": "<ADA_PROMPT>",
    "greeting": {"mode": "text", "text": "<DEFAULT_GREETING>"},
    "pipeline": {
      "mode": "realtime",
      "mllm": {
        "vendor": "openai",
        "url": "wss://api.fish.audio/v1/realtime",
        "model": "realtime-1-mini",
        "credential": {"mode": "byok", "fields": {"api_key": "<FISH_AUDIO_API_KEY>"}},
        "params": {"voice": "<FISH_AUDIO_VOICE_ID>", "input_audio_transcription": {}}
      },
      "turn_detection": {"type": "server_vad"}
    }
  },
  "lifecycle": {"idle_timeout_ms": 30000, "max_duration_ms": 3600000},
  "transport": {"type": "rtc", "channel": "<channel>", "uid": "<agent_uid>", "subscribe_uids": ["<user_uid>"], "audio_scenario": "chorus", "token": "<signed by the SDK>"}
}
```

The v2 fields `advanced_features.enable_rtm`, `parameters.data_channel`, `enable_metrics`, `enable_error_message`, `enable_string_uid` and `expires_in` do not exist in v3 and are not sent.

### Turn detection

`turn_detection_from_env` maps `FISH_TURN_DETECTION` to `MllmTurnDetection` on the `FishAudioRealtime` vendor. The SDK sends the flat v3 shape as `pipeline.turn_detection`:

| Env value | Sent | Meaning |
| --------- | ---- | ------- |
| unset, empty, `server_vad` | `{ type: "server_vad" }` | Default. Fish's own turn-taking. |
| `agora` | `{ type: "agora_vad" }` | Agora VAD decides when the caller finished. |

Fish ignores timing knobs (`threshold`, `silence_duration_ms`, `prefix_padding_ms`), so no other turn detection settings are sent. Any other value raises `ValueError`.

### Transcripts and events

Caller transcripts arrive once per completed turn. Agent transcripts stream per sentence. The browser receives everything over RTM: `ConversationComponent.tsx` creates `AgoraVoiceAI` and listens for `TRANSCRIPT_UPDATED`, `AGENT_STATE_CHANGED`, `AGENT_METRICS` and `AGENT_ERROR`. It joins RTC and publishes the mic (muting sends silence for 1.5 s before releasing it; see Gotchas), and `LandingPage.tsx` logs in to RTM with `config.token` and renews tokens before the one-hour expiry.

### Stopping by agent ID

`Agent.stop` uses the in-memory session when this process started it, else stops by session ID with `client.stop_agent(agent_id)` (for example after a restart). Both call `POST /v1/projects/{appid}/sessions/{id}:stop` with no feature header. The SDK treats 404 `TaskNotFound` and 409 `TaskNotRunning` as already stopped, so stopping an ended session succeeds. Other failures raise and the route returns 500. From `Agent.stop`:

```python
session = self._sessions.pop(agent_id, None)
try:
    if session:
        await session.stop()
    else:
        await self.client.stop_agent(agent_id)
except Exception:
    if session:
        self._sessions[agent_id] = session
    logger.exception("Failed to stop Agora agent agent_id=%s", agent_id)
    raise
```

## API contract

All successful responses are `{ "code": 0, "msg": "success", "data": ... }`.

| Endpoint | Request | Response |
| -------- | ------- | -------- |
| `GET /api/get_config` | Query `channel?`, `uid?`. A missing, zero or negative `uid` is replaced by a generated one. A channel over 64 bytes or a `uid` above 2147483647 returns 400. | `data.app_id`, `data.token`, `data.uid`, `data.channel_name`, `data.agent_uid` |
| `POST /api/startAgent` | `{ channelName, rtcUid, userUid }`. Unknown fields (such as an old `parameters` object) are ignored. | `data.agent_id` (the v3 session ID), `data.channel_name`, `data.status` |
| `POST /api/stopAgent` | `{ agentId }` | `{ code: 0, msg: "success" }` |

`ValueError` (empty channel, channel over 64 bytes, non-positive UID or UID above 2147483647, bad `FISH_TURN_DETECTION`) maps to 400; other errors map to 500. FastAPI serves the same routes without the `/api` prefix.

## Customize

| Change | Edit |
| ------ | ---- |
| Persona and prompt | `ADA_PROMPT` in `server/src/agent.py` (sent as `agent.instructions`; keep it free of angle brackets). |
| Greeting | `DEFAULT_GREETING` in `server/src/agent.py` (sent as `agent.greeting`). |
| Voice | `FISH_AUDIO_VOICE_ID` in `server/.env`. |
| Turn detection | `FISH_TURN_DETECTION` in `server/.env`. |
| Idle timeout and session length | `idle_timeout` and `max_duration` (seconds) in `create_async_session`. |
| Backend port | Launch with `PORT=<n>` and point `AGENT_BACKEND_URL` at it. |
| UI | `web/src/components/` (pre-call card, transcript, metrics, status). |
| New API route | FastAPI route in `server/src/server.py`, a rewrite in `web/next.config.ts`, a helper in `web/src/services/api.ts`, then extend `web/scripts/verify-api-contracts.ts`. |

## Verify

```bash
(cd server && venv/bin/python -m pip install -r requirements-dev.txt && venv/bin/python -m pytest -q tests)
bun run verify:backend
bun run verify:web
bun run verify:local:fastapi
bun run verify:web:proxy
```

These need no cloud credentials. `server/tests/test_agent.py` drives the real SDK through an httpx `MockTransport` and asserts the exact v3 requests (ephemeral URL, `agora-feature` header, pipeline, credential, turn detection, lifecycle, transport, no v2 fields, stop by handle and by ID, already-stopped and failure cases). `cd server && venv/bin/python -m pytest -k dry_run -s tests` prints the resolved start body. Check the installed SDK: `venv/bin/python -c "import importlib.metadata as m; print(m.version('agora-agents'))"` should print 3.0.0b1. For a live check, run `bun run dev` with real credentials: the agent joins, speaks the greeting, your speech appears as one transcript per turn, the agent's reply streams sentence by sentence, and the metrics panel fills in. If the agent does not join, run `agora project doctor --deep`. A 400 or 403 from the start request usually means the project is not entitled to the Fish Audio early access feature.

## Gotchas

- Do not change the Fish URL or model. The SDK detects the Fish early access provider (and adds `agora-feature: fish-audio`) only for the default Fish URL and model.
- `voice` must be a Fish voice ID (32 hex characters), not a voice name or another vendor's ID.
- Keep `AGORA_APP_CERTIFICATE` and `FISH_AUDIO_API_KEY` on the server. Never return them from a route or expose them to the browser.
- Early access providers run as ephemeral sessions only. Do not try to save this configuration as a reusable agent; the SDK rejects it.
- `idle_timeout=30` stops the agent 30 seconds after the last remote user leaves the channel. Raise it if users reconnect slowly.
- `input_audio_transcription` is not user-settable; the SDK always sends it empty and Fish uses its own model.
- The token must be issued for a concrete non-zero UID, because RTM rejects UID 0.
- `AGENT_BACKEND_URL` must be set for the web process; without it Next registers no rewrites and `/api/*` returns 404.
- Do not add `web/app/api/**/route.ts` handlers; `verify:web:api` fails on them.
- CORS is open (`*`) for local use. Restrict it before exposing the backend publicly.
- When using server-side turn detection (`server_vad`, the default), a mute control must not stop or unpublish the mic track immediately. Send silence first (`track.setVolume(0)` for about 1.5 s), then call `track.setEnabled(false)` to release the device. Otherwise the user's turn never ends if they mute mid-sentence, because Fish never hears the pause. Clear the pending release timer on unmute and on unmount. Do not unpublish to mute. Agora VAD (`FISH_TURN_DETECTION=agora`) does not need this. See `web/src/components/ConversationComponent.tsx`:

```ts
const MUTE_RELEASE_DELAY_MS = 1500

// mute
track.setVolume(0) // still published, so silence is sent
muteReleaseTimer.current = setTimeout(() => {
  muteReleaseTimer.current = null
  track.setEnabled(false).catch((error) => {
    console.error('Failed to release microphone:', error)
  })
}, MUTE_RELEASE_DELAY_MS)

// unmute (also clear any pending release timer first)
await track.setEnabled(true)
track.setVolume(100)
```

## Related docs

- [README](../../README.md): setup and run steps.
- [L0 repo card](L0_repo_card.md): identity and index of the L1 docs.
- [L1/01_setup.md](L1/01_setup.md): setup, env and command reference.
- [L1/02_architecture.md](L1/02_architecture.md): request flow and topology.
- [L1/05_workflows.md](L1/05_workflows.md): common modification workflows.
- [L1/06_interfaces.md](L1/06_interfaces.md): routes, rewrites, env and event contracts.
- [L1/07_gotchas.md](L1/07_gotchas.md): detailed pitfalls.
- [L1/L2/managed_agent_config.md](L1/L2/managed_agent_config.md): full agent config.
- [L1/L2/session_lifecycle.md](L1/L2/session_lifecycle.md): RTC, RTM and session orchestration.
- [L1/L2/verification_scripts.md](L1/L2/verification_scripts.md): each verify script.
- [L1/L2/from_scratch_bootstrap.md](L1/L2/from_scratch_bootstrap.md): recreating this recipe from scratch.
