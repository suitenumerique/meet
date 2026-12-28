"""Multi user transcription agent."""

import asyncio
import contextlib
import logging
import os

from dotenv import load_dotenv
from lasuite.plugins import kyutai
from livekit import api, rtc
from livekit.agents import (
    Agent,
    AgentSession,
    AutoSubscribe,
    JobContext,
    JobProcess,
    JobRequest,
    RoomIO,
    TurnHandlingOptions,
    WorkerOptions,
    WorkerPermissions,
    cli,
    utils,
)
from livekit.agents import (
    room_io as lk_room_io,
)
from livekit.plugins import deepgram, silero

import nemotron_stt
import voxtral_vllm_stt
from observability import configure_sentry, set_job_context
from tasks import done_callback

load_dotenv()

logger = logging.getLogger("transcriber")

TRANSCRIBER_AGENT_NAME = os.getenv("TRANSCRIBER_AGENT_NAME", "multi-user-transcriber")
STT_PROVIDER = os.getenv("STT_PROVIDER", "deepgram")
ENABLE_SILERO_VAD = os.getenv("ENABLE_SILERO_VAD", "true").lower() == "true"

STT_PROVIDERS = ("deepgram", "kyutai", "voxtral-vllm", "nemotron")

SESSION_DRAIN_TIMEOUT_S = 15.0
SUBTITLE_IDLE_TIMEOUT_S = float(os.getenv("SUBTITLE_IDLE_TIMEOUT_S", "30"))
TRANSCRIBER_RESERVATION_S = 60.0
_transcriber_reservations: dict[str, float] = {}


def validate_configuration() -> None:
    """Fail at startup, not in every room, on settings no session can run with."""
    if STT_PROVIDER not in STT_PROVIDERS:
        raise ValueError(
            f"Unknown STT_PROVIDER: {STT_PROVIDER} (one of {', '.join(STT_PROVIDERS)})"
        )
    if STT_PROVIDER == "nemotron":
        if not ENABLE_SILERO_VAD:
            raise ValueError(
                "STT_PROVIDER=nemotron needs ENABLE_SILERO_VAD=true: the agent "
                "finds the utterances with it, and sends the server speech only"
            )
        nemotron_stt.Options.from_env()


def create_stt_provider(vad: silero.VAD | None = None):
    """Create STT provider based on environment configuration.

    Args:
        vad: Shared, prewarmed VAD instance. Required in practice for
            voxtral-vllm (no server-side endpointing): if omitted, the plugin
            loads its own Silero model synchronously on the event loop, once
            per participant, freezing all active sessions for the duration.
            Nemotron needs it, to send only speech to the server.
    """
    if STT_PROVIDER == "deepgram":
        # Note: Not all Deepgram API parameters are supported by the LiveKit plugin
        # detect_language is NOT supported for real-time streaming
        # Use language="multi" instead for automatic multilingual support
        _stt_instance = deepgram.STT(
            model=os.getenv("DEEPGRAM_STT_MODEL", "nova-3"),
            language=os.getenv("DEEPGRAM_STT_LANGUAGE", "multi"),
        )
    elif STT_PROVIDER == "kyutai":
        _stt_instance = kyutai.STT(base_url=os.getenv("KYUTAI_STT_BASE_URL"))
    elif STT_PROVIDER == "voxtral-vllm":
        # The plugin resolves base_url / model / api_key from the environment.
        _stt_instance = voxtral_vllm_stt.STT(vad=vad)
    elif STT_PROVIDER == "nemotron":
        _stt_instance = nemotron_stt.STT(vad=vad)
    else:
        raise ValueError(f"Unknown STT_PROVIDER: {STT_PROVIDER}")

    return _stt_instance


def session_vad(vad: silero.VAD | None) -> silero.VAD | None:
    """Return the VAD a session runs itself, besides the one its STT may run.

    A Nemotron stream gates its audio with the VAD and reports where speech
    starts and ends: a second detector on the same audio would only cost CPU.
    """
    return None if STT_PROVIDER == "nemotron" else vad


