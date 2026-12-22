# Test results

Verification record, 2026-12-14.

- Recipe: `agora-fish-audio-python`
- SDK: Python `agora-agents 2.17.0` (PyPI)
- Agora CLI: 0.2.10

## Automated checks

| Command | Result |
| --- | --- |
| `venv/bin/python -m pytest -q tests` | pass (22 passed; run in `server/`) |
| `bun run verify:backend` | pass |
| `bun run verify:web` | pass |
| `bun run lint` (in `web/`) | pass |

## Agora CLI setup

- `agora init <dir> --recipe agora-fish-audio-python` was verified against a local stand-in for the recipes catalog API (`AGORA_RECIPES_BASE_URL`). It cloned the repo, wrote `server/.env` with the Agora App ID and certificate, and kept the Fish placeholders.
- `cp server/.env.example server/.env` followed by `agora project env write server/.env` was verified on a fresh clone: it updates the Agora keys in place and keeps the Fish lines.
- `agora project env write server/.env` on a clone without an existing env file writes only the two Agora keys, so copy the example first.
- `agora quickstart env write .` was verified on a fresh clone: it seeds the env file from the example and keeps the Fish lines.

## Live session

Manual browser test on 2026-12-14 against the published SDK, with a real microphone and Fish Audio Realtime-1 Mini (`server_vad`).

- Agent start, greeting, two-way conversation, caller and agent transcripts, latency metrics and stop: passed.
- Mute during an utterance: with the original immediate `setEnabled(false)`, the turn stayed open under `server_vad` and closed under `agora_vad`. With silence for 1.5 s before releasing the mic, the turn closes under `server_vad` and the browser's mic indicator turns off: passed.

## 2026-12-22: SDK v3

The backend moved to `agora-agents==3.0.0b1` (ephemeral sessions, `agora-feature: fish-audio` added by the SDK). `server/tests/test_agent.py` now asserts the exact v3 requests through an httpx mock transport; the backend tests pass on Python 3.10 and 3.13. The entries above record the SDK v2 version, which the `v2` branch keeps.
