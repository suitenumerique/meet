"""Run the subtitles agent as its `__main__` does, for the integration tests.

Two things differ from `python multi_user_transcriber.py start`:

- with STUB_STT_FAILURES set, the speech-to-text service is replaced by
  `StubSTT`, which needs no GPU and no key. Everything else is the real agent
  in a real LiveKit room;
- the worker takes jobs whatever the CPU load, which a busy CI runner would
  otherwise make it refuse.

Job processes import this file as their main module: what stands outside the
`__main__` guard applies to them too.
"""

import os
import pathlib

from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    NOT_GIVEN,
    APIStatusError,
    WorkerOptions,
    WorkerPermissions,
    cli,
    stt,
)

import multi_user_transcriber as agent

LOUD = 500  # mean amplitude above which a frame counts as speech
SILENCE_S = 0.3  # silence that ends an utterance
WORD_EVERY_S = 0.2


class StubSTT(stt.STT):
    """A speech-to-text that hears a word for every 200 ms of sound.

    The file STUB_STT_FAILURES names holds a number: as long as it is above
    zero, a new stream lowers it and fails for good, like a provider that
    refuses the request.
    """

    def __init__(self) -> None:
        """Declare a streaming speech-to-text with interim results."""
        super().__init__(
            capabilities=stt.STTCapabilities(streaming=True, interim_results=True)
        )

    async def _recognize_impl(self, *_args, **_kwargs) -> stt.SpeechEvent:
        raise NotImplementedError("the stub only streams")

    def stream(self, *, language=NOT_GIVEN, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        """Open a recognition stream."""
        return StubStream(stt=self, conn_options=conn_options)


class StubStream(stt.RecognizeStream):
    """Interim words while there is sound, a final once it stops."""

    def _emit(self, kind: stt.SpeechEventType, text: str = "") -> None:
        alternatives = [stt.SpeechData(text=text, language="en")] if text else []
        self._event_ch.send_nowait(
            stt.SpeechEvent(type=kind, alternatives=alternatives)
        )

    async def _run(self) -> None:
        failures = pathlib.Path(os.environ["STUB_STT_FAILURES"])
        if (left := int(failures.read_text() or 0)) > 0:
            failures.write_text(str(left - 1))
            raise APIStatusError("the stub refuses this stream", status_code=400)

        Type = stt.SpeechEventType
        sound = silence = 0.0
        words = 0
        async for frame in self._input_ch:
            if not isinstance(frame, type(self)._FlushSentinel):
                samples = memoryview(frame.data).cast("B").cast("h")
                level = sum(map(abs, samples)) / max(len(samples), 1)
                if level >= LOUD:
                    if not sound:
                        self._emit(Type.START_OF_SPEECH)
                    sound += frame.duration
                    silence = 0.0
                    if sound >= (words + 1) * WORD_EVERY_S:
                        words += 1
                        self._emit(Type.INTERIM_TRANSCRIPT, " ".join(["word"] * words))
                    continue
                silence += frame.duration
            if sound and (
                silence >= SILENCE_S or isinstance(frame, type(self)._FlushSentinel)
            ):
                if words:
                    self._emit(Type.FINAL_TRANSCRIPT, " ".join(["word"] * words) + ".")
                self._emit(Type.END_OF_SPEECH)
                sound, words = 0.0, 0


if os.environ.get("STUB_STT_FAILURES"):
    agent.create_stt_provider = lambda vad=None: StubSTT()

if __name__ == "__main__":
    agent.configure_sentry(agent.TRANSCRIBER_AGENT_NAME)
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=agent.entrypoint,
            request_fnc=agent.handle_transcriber_job_request,
            prewarm_fnc=agent.prewarm,
            agent_name=agent.TRANSCRIBER_AGENT_NAME,
            permissions=WorkerPermissions(hidden=True),
            load_threshold=float("inf"),
            port=0,
            # The LiveKit of the tests is next door, whatever proxy the host sets.
            http_proxy=None,
        )
    )