def turn_handling(vad: silero.VAD | None) -> TurnHandlingOptions:
    """Return the turn handling of a session that only transcribes.

    Left unset, livekit-agents gives every session an audio end-of-turn model
    and, in dev mode, an interruption detector: they serve an agent that
    answers, which this one never does.
    """
    return {
        "turn_detection": "vad" if vad is not None else "stt",
        "interruption": {"enabled": False},
        "preemptive_generation": {"enabled": False},
    }


def audio_input_options() -> lk_room_io.AudioInputOptions:
    """Return how a participant's audio is read from the room.

    The pre-connect buffer is a single handler per room, for agents that
    answer one user: sessions sharing a room would fight over it. Nemotron
    takes 16 kHz, which the SDK resamples to natively.
    """
    if STT_PROVIDER == "nemotron":
        return lk_room_io.AudioInputOptions(
            sample_rate=nemotron_stt.SAMPLE_RATE, pre_connect_audio=False
        )
    return lk_room_io.AudioInputOptions(pre_connect_audio=False)


class Transcriber(Agent):
    """Create a transcription agent for a specific participant."""

    def __init__(self, *, participant_identity: str, vad: silero.VAD | None = None):
        """Init transcription agent."""
        stt = create_stt_provider(vad=vad)

        super().__init__(
            instructions="not-needed",
            stt=stt,
        )
        self.participant_identity = participant_identity


class MultiUserTranscriber:
    """Manage transcription sessions for multiple room participants."""

    def __init__(self, ctx: JobContext):
        """Init multi user transcription agent."""
        self.ctx = ctx
        self._sessions: dict[str, AgentSession] = {}
        self._starting: dict[str, asyncio.Task] = {}
        self._tasks: set[asyncio.Task] = set()
        self._idle_timer: asyncio.TimerHandle | None = None

    def start(self):
        """Start listening for participant connection events."""
        self.ctx.room.on("participant_connected", self.on_participant_connected)
        self.ctx.room.on("participant_disconnected", self.on_participant_disconnected)
        self.ctx.room.on("participant_attributes_changed", self.check_viewers)
        self.ctx.room.on("participant_disconnected", self.check_viewers)

    def check_viewers(self, *_):
        """Shut the agent down once nobody has displayed subtitles for a while."""
        has_viewers = any(
            p.attributes.get("subtitles") == "true"
            for p in self.ctx.room.remote_participants.values()
        )
        if has_viewers:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
        elif self._idle_timer is None:
            self._idle_timer = asyncio.get_running_loop().call_later(
                SUBTITLE_IDLE_TIMEOUT_S, self.ctx.shutdown, "no subtitle viewers"
            )

    async def aclose(self):
        """Close all sessions and cleanup resources."""
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        await utils.aio.cancel_and_wait(*self._tasks)

        await asyncio.gather(
            *[self._close_session(session) for session in self._sessions.values()]
        )

        self.ctx.room.off("participant_connected", self.on_participant_connected)
        self.ctx.room.off("participant_disconnected", self.on_participant_disconnected)
        self.ctx.room.off("participant_attributes_changed", self.check_viewers)
        self.ctx.room.off("participant_disconnected", self.check_viewers)

    def on_participant_connected(self, participant: rtc.RemoteParticipant):
        """Handle new participant connection by starting transcription session."""
        identity = participant.identity
        if identity in self._sessions or identity in self._starting:
            return

        logger.info(f"starting session for {identity}")
        task = asyncio.create_task(self._start_session(participant))
        self._starting[identity] = task
        self._tasks.add(task)
        task.add_done_callback(lambda t, i=identity: self._starting.pop(i, None))
        task.add_done_callback(
            done_callback(
                logger,
                self._tasks,
                f"start transcription session for {identity}",
            )
        )

    def on_participant_disconnected(self, participant: rtc.RemoteParticipant):
        """Handle participant disconnection by closing transcription session."""
        if (start_task := self._starting.pop(participant.identity, None)) is not None:
            logger.info(f"cancelling pending session start for {participant.identity}")
            start_task.cancel()
            return

        if (session := self._sessions.pop(participant.identity, None)) is None:
            return

        logger.info(f"closing session for {participant.identity}")
        task = asyncio.create_task(self._close_session(session))
        self._tasks.add(task)
        task.add_done_callback(
            done_callback(
                logger,
                self._tasks,
                f"close transcription session for {participant.identity}",
            )
        )

    async def _start_session(self, participant: rtc.RemoteParticipant) -> AgentSession:
        """Create and start transcription session for participant.

        Deduplication happens synchronously in on_participant_connected via
        self._starting; by the time this coroutine runs, the identity is
        already reserved.
        """
        vad = self.ctx.proc.userdata.get("vad", None)
        session = AgentSession(
            vad=session_vad(vad),
            turn_handling=turn_handling(session_vad(vad)),
            user_away_timeout=None,
        )
        room_io = RoomIO(
            agent_session=session,
            room=self.ctx.room,
            participant=participant,
            options=lk_room_io.RoomOptions(
                text_input=False,
                audio_input=audio_input_options(),
                audio_output=False,
                text_output=True,
            ),
        )
        try:
            await room_io.start()
            await session.start(
                agent=Transcriber(
                    participant_identity=participant.identity,
                    vad=vad,
                )
            )
        except BaseException:
            with contextlib.suppress(Exception):
                await session.aclose()
            raise
        self._sessions[participant.identity] = session
        return session

    async def _close_session(self, sess: AgentSession) -> None:
        """Close and cleanup transcription session."""
        try:
            await asyncio.wait_for(sess.drain(), timeout=SESSION_DRAIN_TIMEOUT_S)
        except TimeoutError:
            logger.warning(
                "session drain timed out after %.0fs; forcing close",
                SESSION_DRAIN_TIMEOUT_S,
            )
        await sess.aclose()


