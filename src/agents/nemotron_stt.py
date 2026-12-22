"""LiveKit STT plugin for NVIDIA Nemotron ASR served by NeMo-Speech.cpp.

`nemo-speech serve` recognizes speech over a WebSocket,
`/v1/audio/transcriptions/realtime`. It takes raw PCM16, answers with the text
as it grows, and makes it final when the client commits. The protocol is its
own, with event names borrowed from the OpenAI Realtime API.

The server works only for the audio it is sent, and holds an HTTP worker, a
state slot and GPU time for every stream. So the worker's VAD cuts a
participant's audio into utterances, and each utterance is one round trip:

    open a socket -> send the audio as it is spoken -> commit -> final -> close

The server's load then follows the people speaking, not the people in the room.

A round trip that fails, because the server is away, late or refuses, is not
tried again. The utterance keeps the text it has shown and the next one starts
afresh: a caption that comes late is worth less than none.
"""

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass

import websockets
from livekit import rtc
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    APIConnectOptions,
    APIError,
    stt,
    utils,
)
from livekit.agents import (
    vad as vad_module,
)

logger = logging.getLogger("nemotron-stt")

SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2  # mono PCM16

REALTIME_PATH = "/v1/audio/transcriptions/realtime"
EVENT_DELTA = "conversation.item.input_audio_transcription.delta"
EVENT_COMPLETED = "conversation.item.input_audio_transcription.completed"
EVENT_COMMITTED = "input_audio_buffer.committed"
COMMIT_MESSAGE = json.dumps({"type": "input_audio_buffer.commit"})

# The text of an utterance is final only at its end. A long one is cut at the
# speaker's next short pause, or at twice this length if there is none.
MAX_UTTERANCE_S = 30.0
SPLIT_PAUSE_S = 0.2
# A track that delivers nothing for this long is heard as silence.
IDLE_S = 1.0
# How long the server may take, to get to an utterance, to take a message or
# to confirm a commit, before the utterance is given up.
MAX_DELAY_S = 10.0


@dataclass(frozen=True)
class Options:
    """Settings of the Nemotron STT; `from_env` reads them from `NEMOTRON_STT_*`."""

    base_url: str = "ws://127.0.0.1:8080"
    api_key: str | None = None
    language: str | None = None
    """A locale of the model such as `fr-FR`; unset or `auto`, the model detects it."""
    chunk_ms: int = 160
    """Audio per message: the model chunk of the server's `rnnt_right_context`."""

    def __post_init__(self) -> None:
        """Reject the settings no utterance could be sent with."""
        if not self.base_url.startswith(("ws://", "wss://")):
            raise ValueError(f"not a ws:// or wss:// URL: {self.base_url!r}")
        if self.chunk_ms <= 0:
            raise ValueError(f"chunk_ms must be positive: {self.chunk_ms}")

    @classmethod
    def from_env(cls) -> Options:
        """Build the options from the `NEMOTRON_STT_*` environment variables."""
        env = os.environ.get
        return cls(
            base_url=env("NEMOTRON_STT_BASE_URL") or cls.base_url,
            api_key=env("NEMOTRON_STT_API_KEY") or None,
            language=env("NEMOTRON_STT_LANGUAGE") or None,
            chunk_ms=int(env("NEMOTRON_STT_CHUNK_MS") or cls.chunk_ms),
        )


class _Utterance:
    """Audio of one utterance, in the chunks the server takes."""

    def __init__(self, chunk_bytes: int) -> None:
        self.chunks: asyncio.Queue[bytes | None] = asyncio.Queue()  # None ends it
        self.started_at = time.monotonic()
        self.seconds = 0.0
        self._chunk_bytes = chunk_bytes
        self._rest = bytearray()  # audio short of a chunk

    def add(self, frames: list[rtc.AudioFrame]) -> None:
        for frame in frames:
            self._rest += frame.data.tobytes()
            self.seconds += frame.duration
        while len(self._rest) >= self._chunk_bytes:
            self.chunks.put_nowait(bytes(self._rest[: self._chunk_bytes]))
            del self._rest[: self._chunk_bytes]

    def end(self) -> None:
        if self._rest:
            self.chunks.put_nowait(bytes(self._rest))
        self.chunks.put_nowait(None)


