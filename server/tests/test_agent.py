"""Agent env validation, Fish Realtime-1 Mini wiring, and the exact v3 requests.

The start and stop tests drive the real SDK with an httpx MockTransport, so they
show the exact JSON the SDK would send, and where it would send it, without
calling Agora.
"""
import asyncio
import json
import sys

import httpx
import pytest

APP_ID = "0123456789abcdef0123456789abcdef"
BASE = f"https://agents.api.agora.io/v1/projects/{APP_ID}/sessions"


def _fresh_agent_module():
    sys.modules.pop("agent", None)
    import agent

    return agent


class Recorder:
    """Mocked Platform API: records requests and answers like the v3 API."""

    def __init__(self, stop_status=200, stop_reason=None):
        self.requests = []
        self.stop_status = stop_status
        self.stop_reason = stop_reason

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append(
            {
                "method": request.method,
                "url": str(request.url),
                "feature": request.headers.get("agora-feature"),
                "body": body,
            }
        )
        if str(request.url).endswith(":stop"):
            if self.stop_status != 200:
                return httpx.Response(self.stop_status, json={"reason": self.stop_reason, "detail": "stop"})
            return httpx.Response(200, json={"agent_session_id": "sess-1", "status": "stopping", "create_ts": 1})
        return httpx.Response(201, json={"agent_session_id": "sess-1", "status": "starting", "create_ts": 1})


def _agent_with(recorder):
    from agora_agent import AsyncAgora

    agent = _fresh_agent_module()
    client = AsyncAgora(
        app_id=APP_ID,
        app_certificate="fedcba9876543210fedcba9876543210",
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(recorder)),
    )
    return agent, agent.Agent(client=client)


def _start(recorder=None):
    recorder = recorder or Recorder()
    agent, instance = _agent_with(recorder)
    result = asyncio.run(instance.start(channel_name="ch", agent_uid=111, user_uid=222))
    assert result == {"agent_id": "sess-1", "channel_name": "ch", "status": "started"}
    starts = [r for r in recorder.requests if r["url"].endswith("/ephemeral")]
    assert len(starts) == 1
    return agent, instance, starts[0]


@pytest.mark.parametrize("missing", ["AGORA_APP_ID", "AGORA_APP_CERTIFICATE", "FISH_AUDIO_API_KEY", "FISH_AUDIO_VOICE_ID"])
def test_agent_requires_env(fake_env, monkeypatch, missing):
    monkeypatch.delenv(missing, raising=False)
    agent = _fresh_agent_module()
    with pytest.raises(ValueError):
        agent.Agent()


def test_agent_constructs_with_full_env(fake_env):
    agent = _fresh_agent_module()
    instance = agent.Agent()
    assert instance.app_id == APP_ID
    assert instance.client is not None


def test_start_sends_ephemeral_session_with_feature_header(fake_env):
    agent, _, start = _start()

    # Early access provider: an ephemeral session plus the SDK's feature header.
    assert start["method"] == "POST"
    assert start["url"] == f"{BASE}/ephemeral"
    assert start["feature"] == "fish-audio"

    body = start["body"]
    assert body["agent"]["instructions"] == agent.ADA_PROMPT
    assert body["agent"]["greeting"] == {"mode": "text", "text": agent.DEFAULT_GREETING}
    pipeline = body["agent"]["pipeline"]
    assert pipeline["mode"] == "realtime"
    for stage in ("stt", "llm", "tts"):
        assert stage not in pipeline
    assert pipeline["mllm"] == {
        "vendor": "openai",
        "url": "wss://api.fish.audio/v1/realtime",
        "model": "realtime-1-mini",
        "credential": {"mode": "byok", "fields": {"api_key": "fish-test-key"}},
        "params": {"voice": "fish-test-voice", "input_audio_transcription": {}},
    }
    assert pipeline["turn_detection"] == {"type": "server_vad"}
    assert body["lifecycle"] == {"idle_timeout_ms": 30000, "max_duration_ms": 3600000}
    transport = body["transport"]
    assert transport["type"] == "rtc"
    assert transport["channel"] == "ch"
    assert transport["uid"] == "111"
    assert transport["subscribe_uids"] == ["222"]
    assert transport["audio_scenario"] == "chorus"

    # v2-only fields must not reach the v3 API.
    raw = json.dumps(body)
    for field in ("properties", "advanced_features", "enable_rtm", "data_channel", "enable_metrics",
                  "enable_error_message", "enable_string_uid", "expires_in", "mllm_direct_audio",
                  "greeting_message", "output_audio_codec"):
        assert f'"{field}"' not in raw, field
    # v3 instructions must not contain angle-bracket tags.
    assert "<" not in agent.ADA_PROMPT and ">" not in agent.ADA_PROMPT


