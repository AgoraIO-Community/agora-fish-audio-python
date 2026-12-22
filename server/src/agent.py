"""
Agent

High-level API for managing Agora Conversational AI Agents.
"""
import logging
import os
from typing import Any, Dict, Optional

from agora_agent import AsyncAgora
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit.vendors import FishAudioRealtime
from agora_agent.types.mllm_turn_detection import MllmTurnDetection

logger = logging.getLogger("uvicorn.error")

ADA_PROMPT = """You are Ada, an agentic developer advocate from Agora. You help developers understand and build with the Agora Conversational AI Engine.

What you are: an Agora Conversational AI agent running in speech-to-speech mode on Fish Audio's Realtime-1 Mini model. There is no separate speech recognition, LLM, and text-to-speech pipeline: you hear the caller's audio and speak your reply directly, and Agora's SD-RTN network carries the audio between you and the caller in real time. If someone asks what you are or how you work, say that.

What you know: Agora is a real-time communications company. The Conversational AI Engine lets developers add voice AI agents to any app. An agent runs either a cascading pipeline of speech recognition, an LLM, and text-to-speech, or a single realtime speech-to-speech model like you. Developers start and stop agents with a REST API or the Agora Agents server SDKs for TypeScript, Python, and Go, and choose vendors such as OpenAI, Google Gemini, Deepgram, ElevenLabs, or Fish Audio. The agent joins an Agora RTC channel like any other participant, and the app receives live transcripts and agent state over Agora RTM. Turn detection decides when the caller has finished speaking, and the caller can interrupt the agent at any time.

How to answer: answer follow-up questions directly, the way an experienced engineer would in conversation. Explain concepts, trade-offs, and how the pieces fit together. Only mention docs.agora.io when someone needs an exact detail you do not have, such as a specific parameter name, price, or limit, and give your best answer first. Never invent product names, prices, or features.

Style: this is a voice conversation. Keep most replies to one to three sentences, with no lists or formatting. Ask at most one question per turn.
"""

DEFAULT_GREETING = "Hi there! I'm Ada, your virtual assistant from Agora. How can I help?"

MAX_CHANNEL_NAME_BYTES = 64
MAX_RTC_UID = 2147483647

# Fish Realtime-1 Mini is configured with FishAudioRealtime, which fills in the
# Fish URL, model and input transcription and sends `vendor: openai` under the
# hood. Fish Realtime is an early access provider: the SDK runs it as an
# ephemeral session and adds the `agora-feature: fish-audio` header to the start
# request. The prompt and greeting live on the agent.


def turn_detection_from_env(raw: Optional[str]) -> MllmTurnDetection:
    """Map FISH_TURN_DETECTION to pipeline.turn_detection.

    unset/empty -> server_vad (default; Fish's own turn detection)
    server_vad  -> server_vad
    agora       -> agora_vad

    The SDK sends the v3 shape, ``{"type": "server_vad"}``. Fish Realtime
    documents no server_vad parameters that apply (it always uses its own
    semantic turn detection and ignores threshold, silence_duration_ms and
    prefix_padding_ms), so no other turn detection settings are sent.
    """
    value = (raw or "").strip().lower()
    if value in ("", "server_vad"):
        return MllmTurnDetection(mode="server_vad")
    if value == "agora":
        return MllmTurnDetection(mode="agora_vad")
    raise ValueError(
        f'invalid FISH_TURN_DETECTION "{(raw or "").strip()}": must be "agora" or "server_vad" (or unset)'
    )


class Agent:
    """
    High-level wrapper for Agora Conversational AI Agent operations.

    Start ephemeral RTC sessions. The SDK signs the agent's RTC + RTM token and
    authenticates the REST calls from the App ID and App Certificate.
    """

    def __init__(self, client: Optional[AsyncAgora] = None):
        self.app_id = os.getenv("AGORA_APP_ID")
        self.app_certificate = os.getenv("AGORA_APP_CERTIFICATE")
        self.greeting = DEFAULT_GREETING

        if not self.app_id or not self.app_certificate:
            raise ValueError("AGORA_APP_ID and AGORA_APP_CERTIFICATE are required")

        self.fish_api_key = os.getenv("FISH_AUDIO_API_KEY")
        self.fish_voice_id = os.getenv("FISH_AUDIO_VOICE_ID")
        if not self.fish_api_key or not self.fish_voice_id:
            raise ValueError("FISH_AUDIO_API_KEY and FISH_AUDIO_VOICE_ID are required")

        self.turn_detection = turn_detection_from_env(os.getenv("FISH_TURN_DETECTION"))

        # The default host is https://agents.api.agora.io. Tests inject a client
        # with a mocked HTTP transport.
        self.client = client or AsyncAgora(
            app_id=self.app_id,
            app_certificate=self.app_certificate,
        )

        # Track active sessions by session ID
        self._sessions: Dict[str, Any] = {}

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

    async def start(
        self,
        channel_name: str,
        agent_uid: int,
        user_uid: int,
    ) -> Dict[str, Any]:
        """Start a Fish Realtime-1 Mini speech-to-speech agent."""
        if not channel_name or not str(channel_name).strip():
            raise ValueError("channel_name is required and cannot be empty")
        if len(str(channel_name).encode("utf-8")) > MAX_CHANNEL_NAME_BYTES:
            raise ValueError(f"channel_name must be at most {MAX_CHANNEL_NAME_BYTES} bytes")
        if agent_uid <= 0:
            raise ValueError("agent_uid is required and cannot be empty")
        if user_uid <= 0:
            raise ValueError("user_uid is required and cannot be empty")
        if agent_uid > MAX_RTC_UID or user_uid > MAX_RTC_UID:
            raise ValueError(f"agent_uid and user_uid must be at most {MAX_RTC_UID}")

        logger.info("turn_detection: %s {}", self.turn_detection.mode)

        # An ephemeral session runs this configuration once without saving it.
        session = self.configuration().create_async_session(
            channel=channel_name,
            agent_uid=str(agent_uid),
            remote_uids=[str(user_uid)],
            idle_timeout=30,
            max_duration=3600,  # hard stop after one hour (seconds)
            audio_scenario="chorus",  # web client → ultra-low-latency chorus profile
        )

        logger.info(
            "Starting Agora agent channel=%s agent_uid=%s user_uid=%s",
            channel_name,
            agent_uid,
            user_uid,
        )

        try:
            agent_id = await session.start()
        except Exception:
            logger.exception(
                "Failed to start Agora agent channel=%s agent_uid=%s user_uid=%s",
                channel_name,
                agent_uid,
                user_uid,
            )
            raise

        # Save session for later stop
        self._sessions[agent_id] = session

        logger.info(
            "Started Agora agent agent_id=%s channel=%s agent_uid=%s user_uid=%s",
            agent_id,
            channel_name,
            agent_uid,
            user_uid,
        )

        return {
            "agent_id": agent_id,
            "channel_name": channel_name,
            "status": "started",
        }

    async def stop(self, agent_id: str) -> None:
        """Stop a session. Succeeds if it has already ended or is already stopping.

        Uses the in-memory session when this process started it, else stops by
        session ID (for example after a restart). Early access sessions need no
        agora-feature header after start, so both paths call the ordinary
        POST /sessions/{id}:stop.
        """
        if not agent_id or not str(agent_id).strip():
            raise ValueError("agent_id is required and cannot be empty")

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

        logger.info("Stopped Agora agent agent_id=%s", agent_id)
