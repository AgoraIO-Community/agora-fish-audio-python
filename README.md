# agora-fish-audio-python

A voice agent on Fish Audio Realtime-1 Mini (`realtime-1-mini`), a speech-to-speech model. A Next.js voice client talks to a FastAPI backend that starts the agent with the Agora Python Agent SDK (`FishAudioRealtime`). You talk, the agent hears your audio and answers in the Fish voice you pick, and the UI shows live transcripts, agent state and latency metrics.

This version uses the Agora Agents Python SDK v3 (`agora-agents==3.0.0b1`, pinned exactly in `server/requirements.txt`, so pip installs the pre-release). Fish Realtime is an early access (EAP) provider: each start is an ephemeral session, and the SDK adds the `agora-feature: fish-audio` header for you, so there is nothing extra to configure. Your Agora project must be entitled to the Fish Audio early access feature. The [`v2`](https://github.com/AgoraIO-Community/agora-fish-audio-python/tree/v2) branch keeps the SDK v2 version (`agora-agents>=2.17.0,<3.0.0`).

## Requirements

- Python 3.10+, [Bun](https://bun.sh), and Node.js 22+
- The [Agora CLI](https://github.com/AgoraIO/cli)
- An Agora project with an App ID and App Certificate ([Agora Console](https://console.agora.io)), with Conversational AI enabled
- A Fish Audio API key and a Fish voice ID ([fish.audio](https://fish.audio))

## Quick start

Install the CLI and sign in (skip if `agora` is already on your PATH):

```bash
curl -fsSL https://raw.githubusercontent.com/AgoraIO/cli/main/install.sh | sh -s -- --add-to-path
agora login
```

Create the project. This clones the repo and writes `server/.env` with your Agora App ID and certificate:

```bash
agora init my-fish-agent --recipe agora-fish-audio-python
cd my-fish-agent
```

Add your Fish key and voice ID to `server/.env`:

```bash
FISH_AUDIO_API_KEY=your_fish_audio_api_key
FISH_AUDIO_VOICE_ID=2321552f1b0d4120b89e59a108bfa9d7
```

Install and run:

```bash
bun run setup
bun run dev            # FastAPI on :8000, Next.js on :3000
```

Open [http://localhost:3000](http://localhost:3000) and click **Start conversation**.

### Manual setup

1. `git clone https://github.com/AgoraIO-Community/agora-fish-audio-python` and `cd agora-fish-audio-python`
2. `cp server/.env.example server/.env`
3. `agora project env write server/.env` (run `agora project use <project>` first, or pass `--project <name-or-id>`), or `agora quickstart env write .`
4. Fill in `FISH_AUDIO_API_KEY` and `FISH_AUDIO_VOICE_ID` in `server/.env`.

Run `cp` first: `agora project env write` on a clone without an env file writes only the two Agora keys and no Fish lines.

Then run `bun run setup` and `bun run dev`.

## Environment variables

The backend reads `server/.env` (loaded in `server/src/server.py`).

| Variable | Required | Default | Description |
| --- | :---: | :---: | --- |
| `AGORA_APP_ID` | yes | | Agora App ID |
| `AGORA_APP_CERTIFICATE` | yes | | Agora App Certificate. Server only. |
| `FISH_AUDIO_API_KEY` | yes | | Fish Audio API key. Server only. |
| `FISH_AUDIO_VOICE_ID` | yes | | A 32-hex Fish Voice Library ID, for example Reese `2321552f1b0d4120b89e59a108bfa9d7`. Pick one from the voice library at [fish.audio](https://fish.audio). |
| `FISH_TURN_DETECTION` | no | `server_vad` | `server_vad` uses Fish's own turn-taking. `agora` uses Agora VAD (`agora_vad`). Any other value fails startup. |
| `PORT` | no | `8000` | FastAPI port. |
| `AGENT_BACKEND_URL` | deploy only | | URL the Next.js app rewrites `/api/*` to. The dev scripts set it for you. |

## How it works

1. The browser calls `/api/get_config`. FastAPI returns the App ID, one RTC+RTM token for a concrete user UID, a channel name and the agent UID.
2. The browser joins the RTC channel, logs in to RTM and publishes the microphone.
3. The browser calls `/api/startAgent`. FastAPI builds the agent (prompt and greeting on the agent, `FishAudioRealtime` as its realtime model) and starts it as an ephemeral session (`POST /v1/projects/{appid}/sessions/ephemeral`). The response's `agent_id` is the session ID.
4. Transcripts and agent state arrive in the browser over RTM. Your transcript appears once per completed turn; the agent's transcript streams per sentence.
5. On hang-up the browser calls `/api/stopAgent` with the agent ID. Stopping a session that has already ended succeeds.

## Muting and turn detection

Muting sends about 1.5 s of silence before it releases the microphone. Fish's server-side turn detection (`server_vad`, the default) decides that you are done speaking from the pause it hears, and stopping the track instantly leaves the turn open, so the agent never answers if you mute mid-sentence. The delay is `MUTE_RELEASE_DELAY_MS` in [`web/src/components/ConversationComponent.tsx`](./web/src/components/ConversationComponent.tsx). Agora VAD (`FISH_TURN_DETECTION=agora`) does not depend on this.

## Verify

```bash
(cd server && venv/bin/python -m pytest -q tests)
bun run verify:backend
bun run verify:web
bun run verify:local:fastapi
bun run verify:web:proxy
```

These run without cloud credentials. The backend tests drive the real SDK through an httpx mock transport and assert the exact v3 requests; `(cd server && venv/bin/python -m pytest -k dry_run -s tests)` prints the resolved start request body. For a real session, start the app with valid credentials and confirm the agent greets you and transcripts appear. If the agent does not join, run `agora project doctor --deep`. A 400 or 403 from the start request usually means the project is not entitled to the Fish Audio early access feature.

## Deploy

Deploy `web/` as a Next.js app and `server/` as a reachable Python service. Set `AGENT_BACKEND_URL` in the web deployment to the public FastAPI URL, and keep `AGORA_APP_CERTIFICATE` and `FISH_AUDIO_API_KEY` on the server.

See [ARCHITECTURE.md](./ARCHITECTURE.md), [AGENTS.md](./AGENTS.md), and the [recipe guide](./docs/ai/RECIPE.md) for the request flow and extension points. Licensed under [MIT](./LICENSE).
