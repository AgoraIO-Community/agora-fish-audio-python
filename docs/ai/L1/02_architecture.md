# 02 Architecture

> Split frontend + backend in one repo: Next.js browser app proxies `/api/*` to a Python FastAPI service that drives the Agora Conversational AI managed agent.

## High-Level Topology

```
   Browser tab                       Next.js (web/)               Python (server/)
   ┌────────────────────┐    fetch  ┌──────────────────────┐ HTTP ┌───────────────────────┐
   │ LandingPage.tsx    │──────────▶│ /api/get_config      │─────▶│ GET  /get_config      │
   │ ConversationCmp.tsx│           │ /api/startAgent      │─────▶│ POST /startAgent      │
   │ AgoraVoiceAI       │◀──────────│ /api/stopAgent       │─────▶│ POST /stopAgent       │
   │ agora-rtc-react    │  JSON     │ next.config.ts       │      │ FastAPI + CORS        │
   │ agora-rtm          │           │  rewrites()          │      │ AsyncAgora + AgoraAgent│
   └─────┬──────┬───────┘           └──────────────────────┘      └──────────┬────────────┘
         │      │ RTM data                                                   │ HTTPS
         │ RTC  │                                                            ▼
         ▼      ▼                                                Agora Conversational AI
   Agora media + RTM cloud                                   (Fish Realtime MLLM, early access)
```

## Voice Session Lifecycle

1. `LandingPage` calls `getConfig()` → `GET /api/get_config` → FastAPI returns `data: { app_id, token, uid, channel_name, agent_uid }`.
2. In parallel:
   - `startAgent(channel_name, Number(agent_uid), Number(uid))` → `POST /api/startAgent` → FastAPI starts an ephemeral session and returns its session ID as `agent_id`.
   - `new AgoraRTM.RTM(appId, uid).login({ token })` → `subscribe(channel_name)`.
3. `ConversationComponent` mounts inside a dynamic `AgoraRTCProvider` (RTC client in `useRef` for StrictMode safety) and:
   - `useJoin` joins RTC.
   - `useLocalMicrophoneTrack` + `usePublish` start mic publishing.
   - `AgoraVoiceAI.init({ rtcEngine, rtmEngine: rtmClient })` wires transcripts, state, metrics.
   - `subscribeMessage(channel_name)` opens the toolkit's RTM channel.
4. End: `stopAgent(agentId)` → `POST /api/stopAgent` → FastAPI stops the session (`POST /v1/projects/{appid}/sessions/{id}:stop`). `rtmClient.logout()` follows.
5. Renewal: on RTC `token-privilege-will-expire`, the client fetches `getConfig()` twice (once for RTC uid, once for the stored `agoraData.uid`) and renews RTC + RTM separately.

## How `/api/*` Reaches FastAPI

`web/next.config.ts`:

```ts
async rewrites() {
  const backendUrl = process.env.AGENT_BACKEND_URL?.replace(/\/$/, '');
  if (!backendUrl) return [];
  return [
    { source: '/api/get_config',  destination: `${backendUrl}/get_config` },
    { source: '/api/startAgent',  destination: `${backendUrl}/startAgent` },
    { source: '/api/stopAgent',   destination: `${backendUrl}/stopAgent` },
  ];
}
```

If `AGENT_BACKEND_URL` is unset/empty, **no rewrites register** — the client cannot reach the backend. `bun run dev` always exports `AGENT_BACKEND_URL=http://localhost:8000` before starting Next.

## FastAPI Shape

`server/src/server.py`:

- `FastAPI(title="...", version="2.0.0")`.
- `CORSMiddleware` with `allow_origins=["*"]`, `allow_credentials=True`.
- Reads `server/.env` via `python-dotenv` at startup, resolved relative to `server/src/server.py`.
- Constructs a single `Agent` instance at import time (`agent = Agent()`).
- Routes registered on an `APIRouter`: `GET /get_config`, `POST /startAgent`, `POST /stopAgent`.
- All responses use the envelope `{ "code": 0, "msg": "success", "data": ... }`.
- Errors funnel through `_to_http_error` → `HTTPException` (`ValueError → 400`, `RuntimeError → 500`, else `500`).
- `uvicorn.run(app, host="0.0.0.0", port=PORT)` under `if __name__ == "__main__":`.

`server/src/agent.py`:

- `get_config` treats missing, zero, and negative UIDs as "generate a usable UID" before minting an RTC+RTM client token with `generate_client_token`, and returns 400 for a channel over 64 bytes or a UID above 2147483647.
- `Agent.configuration()` builds `AgoraAgent(client=..., instructions=ADA_PROMPT, greeting=...)` with `.with_mllm(FishAudioRealtime(...))`.
- `Agent.start(channel_name, agent_uid, user_uid)` validates the same limits, then creates an async session from `configuration()` on the `AsyncAgora` client held by the `Agent` instance and starts it as an ephemeral session.
- `Agent.stop(agent_id)` stops the in-memory session, or calls `client.stop_agent(agent_id)` when this process did not start it.

## Agent Defaults (server/src/agent.py)

Speech-to-speech MLLM, no STT/LLM/TTS cascade:

| Field | Value |
| ----- | ----- |
| Vendor | `FishAudioRealtime` (sends `vendor: openai` underneath) |
| URL / model | `wss://api.fish.audio/v1/realtime` / `realtime-1-mini` |
| Voice | `FISH_AUDIO_VOICE_ID` |
| Auth | `FISH_AUDIO_API_KEY`, sent as `credential: {mode: byok, fields: {api_key}}` |
| Transcription | On by default; SDK sends empty `input_audio_transcription: {}` (required), Fish uses its own model, one transcript per completed turn |

| Prompt / greeting | On the agent: `agent.instructions` (`ADA_PROMPT`) and `agent.greeting` (`DEFAULT_GREETING`) |
| Turn detection | `pipeline.turn_detection`: `{"type": "server_vad"}` by default, `{"type": "agora_vad"}` with `FISH_TURN_DETECTION=agora` |

The SDK (`agora-agents==3.0.0b1`) sends `pipeline.mode: realtime` with one `mllm`, starts each session as an ephemeral session (`POST /v1/projects/{appid}/sessions/ephemeral`), and, because Fish is an early access provider, adds the `agora-feature: fish-audio` header. Stop needs no feature header.

Session options: `idle_timeout=30` (`lifecycle.idle_timeout_ms`), `max_duration=3600` seconds (`lifecycle.max_duration_ms`), `audio_scenario="chorus"` (`transport.audio_scenario`). The v2 fields `advanced_features.enable_rtm`, `parameters.data_channel` / `enable_metrics` / `enable_error_message`, `enable_string_uid` and `expires_in` are gone.

## Why This Shape

- Python backend gives Python developers a familiar host for Conversational AI integration.
- Next.js rewrites hide backend placement from the browser — `/api/*` is the only URL the client knows.
- Single repo keeps web and backend changes reviewable together while preserving deploy separation.

## Related Deep Dives

- [Managed Agent Config](L2/managed_agent_config.md) — Full `agent.py` chain and tunable fields.
- [Session Lifecycle](L2/session_lifecycle.md) — Detailed client orchestration including renewal.
- [Verification Scripts](L2/verification_scripts.md) — How the contract harness asserts the proxy boundary.