def test_dry_run_start_body(fake_env, capsys):
    """Print the resolved start request. Run with: pytest -k dry_run -s"""
    _, _, start = _start()
    body = dict(start["body"])
    body["transport"] = {**body["transport"], "token": "<redacted>"}
    print(f"POST {start['url']}\nagora-feature: {start['feature']}\n{json.dumps(body, indent=2)}")


def test_start_validates_arguments(fake_env):
    recorder = Recorder()
    _, instance = _agent_with(recorder)
    for kwargs, message in [
        ({"channel_name": "", "agent_uid": 1, "user_uid": 2}, "channel_name is required"),
        ({"channel_name": "c", "agent_uid": 0, "user_uid": 2}, "agent_uid is required"),
        ({"channel_name": "c", "agent_uid": 1, "user_uid": 0}, "user_uid is required"),
        ({"channel_name": "c" * 65, "agent_uid": 1, "user_uid": 2}, "64 bytes"),
        ({"channel_name": "c", "agent_uid": 2147483648, "user_uid": 2}, "2147483647"),
        ({"channel_name": "c", "agent_uid": 1, "user_uid": 2147483648}, "2147483647"),
    ]:
        with pytest.raises(ValueError, match=message):
            asyncio.run(instance.start(**kwargs))
    assert recorder.requests == []


def test_stop_uses_session_then_session_id(fake_env):
    recorder = Recorder()
    _, instance, _ = _start(recorder)
    # In-memory handle.
    asyncio.run(instance.stop("sess-1"))
    # No handle (for example after a restart): stop by session ID.
    asyncio.run(instance.stop("other-session"))
    stops = [r for r in recorder.requests if r["url"].endswith(":stop")]
    assert [(r["method"], r["url"]) for r in stops] == [
        ("POST", f"{BASE}/sess-1:stop"),
        ("POST", f"{BASE}/other-session:stop"),
    ]


@pytest.mark.parametrize("status,reason", [(409, "TaskNotRunning"), (404, "TaskNotFound")])
def test_stop_of_a_stopped_session_succeeds(fake_env, status, reason):
    _, instance = _agent_with(Recorder(stop_status=status, stop_reason=reason))
    asyncio.run(instance.stop("gone"))


def test_stop_reports_real_failures(fake_env):
    _, instance = _agent_with(Recorder(stop_status=500, stop_reason="InternalError"))
    with pytest.raises(Exception):
        asyncio.run(instance.stop("sess-1"))


def test_stop_requires_agent_id(fake_env):
    _, instance = _agent_with(Recorder())
    with pytest.raises(ValueError, match="agent_id is required"):
        asyncio.run(instance.stop(""))


def _turn_detection(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("FISH_TURN_DETECTION", raising=False)
    else:
        monkeypatch.setenv("FISH_TURN_DETECTION", value)
    _, _, start = _start()
    return start["body"]["agent"]["pipeline"]["turn_detection"]


@pytest.mark.parametrize("value", [None, "", "   ", " Server_VAD "])
def test_turn_detection_defaults_to_server_vad(fake_env, monkeypatch, value):
    # Fish documents no server_vad params that apply: no other settings are sent.
    monkeypatch.setenv("FISH_VAD_SILENCE_DURATION_MS", "900")
    assert _turn_detection(monkeypatch, value) == {"type": "server_vad"}


def test_turn_detection_agora(fake_env, monkeypatch):
    assert _turn_detection(monkeypatch, "agora") == {"type": "agora_vad"}


def test_turn_detection_invalid_value_is_error(fake_env, monkeypatch):
    monkeypatch.setenv("FISH_TURN_DETECTION", "semantic_vad")
    agent = _fresh_agent_module()
    with pytest.raises(ValueError, match="FISH_TURN_DETECTION"):
        agent.Agent()
