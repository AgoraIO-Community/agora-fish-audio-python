# Agora Agent Service

Agora Conversational AI Agent service built with FastAPI.

## Quick Start

Use the repo-root [README.md](../README.md) for the normal full-stack local flow. This document is for working on the Python backend module directly.

Recommended from the repo root.

Repo setup:

```bash
bun run setup
```

Setup preserves a configured `server/.env` and copies a legacy `server/.env.local` when needed. The completion message reflects the credential state. Setup and `doctor:local` replace an untouched example file with configured legacy credentials.

Agora credentials (copy the example first so the Fish lines are kept):

```bash
cp server/.env.example server/.env
agora project env write server/.env   # or: agora quickstart env write .
```

Run the app:

```bash
bun run dev
```

This assumes the Agora CLI is installed and logged in. The command uses the project selected in your Agora CLI context, which is usually your default account project.

If you are not using the Agora CLI, edit `server/.env` and fill in all four values by hand.

From `server/`:

### 1. Configure Environment

Copy the example first, then write the Agora values (this keeps the Fish lines):

```bash
cp server/.env.example server/.env
agora project env write server/.env   # or: agora quickstart env write .
```

`.env.example` is the reference template. If you are not using the Agora CLI, edit `.env` and fill in your Agora credentials:
- `AGORA_APP_ID` - Your Agora App ID (Required)
- `AGORA_APP_CERTIFICATE` - Your Agora App Certificate (Required)
- Agora Conversational AI (with preview access for Fish Audio) should be enabled for this project

If you still need to authenticate with the CLI:

```bash
agora login
```

To select a specific existing project before writing env values (run `cp server/.env.example server/.env` first):

```bash
agora project use <project-id-or-name>
agora project env write server/.env
```

To create a new project instead of using your default project:

```bash
agora project create my-first-voice-agent --feature rtc --feature convoai
agora project use my-first-voice-agent
agora project env write server/.env
```

**Note**: The service uses Token007 authentication generated from `AGORA_APP_ID` and `AGORA_APP_CERTIFICATE`. The agent is a Fish Realtime-1 Mini speech-to-speech (MLLM) session and needs `FISH_AUDIO_API_KEY` and `FISH_AUDIO_VOICE_ID` in `server/.env`. It is built with `FishAudioRealtime`, which sends `vendor: openai` underneath and defaults to `wss://api.fish.audio/v1/realtime`, model `realtime-1-mini`, with caller transcripts on by default (the SDK sends an empty `input_audio_transcription` object, which Fish requires for them; Fish uses its own transcription model and sends one transcript per completed turn); the SDK routes it to the preview endpoint (`agora-feature: fish-audio`). Stopping an agent not held in memory goes through `create_preview_session_clients` because `client.stop_agent()` only reaches production. The FastAPI sample now uses `AsyncAgora` so the request path matches the local Agora guidance for async frameworks.

### 2. Install Dependencies

**Option A: Using Virtual Environment (Recommended)**
```bash
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**Option B: Global Installation (Not Recommended)**
```bash
pip install -r requirements.txt
```

### 3. Start Service

```bash
# If using virtual environment, make sure it's activated first
python src/server.py
```

The service will start on port 8000 (or the port specified in `.env`).

## How This Fits The Repo

- Full-stack local development: run `bun run dev` from the repo root. The browser still calls Next `/api/*`, and Next rewrites those requests to this FastAPI service.
- Module-local backend work: use the commands in this README when you only need to run or inspect the Python service itself.
- Deployment: this Python service is required because the web app only forwards API requests through `AGENT_BACKEND_URL`.

### 4. Test API

```bash
# Test config generation
curl http://localhost:8000/get_config

# Test agent start
curl -X POST http://localhost:8000/startAgent \
  -H "Content-Type: application/json" \
  -d '{"channelName": "test_channel", "rtcUid": 123456, "userUid": 789012}'

# Test agent stop (use agent_id from start response)
curl -X POST http://localhost:8000/stopAgent \
  -H "Content-Type: application/json" \
  -d '{"agentId": "your_agent_id"}'
```

## Turn detection (VAD)

Fish's own turn detection is the default: unset or empty `FISH_TURN_DETECTION` (and `server_vad`) sends `mllm.turn_detection: {"mode":"server_vad"}`, so Fish decides turns itself. Set `FISH_TURN_DETECTION=agora` in `server/.env` to send `{"mode":"agora_vad"}` (Agora VAD) instead. Any other value fails at startup. Fish's realtime API ignores `threshold`, `silence_duration_ms` and `prefix_padding_ms` (it applies only `eagerness`, `create_response`, `interrupt_response`), so no `server_vad_config` is sent. The server logs one line per agent start, for example `turn_detection: server_vad {}`. Restart the server after changing the value.

## API Endpoints

- `GET /get_config` - Generate connection configuration
- `POST /startAgent` - Start an agent
- `POST /stopAgent` - Stop an agent

`/get_config` now issues one-hour RTC plus RTM tokens. The web client renews both before expiry, matching the reference Next.js session model.

The repo-level `bun run verify:local:fastapi` check exercises this FastAPI app through the Next proxy path, but it swaps in a fake agent implementation so route wiring can be verified without depending on a live agent start.

## Requirements

- Python >= 3.10
- Dependencies listed in `requirements.txt`

## SDK

This project uses `agora-agents` (import `agora_agent`):
- Package: `agora_agent`
- Agent builder: `agora_agent.agentkit.Agent` with fluent `.with_mllm()` API
- Vendor: `FishAudioRealtime` from `agora_agent.agentkit.vendors` (Fish Realtime-1 Mini)
- Installed from PyPI: `agora-agents>=2.17.0,<3.0.0` in `requirements.txt`
- Token: `agora_agent.agentkit.token.generate_convo_ai_token`
