# 01 Setup

> Local environment for the two-process Python + Next.js recipe: prerequisites, env vars, and verification commands wired through the root `package.json` and `web/scripts/`.

## Prerequisites

- **Python** ≥ 3.10 (README + `server/README.md`).
- **bun** as the JS toolchain (root `package.json` scripts and root `bun.lock`).
- **pip** + `venv` for Python dependencies. `pyproject.toml` mirrors `server/requirements.txt` for uv users.
- Agora project with App ID + App Certificate, entitled to the Fish Audio early access feature.

## Install

```bash
bun install                # JS deps for the workspace, including web/
cd server
python3 -m venv venv       # canonical name; matches package.json scripts
source venv/bin/activate
pip install -r requirements.txt
```

Or use the orchestrated flow:

```bash
bun run setup
# runs: setup:env → setup:backend → setup:frontend → setup:done
```

`setup:env` preserves a configured `server/.env`, copies a legacy `server/.env.local` to `server/.env` when needed, or seeds `server/.env` from `server/.env.example`. If the seeded file has both example values and a CLI version writes valid credentials to the legacy path, `setup:env` and `doctor:local` copy those credentials into `server/.env`. The completion message omits the credential-writing command when the resulting file has non-placeholder Agora credentials. `setup:backend` recreates `server/venv`, upgrades pip, and installs `requirements.txt`. `setup:frontend` runs `bun install`. `setup:deps` exists for `bun run dev:check`, not for `bun run setup`.

> The package.json scripts use `server/venv/` (no leading dot). `bun run dev:backend` activates `server/venv` and runs `python src/server.py` from inside `server/`. If you create the venv under a different name you'll need to adjust the scripts or symlink.

### Manual setup (without `agora init`)

1. `git clone https://github.com/AgoraIO-Community/agora-fish-audio-python` and `cd agora-fish-audio-python`
2. `cp server/.env.example server/.env`
3. `agora project env write server/.env` (run `agora project use <project>` first, or pass `--project <name-or-id>`), or `agora quickstart env write .`
4. Fill in `FISH_AUDIO_API_KEY` and `FISH_AUDIO_VOICE_ID` in `server/.env`.

Run `cp` first: `agora project env write` on a clone without an env file writes only the two Agora keys and no Fish lines.

## Environment Variables

`server/.env.example`:

```
AGORA_APP_ID=your_agora_app_id
AGORA_APP_CERTIFICATE=your_agora_app_certificate
FISH_AUDIO_API_KEY=your_fish_audio_api_key
FISH_AUDIO_VOICE_ID=your_fish_audio_voice_id
PORT=8000
# FISH_TURN_DETECTION=agora
```

| Variable                 | Process              | Required | Notes                                                                 |
| ------------------------ | -------------------- | -------- | --------------------------------------------------------------------- |
| `AGORA_APP_ID`           | Python (server)      | Yes      | Loaded by `Agent.__init__` via `os.environ`.                          |
| `AGORA_APP_CERTIFICATE`  | Python (server)      | Yes      | Server-only.                                                          |
| `FISH_AUDIO_API_KEY`     | Python (server)      | Yes      | Fish Audio API key. Server-only.                                      |
| `FISH_AUDIO_VOICE_ID`    | Python (server)      | Yes      | 32-hex Fish Voice Library ID.                                         |
| `FISH_TURN_DETECTION`    | Python (server)      | No       | Unset/`server_vad` (Fish turn-taking, default) or `agora` (Agora VAD). |
| `PORT`                   | Python (server)      | No       | Default `8000` (`server.py`).                                          |
| `AGENT_BACKEND_URL`      | Next build (web)     | Yes for rewrites | Empty/missing → no `/api/*` rewrites registered. Required by `web/scripts/doctor.ts`. |
| `NEXT_PUBLIC_AGENT_UID`  | Browser (web)        | No       | Optional UID override read in `ConversationComponent.tsx`.            |

## Python Dependencies

`server/requirements.txt`:

```
fastapi>=0.100.0
uvicorn>=0.20.0
requests>=2.31.0
python-dotenv>=1.0.0
agora-agents==3.0.0b1
# Enables httpx to route through a SOCKS proxy (e.g. all_proxy=socks5://...)
socksio>=1.0.0
```

The SDK is pinned exactly to `3.0.0b1` (v3), so pip installs this pre-release. The `v2` branch keeps the SDK v2 version (`agora-agents>=2.17.0,<3.0.0`). Test dependencies (`pytest`, `httpx`) are in `server/requirements-dev.txt`.

## Quick Commands

```bash
bun run dev                    # setup:env → setup:deps → concurrently {backend, frontend}
bun run dev:backend            # python3 server/src/server.py
bun run dev:frontend           # cd web && AGENT_BACKEND_URL=http://localhost:8000 bun run dev
bun run doctor                 # bun + node_modules sanity
bun run doctor:local           # adds python3 + server/.env + AGORA_* presence
bun run build                  # bun --filter web build
bun run verify                 # doctor + verify:web:api + verify:web:build
bun run verify:local           # doctor:local + verify:backend + verify:local:fastapi + verify:web:proxy + verify:web:build
bun run verify:backend         # py_compile of server/src/*.py
bun run verify:web:api         # web/scripts/verify-api-contracts.ts
bun run verify:web:proxy       # web/scripts/verify-local-proxy.ts
bun run verify:local:fastapi   # spawns server/scripts/run_fake_server.py
bun run clean                  # remove backend venv, node_modules, .next, web/dist
```

`cd web && bun run doctor` separately enforces `AGENT_BACKEND_URL` validity.

## Verification Safety

| Command                       | Live Agora? | Notes                                                |
| ----------------------------- | ----------- | ---------------------------------------------------- |
| `bun run doctor`              | No          | bun + node_modules sanity                            |
| `bun run doctor:local`        | No          | Adds python3 + env presence                          |
| `bun run verify:web:api`      | No          | Contract harness with mocked SDK                     |
| `bun run verify:web:proxy`    | No          | Static fake-server smoke                             |
| `bun run verify:local:fastapi`| No          | Boots `server/scripts/run_fake_server.py`            |
| `bun run verify:backend`      | No          | `py_compile` over server sources                     |
| `cd server && pytest`         | No          | Backend tests; real SDK over an httpx mock transport |
| `bun run verify:web:build`    | No          | `bun --filter web build`                             |
| `bun run dev`                 | Yes (for use) | Port binding blocked in many sandboxes              |

## Common Setup Failures

- `bun run doctor:local` fails on **"python3 not found"** → install Python ≥ 3.10.
- Doctor fails on missing or placeholder credentials in `server/.env` → run `cp server/.env.example server/.env` (if missing), then `agora project env write server/.env` or `agora quickstart env write .`.
- `cd web && bun run doctor` rejects empty/invalid `AGENT_BACKEND_URL` → ensure the URL is `http://` or `https://`.
- `verify:web:api` fails on a new route → extend `web/scripts/verify-api-contracts.ts` to cover it.

## Related Deep Dives

- [Verification Scripts](L2/verification_scripts.md) — Each `web/scripts/*.ts` harness explained.