class STT(stt.STT):
    """LiveKit STT speaking the NeMo-Speech.cpp realtime transcription protocol."""

    def __init__(
        self,
        options: Options | None = None,
        *,
        vad: vad_module.VAD,
    ) -> None:
        """Build the STT.

        Args:
            options: Settings; read from `NEMOTRON_STT_*` when omitted.
            vad: Voice activity detector, shared and prewarmed: it finds the
                utterances, and keeps the rest of the audio off the server.
        """
        super().__init__(
            capabilities=stt.STTCapabilities(
                streaming=True, interim_results=True, offline_recognize=False
            )
        )
        self._opts = options or Options.from_env()
        self._vad = vad

    @property
    def model(self) -> str:
        """Return the model identifier."""
        return "nemotron"

    @property
    def provider(self) -> str:
        """Return the provider identifier."""
        return "nemo-speech.cpp"

    async def _recognize_impl(self, *_args, **_kwargs) -> stt.SpeechEvent:
        raise NotImplementedError(
            "the Nemotron STT only supports streaming recognition."
        )

    def stream(
        self,
        *,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ) -> SpeechStream:
        """Open a new streaming recognition stream."""
        return SpeechStream(
            stt=self, opts=self._opts, vad=self._vad, conn_options=conn_options
        )


class SpeechStream(stt.RecognizeStream):
    """Captions of one participant, an utterance at a time."""

    def __init__(
        self,
        *,
        stt: STT,
        opts: Options,
        vad: vad_module.VAD,
        conn_options: APIConnectOptions,
    ) -> None:
        """Init the speech stream."""
        super().__init__(stt=stt, conn_options=conn_options, sample_rate=SAMPLE_RATE)
        self._opts = opts
        self._vad = vad
        self._language = "" if opts.language in (None, "auto") else opts.language
        self._vad_speaking = False
        self._text = ""  # shown for the utterance in progress, not final yet

    async def _run(self) -> None:
        vad_stream = self._vad.stream()
        utterances: asyncio.Queue[_Utterance | None] = asyncio.Queue()  # None ends
        tasks = [
            asyncio.create_task(self._feed_vad(vad_stream)),
            asyncio.create_task(self._find_utterances(vad_stream, utterances)),
            asyncio.create_task(self._caption_utterances(utterances)),
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            await utils.aio.cancel_and_wait(*tasks)
            await vad_stream.aclose()

    # -- 1. the participant's audio goes to the VAD ----------------------------

    async def _feed_vad(self, vad_stream: vad_module.VADStream) -> None:
        silence = rtc.AudioFrame.create(SAMPLE_RATE, 1, int(SAMPLE_RATE * IDLE_S))
        while True:
            try:
                async with asyncio.timeout(IDLE_S):
                    frame = await self._input_ch.recv()
            except TimeoutError:
                frame = silence  # a track that stopped is a speaker who stopped
            except utils.aio.ChanClosed:
                break
            # Silence after silence is not worth an inference: a muted track
            # delivers frames of zeros for as long as it is muted.
            if isinstance(frame, rtc.AudioFrame) and (
                self._vad_speaking or any(frame.data)
            ):
                vad_stream.push_frame(frame)
        vad_stream.end_input()

    # -- 2. what the VAD hears is cut into utterances --------------------------

    async def _find_utterances(
        self,
        vad_stream: vad_module.VADStream,
        utterances: asyncio.Queue[_Utterance | None],
    ) -> None:
        chunk_bytes = BYTES_PER_SECOND * self._opts.chunk_ms // 1000
        utterance: _Utterance | None = None
        async for ev in vad_stream:
            self._vad_speaking = ev.speaking
            if ev.type == vad_module.VADEventType.END_OF_SPEECH:
                if utterance is not None:
                    utterance.end()
                    utterance = None
            elif ev.speaking:
                # The event that starts the speech brings the audio heard so
                # far, with some from before it so that the first word is
                # whole. Each one that follows brings what was heard since.
                if utterance is None:
                    utterance = _Utterance(chunk_bytes)
                    utterances.put_nowait(utterance)
                utterance.add(ev.frames)
                at_a_pause = ev.raw_accumulated_silence >= SPLIT_PAUSE_S
                limit = MAX_UTTERANCE_S if at_a_pause else 2 * MAX_UTTERANCE_S
                if utterance.seconds >= limit:
                    utterance.end()
                    utterance = None
        if utterance is not None:
            utterance.end()
        utterances.put_nowait(None)

    # -- 3. each utterance is captioned by the server --------------------------

    async def _caption_utterances(
        self, utterances: asyncio.Queue[_Utterance | None]
    ) -> None:
        while (utterance := await utterances.get()) is not None:
            self._text = ""
            self._emit(stt.SpeechEventType.START_OF_SPEECH)
            try:
                await self._transcribe(utterance)
            except (OSError, websockets.WebSocketException, APIError) as exc:
                logger.warning(
                    "nemotron: an utterance lost its caption: %s",
                    str(exc) or "the server did not answer in time",
                )
            # Whatever happened, the text on screen stays: it becomes final.
            if text := self._text.strip():
                self._emit(stt.SpeechEventType.FINAL_TRANSCRIPT, text)
            self._emit(stt.SpeechEventType.END_OF_SPEECH)
            self._event_ch.send_nowait(
                stt.SpeechEvent(
                    type=stt.SpeechEventType.RECOGNITION_USAGE,
                    recognition_usage=stt.RecognitionUsage(
                        audio_duration=utterance.seconds
                    ),
                )
            )

    async def _transcribe(self, utterance: _Utterance) -> None:
        """Send an utterance over a socket of its own, and show what comes back."""
        waited = time.monotonic() - utterance.started_at
        if waited > MAX_DELAY_S:  # behind one the server was slow to answer
            raise TimeoutError(f"the server is {waited:.0f}s late")
        key = self._opts.api_key
        ws = await websockets.connect(
            self._opts.base_url.rstrip("/") + REALTIME_PATH,
            additional_headers={"Authorization": f"Bearer {key}"} if key else None,
            open_timeout=self._conn_options.timeout,
            compression=None,  # PCM is not worth deflating
        )
        committed = asyncio.Event()
        tasks = [
            asyncio.create_task(self._send(ws, utterance, committed)),
            asyncio.create_task(self._receive(ws, committed)),
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            await utils.aio.cancel_and_wait(*tasks)
            # No closing handshake: it would wait on a server that stopped reading.
            ws.transport.abort()

    async def _send(
        self,
        ws: websockets.ClientConnection,
        utterance: _Utterance,
        committed: asyncio.Event,
    ) -> None:
        """Send the audio as it is spoken, then commit it and wait for the final."""
        session = {"sample_rate": SAMPLE_RATE, "automatic_punctuation": True}
        if self._opts.language:
            session["language"] = self._opts.language
        await ws.send(json.dumps({"type": "session.update", "session": session}))
        while (chunk := await utterance.chunks.get()) is not None:
            async with asyncio.timeout(MAX_DELAY_S):
                await ws.send(chunk)
        async with asyncio.timeout(MAX_DELAY_S):
            await ws.send(COMMIT_MESSAGE)
            await committed.wait()

    async def _receive(
        self, ws: websockets.ClientConnection, committed: asyncio.Event
    ) -> None:
        """Turn the server's events into captions, until it confirms the commit."""
        while not committed.is_set():
            event = json.loads(await ws.recv())
            kind = event.get("type")
            if kind == EVENT_DELTA:
                self._text += event.get("delta") or ""
                if text := self._text.strip():
                    self._emit(stt.SpeechEventType.INTERIM_TRANSCRIPT, text)
            elif kind == EVENT_COMPLETED:
                if text := (event.get("transcript") or self._text).strip():
                    self._emit(stt.SpeechEventType.FINAL_TRANSCRIPT, text)
                self._text = ""
            elif kind == EVENT_COMMITTED:
                committed.set()
            elif kind == "error":
                raise APIError(f"the server answered an error: {event.get('error')}")

    def _emit(self, type_: stt.SpeechEventType, text: str = "") -> None:
        alternatives = (
            [stt.SpeechData(language=self._language, text=text)] if text else []
        )
        self._event_ch.send_nowait(
            stt.SpeechEvent(type=type_, alternatives=alternatives)
        )
