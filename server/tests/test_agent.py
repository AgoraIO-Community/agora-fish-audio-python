"""Agent env validation + Fish Realtime MLLM wiring (SDK session monkeypatched)."""
import asyncio
import sys

import pytest


def _fresh_agent_module():
    sys.modules.pop("agent", None)
    import agent

    return agent


@pytest.mark.parametrize("missing", ["AGORA_APP_ID", "AGORA_APP_CERTIFICATE", "FISH_AUDIO_API_KEY", "FISH_AUDIO_VOICE_ID"])
def test_agent_requires_env(fake_env, monkeypatch, missing):
    monkeypatch.delenv(missing, raising=False)
    agent = _fresh_agent_module()
    with pytest.raises(ValueError):
        agent.Agent()


def test_agent_constructs_with_full_env(fake_env):
    agent = _fresh_agent_module()
    instance = agent.Agent()
    assert instance.app_id == "0123456789abcdef0123456789abcdef"
    assert instance.client is not None


def test_start_wires_fish_realtime_and_returns_shape(fake_env, monkeypatch):
    agent = _fresh_agent_module()
    captured = {}

    class FakeSession:
        async def start(self):
            return "test-agent-id"

        async def stop(self):
            captured["stopped"] = True

    def fake_create_async_session(self, **kwargs):
        captured["mllm"] = self.mllm
        captured["advanced_features"] = self.advanced_features
        captured["parameters"] = self.parameters
        captured["channel"] = kwargs.get("channel")
        captured["remote_uids"] = kwargs.get("remote_uids")
        return FakeSession()

    from agora_agent.agentkit import Agent as AgoraAgent

    monkeypatch.setattr(AgoraAgent, "create_async_session", fake_create_async_session)

    instance = agent.Agent()
    result = asyncio.run(instance.start(channel_name="ch", agent_uid=111, user_uid=222))

    assert result == {
        "agent_id": "test-agent-id",
        "channel_name": "ch",
        "status": "started",
    }
    # Speech-to-speech: Fish Realtime via the OpenAI Realtime vendor, no cascade.
    mllm = captured["mllm"]
    assert mllm["vendor"] == "openai"
    assert mllm["url"] == "wss://api.fish.audio/v1/realtime"
    assert mllm["api_key"] == "fish-test-key"
    assert mllm["greeting_message"] == agent.DEFAULT_GREETING
    assert mllm["messages"] == [{"role": "system", "content": agent.ADA_PROMPT}]
    assert mllm["params"] == {
        "model": "realtime-1-mini",
        "voice": "fish-test-voice",
        "input_audio_transcription": {},
    }
    assert captured["advanced_features"] == {"enable_rtm": True}
    assert captured["parameters"]["data_channel"] == "rtm"
    assert captured["channel"] == "ch"
    assert captured["remote_uids"] == ["222"]


def test_start_validates_arguments(fake_env, monkeypatch):
    agent = _fresh_agent_module()
    from agora_agent.agentkit import Agent as AgoraAgent

    monkeypatch.setattr(AgoraAgent, "create_async_session", lambda self, **k: None)
    instance = agent.Agent()
    with pytest.raises(ValueError):
        asyncio.run(instance.start(channel_name="", agent_uid=1, user_uid=2))
    with pytest.raises(ValueError):
        asyncio.run(instance.start(channel_name="c", agent_uid=0, user_uid=2))


def test_stop_uses_active_session_then_falls_back(fake_env, monkeypatch):
    agent = _fresh_agent_module()

    class FakeSession:
        def __init__(self):
            self.stopped = False

        async def start(self):
            return "agent-xyz"

        async def stop(self):
            self.stopped = True

    session = FakeSession()
    from agora_agent.agentkit import Agent as AgoraAgent

    monkeypatch.setattr(AgoraAgent, "create_async_session", lambda self, **k: session)
    instance = agent.Agent()

    fallback_calls = []

    class FakePreviewAgents:
        async def stop(self, app_id, agent_id, request_options=None):
            fallback_calls.append((app_id, agent_id, request_options))

    seen_features = []

    def fake_create_preview_session_clients(client, features):
        seen_features.append(list(features))
        return FakePreviewAgents(), None

    monkeypatch.setattr(agent, "create_preview_session_clients", fake_create_preview_session_clients)

    async def production_stop(agent_id):
        raise AssertionError("client.stop_agent must not be used for preview agents")

    monkeypatch.setattr(instance.client, "stop_agent", production_stop)

    asyncio.run(instance.start(channel_name="ch", agent_uid=111, user_uid=222))
    asyncio.run(instance.stop("agent-xyz"))
    assert session.stopped is True
    assert fallback_calls == []

    asyncio.run(instance.stop("unknown-id"))
    assert seen_features == [[agent.PreviewFeatures.FISH_AUDIO]]
    assert len(fallback_calls) == 1
    app_id, stopped_id, options = fallback_calls[0]
    assert app_id == instance.app_id
    assert stopped_id == "unknown-id"
    assert options["additional_headers"]["Authorization"].startswith("agora token=")


def _started_mllm(agent, monkeypatch):
    captured = {}

    class FakeSession:
        async def start(self):
            return "id"

    def fake_create_async_session(self, **kwargs):
        captured["mllm"] = self.mllm
        return FakeSession()

    from agora_agent.agentkit import Agent as AgoraAgent

    monkeypatch.setattr(AgoraAgent, "create_async_session", fake_create_async_session)
    asyncio.run(agent.Agent().start(channel_name="ch", agent_uid=1, user_uid=2))
    return captured["mllm"]


def _td_json(mllm):
    import json

    return json.loads(mllm["turn_detection"].model_dump_json(exclude_none=True))


@pytest.mark.parametrize("value", [None, "", "   "])
def test_turn_detection_defaults_to_server_vad(fake_env, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("FISH_TURN_DETECTION", raising=False)
    else:
        monkeypatch.setenv("FISH_TURN_DETECTION", value)
    mllm = _started_mllm(_fresh_agent_module(), monkeypatch)
    assert _td_json(mllm) == {"mode": "server_vad"}


def test_turn_detection_agora(fake_env, monkeypatch):
    monkeypatch.setenv("FISH_TURN_DETECTION", "agora")
    mllm = _started_mllm(_fresh_agent_module(), monkeypatch)
    assert _td_json(mllm) == {"mode": "agora_vad"}


def test_turn_detection_server_vad(fake_env, monkeypatch):
    # Fish documents no server_vad params that apply: no config, extra env ignored.
    monkeypatch.setenv("FISH_TURN_DETECTION", " Server_VAD ")
    monkeypatch.setenv("FISH_VAD_SILENCE_DURATION_MS", "900")
    mllm = _started_mllm(_fresh_agent_module(), monkeypatch)
    assert _td_json(mllm) == {"mode": "server_vad"}


def test_turn_detection_invalid_value_is_error(fake_env, monkeypatch):
    monkeypatch.setenv("FISH_TURN_DETECTION", "semantic_vad")
    agent = _fresh_agent_module()
    with pytest.raises(ValueError, match="FISH_TURN_DETECTION"):
        agent.Agent()