async def entrypoint(ctx: JobContext):
    """Initialize and run the multi-user transcriber."""
    set_job_context(room=ctx.room.name, job_id=ctx.job.id)

    transcriber = MultiUserTranscriber(ctx)
    transcriber.start()

    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    for participant in ctx.room.remote_participants.values():
        transcriber.on_participant_connected(participant)
    transcriber.check_viewers()

    async def cleanup():
        await transcriber.aclose()

    ctx.add_shutdown_callback(cleanup)


async def handle_transcriber_job_request(job_req: JobRequest) -> None:
    """Accept job if no transcriber exists in room, otherwise reject."""
    room_name = job_req.room.name
    transcriber_id = f"{TRANSCRIBER_AGENT_NAME}-{room_name}"

    # Agent participants become visible only after the accepted job connects.
    # Keep a short worker-local reservation across that gap so concurrent job
    # requests cannot both pass the participant check.
    now = asyncio.get_running_loop().time()
    reservation = _transcriber_reservations.get(room_name)
    if reservation is not None and reservation > now:
        logger.info("Transcriber job already reserved for %s - rejecting", room_name)
        await job_req.reject()
        return
    _transcriber_reservations[room_name] = now + TRANSCRIBER_RESERVATION_S

    async with api.LiveKitAPI() as lkapi:
        try:
            response = await lkapi.room.list_participants(
                list=api.ListParticipantsRequest(room=room_name)
            )

            transcriber_exists = any(
                p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                and p.identity == transcriber_id
                for p in response.participants
            )

            if transcriber_exists:
                logger.info(f"Transcriber exists in {room_name} - rejecting")
                _transcriber_reservations.pop(room_name, None)
                await job_req.reject()
            else:
                logger.info(f"Accepting job for {room_name}")
                await job_req.accept(identity=transcriber_id)

        except Exception:
            _transcriber_reservations.pop(room_name, None)
            logger.exception(f"Error processing job for {room_name}")
            await job_req.reject()


def prewarm(proc: JobProcess):
    """Preload voice activity detection model."""
    configure_sentry(TRANSCRIBER_AGENT_NAME)
    if ENABLE_SILERO_VAD:
        proc.userdata["vad"] = silero.VAD.load()


if __name__ == "__main__":
    # Initialize Sentry for the worker process. Each job runs in its own
    # (forked) process and re-initializes Sentry via prewarm().
    configure_sentry(TRANSCRIBER_AGENT_NAME)
    validate_configuration()
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            request_fnc=handle_transcriber_job_request,
            prewarm_fnc=prewarm,
            agent_name=TRANSCRIBER_AGENT_NAME,
            permissions=WorkerPermissions(hidden=True),
        )
    )
