# Deep Dives Index

| Document                                              | Summary                                                                          | Load When                                                          |
| ----------------------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| [from_scratch_bootstrap.md](from_scratch_bootstrap.md) | Implementation map for recreating the Python-backed Fish Audio recipe            | Implementing a new baseline repo from this recipe                  |
| [managed_agent_config.md](managed_agent_config.md)    | Fish Realtime MLLM chain in `server/src/agent.py`: vendor, async session options             | Changing prompt / model / voice or the Fish wiring      |
| [session_lifecycle.md](session_lifecycle.md)          | Browser orchestration of `getConfig` + `startAgent`, RTC + RTM, token renewal     | Touching client-side join, renewal, or mid-call control            |
| [verification_scripts.md](verification_scripts.md)    | What each `web/scripts/*.ts` harness asserts and how to extend it                 | Adding a route, changing the proxy boundary, or debugging `verify` |
