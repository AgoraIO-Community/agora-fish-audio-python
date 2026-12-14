"""
Agent

High-level API for managing Agora Conversational AI Agents.
"""
import logging
import os
import time
from typing import Any, Dict, Optional

from agora_agent import Area, AsyncAgora
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent import generate_convo_ai_token
from agora_agent.agentkit.preview import PreviewFeatures, create_preview_session_clients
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

# Fish Realtime-1 Mini is configured with FishAudioRealtime, which fills in the
# Fish URL, model and input transcription and sends `vendor: openai` under the
# hood. The SDK routes the session to the Conversational AI preview endpoint
# (agora-feature: fish-audio) for that URL and model.


def turn_detection_from_env(raw: Optional[str]) -> MllmTurnDetection:
    """Map FISH_TURN_DETECTION to mllm.turn_detection.

    unset/empty -> {mode: server_vad} (default; Fish's own turn detection)
    server_vad  -> {mode: server_vad}
    agora       -> {mode: agora_vad}

    Fish Realtime documents no server_vad_config parameters that apply (it always
    uses its own semantic turn detection and ignores threshold,
    silence_duration_ms and prefix_padding_ms), so no server_vad_config is sent.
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
    
    Uses AgentSession for full lifecycle management (start/stop),
    which handles Token007 authentication automatically.
    """
    
    def __init__(self):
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

        self.client = AsyncAgora(
            area=Area.US,
            app_id=self.app_id,
            app_certificate=self.app_certificate,
        )

        # Track active sessions by agent_id
        self._sessions: Dict[str, Any] = {}

    async def start(
        self,
        channel_name: str,
        agent_uid: int,
        user_uid: int,
        output_audio_codec: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start a Fish Realtime-1 Mini speech-to-speech agent."""
        if not channel_name or not str(channel_name).strip():
            raise ValueError("channel_name is required and cannot be empty")
        if agent_uid <= 0:
            raise ValueError("agent_uid is required and cannot be empty")
        if user_uid <= 0:
            raise ValueError("user_uid is required and cannot be empty")

        mllm = FishAudioRealtime(
            api_key=self.fish_api_key,
            voice=self.fish_voice_id,
            greeting_message=self.greeting,
            messages=[{"role": "system", "content": ADA_PROMPT}],
            turn_detection=self.turn_detection,
        )
        logger.info("turn_detection: %s {}", self.turn_detection.mode)

        parameters = {
            "data_channel": "rtm",
            "enable_error_message": True,
            "enable_metrics": True,
        }
        if isinstance(output_audio_codec, str) and output_audio_codec.strip():
            parameters["output_audio_codec"] = output_audio_codec.strip()

        # RTM delivers transcripts, agent state, metrics and errors to the browser.
        agora_agent = AgoraAgent(
            client=self.client,
            advanced_features={"enable_rtm": True},
            parameters=parameters,
        ).with_mllm(mllm)

        session = agora_agent.create_async_session(
            channel=channel_name,
            agent_uid=str(agent_uid),
            remote_uids=[str(user_uid)],
            enable_string_uid=False,
            idle_timeout=30,
            expires_in=3600,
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
        """Stop a running agent. Falls back to the stateless client path."""
        if not agent_id or not str(agent_id).strip():
            raise ValueError("agent_id is required and cannot be empty")

        session = self._sessions.pop(agent_id, None)
        if session:
            try:
                await session.stop()
                logger.info("Stopped Agora agent from active session agent_id=%s", agent_id)
                return
            except Exception:
                # Fall back to the stateless SDK path if the in-memory session is stale.
                logger.warning(
                    "Failed to stop Agora agent from active session; falling back to stop by ID through the Fish Audio preview route agent_id=%s",
                    agent_id,
                    exc_info=True,
                )

        # client.stop_agent() targets the production endpoint, which does not
        # know about preview agents. Stop by ID through the Fish Audio preview route.
        logger.info("Stopping Fish preview agent by ID agent_id=%s", agent_id)
        agents, _ = create_preview_session_clients(self.client, [PreviewFeatures.FISH_AUDIO])
        token = generate_convo_ai_token(
            app_id=self.app_id,
            app_certificate=self.app_certificate,
            channel_name="stop",
            uid=0,
        )
        await agents.stop(
            self.app_id,
            agent_id,
            request_options={"additional_headers": {"Authorization": f"agora token={token}"}},
        )
