"""Integration tests of the subtitles agent.

The real agent runs in a real LiveKit room: a LiveKit server, the worker and
its job processes, synthetic participants that publish sound as their
microphone, and a listener that receives the captions as the frontend does.
Only the speech-to-text service is a stub, see `agent_under_test.py`.

They need a LiveKit server, either:

- the `livekit-server` binary, on the PATH or named by LIVEKIT_SERVER_BIN,
  which they start in dev mode on the loopback interface;
- or a running one, named by LIVEKIT_URL, LIVEKIT_API_KEY and
  LIVEKIT_API_SECRET, as in the development stack.

Without one they are skipped, except in CI, where they fail.
"""

import array
import asyncio
import math
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

from livekit import api, rtc
from livekit.protocol.agent_dispatch import CreateAgentDispatchRequest

AGENTS_DIR = pathlib.Path(__file__).resolve().parent.parent
RATE = 16000
FRAME_MS = 20
START_TIMEOUT_S = 90.0


def find_livekit() -> dict | None:
    """Return how to reach a LiveKit server, or None when there is none."""
    binary = os.environ.get("LIVEKIT_SERVER_BIN") or shutil.which("livekit-server")
    if binary:
        return {"binary": binary, "url": "ws://127.0.0.1:7880"} | {
            "key": "devkey",
            "secret": "secret",
        }
    if all(
        os.environ.get(f"LIVEKIT_{name}") for name in ("URL", "API_KEY", "API_SECRET")
    ):
        return {
            "binary": None,
            "url": os.environ["LIVEKIT_URL"],
            "key": os.environ["LIVEKIT_API_KEY"],
            "secret": os.environ["LIVEKIT_API_SECRET"],
        }
    return None


def sound(seconds: float) -> bytes:
    """Return a tone, which the stub speech-to-text hears as words."""
    samples = (
        int(8000 * math.sin(2 * math.pi * 440 * i / RATE))
        for i in range(int(RATE * seconds))
    )
    return array.array("h", samples).tobytes()


def silence(seconds: float) -> bytes:
    """Return silence."""
    return bytes(int(RATE * seconds) * 2)


class Participant:
    """Someone in the room, with a microphone."""

    def __init__(self, case: SubtitlesCase, room_name: str, identity: str) -> None:
        """Prepare to join a room."""
        self.case = case
        self.room_name = room_name
        self.identity = identity
        self.room = rtc.Room()
        self.source = rtc.AudioSource(RATE, 1)

    async def join(self) -> None:
        """Join the room and publish the microphone."""
        self.room = rtc.Room()
        self.source = rtc.AudioSource(RATE, 1)
        token = self.case.token(self.room_name, self.identity, publish=True)
        await self.room.connect(self.case.livekit["url"], token)
        track = rtc.LocalAudioTrack.create_audio_track("microphone", self.source)
        options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await self.room.local_participant.publish_track(track, options)

    async def leave(self) -> None:
        """Leave the room."""
        await self.room.disconnect()

    async def play(self, pcm: bytes) -> None:
        """Send audio at the pace of a microphone."""
        samples = RATE * FRAME_MS // 1000
        size = samples * 2
        start = time.monotonic()
        for index, offset in enumerate(range(0, len(pcm) - size + 1, size)):
            frame = rtc.AudioFrame(pcm[offset : offset + size], RATE, 1, samples)
            await self.source.capture_frame(frame)
            delay = start + (index + 1) * FRAME_MS / 1000 - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)

    async def say(self, seconds: float = 1.5) -> None:
        """Speak, then pause long enough for the utterance to end."""
        await self.play(sound(seconds) + silence(1.0))


class Listener:
    """A participant who only receives captions, as the frontend does."""

    def __init__(self, case: SubtitlesCase, room_name: str) -> None:
        """Prepare to join a room."""
        self.case = case
        self.room_name = room_name
        self.room = rtc.Room()
        self.captions: list[tuple[str, str, bool, str]] = []  # who, id, final, text

    async def join(self) -> None:
        """Join the room without subscribing to anybody's audio."""
        self.room.on("transcription_received", self._on_transcription)
        token = self.case.token(self.room_name, "listener", publish=False)
        options = rtc.RoomOptions(auto_subscribe=False)
        await self.room.connect(self.case.livekit["url"], token, options)

    def _on_transcription(self, segments, participant, _publication) -> None:
        who = participant.identity if participant else "?"
        for segment in segments:
            self.captions.append((who, segment.id, segment.final, segment.text))

    def finals(self, identity: str) -> list[str]:
        """Return the final captions of a participant."""
        return [
            text for who, _, final, text in self.captions if who == identity and final
        ]

    async def until_finals(
        self, identity: str, count: int, *, timeout: float = 20.0
    ) -> None:
        """Wait for a participant to have a number of final captions."""
        async with asyncio.timeout(timeout):
            while len(self.finals(identity)) < count:
                await asyncio.sleep(0.05)


class SubtitlesCase(unittest.IsolatedAsyncioTestCase):
    """A LiveKit server and the agent, started once for the tests of a class."""

    agent_env: dict[str, str] = {}
    livekit: dict
    _processes: list[subprocess.Popen]
    _directory: tempfile.TemporaryDirectory

    @classmethod
    def setUpClass(cls) -> None:
        """Start LiveKit if it is ours to start, then the agent's worker."""
        livekit = find_livekit()
        if livekit is None:
            message = "no livekit-server binary and no LIVEKIT_URL"
            if os.environ.get("CI"):
                raise RuntimeError(message)
            raise unittest.SkipTest(message)
        cls.livekit = livekit
        cls._processes = []
        cls._directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._stop)
        logs = pathlib.Path(cls._directory.name)
        if livekit["binary"]:
            cls._spawn(
                [livekit["binary"], "--dev", "--bind", "127.0.0.1"],
                logs / "livekit.log",
                {},
            )
        cls.agent_name = f"transcriber-{uuid.uuid4().hex[:8]}"
        cls.failures = logs / "failures"
        cls.failures.write_text("0")
        env = {
            "LIVEKIT_URL": livekit["url"],
            "LIVEKIT_API_KEY": livekit["key"],
            "LIVEKIT_API_SECRET": livekit["secret"],
            "TRANSCRIBER_AGENT_NAME": cls.agent_name,
            "STUB_STT_FAILURES": str(cls.failures),
            "PYTHONPATH": str(AGENTS_DIR),
        } | cls.agent_env
        cls.agent_log = logs / "agent.log"
        cls._spawn(
            [
                sys.executable,
                str(AGENTS_DIR / "tests" / "agent_under_test.py"),
                "start",
            ],
            cls.agent_log,
            env,
        )
        deadline = time.monotonic() + START_TIMEOUT_S
        while "registered worker" not in cls.agent_log.read_text(errors="replace"):
            if time.monotonic() > deadline or cls._processes[-1].poll() is not None:
                raise RuntimeError(
                    "the agent did not register:\n" + cls.agent_log.read_text()[-3000:]
                )
            time.sleep(0.2)

    @classmethod
    def _spawn(cls, command: list[str], log: pathlib.Path, env: dict[str, str]) -> None:
        with log.open("w") as output:
            process = subprocess.Popen(  # noqa: S603
                command,
                cwd=AGENTS_DIR,
                env=os.environ | env,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        cls._processes.append(process)

    @classmethod
    def _stop(cls) -> None:
        for process in reversed(cls._processes):
            process.terminate()
        for process in cls._processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                # A worker waits for its rooms to close: there is no need to.
                process.kill()
                process.wait()
        cls._directory.cleanup()

    def token(self, room: str, identity: str, *, publish: bool) -> str:
        """Return the pass of a participant, as the backend would sign it."""
        grants = api.VideoGrants(room_join=True, room=room, can_publish=publish)
        access = api.AccessToken(self.livekit["key"], self.livekit["secret"])
        return access.with_identity(identity).with_grants(grants).to_jwt()

    async def asyncSetUp(self) -> None:
        """Open a room of its own for the test, with a listener in it."""
        self.room_name = f"room-{uuid.uuid4().hex[:8]}"
        self.listener = Listener(self, self.room_name)
        await self.listener.join()
        self.addAsyncCleanup(self.listener.room.disconnect)

    async def participant(self, identity: str) -> Participant:
        """Add a participant to the room."""
        participant = Participant(self, self.room_name, identity)
        await participant.join()
        self.addAsyncCleanup(participant.leave)
        return participant

    async def ask_for_subtitles(self, times: int = 1) -> None:
        """Dispatch the agent to the room, as the backend does, and let it join."""
        url = self.livekit["url"].replace("ws", "http", 1)
        async with api.LiveKitAPI(
            url, self.livekit["key"], self.livekit["secret"]
        ) as lk:
            request = CreateAgentDispatchRequest(
                agent_name=self.agent_name, room=self.room_name
            )
            await asyncio.gather(
                *(lk.agent_dispatch.create_dispatch(request) for _ in range(times))
            )
        # The agent is a hidden participant: nobody sees it join.
        await asyncio.sleep(3.0)


class SubtitlesTest(SubtitlesCase):
    """What the participants of a meeting get from the agent."""

    async def test_everyone_is_captioned_under_their_name(self) -> None:
        """Each speaker's words come as their captions, interim then final."""
        alice = await self.participant("alice")
        bob = await self.participant("bob")
        await self.ask_for_subtitles()

        await asyncio.gather(alice.say(1.5), bob.say(0.7))
        await self.listener.until_finals("alice", 1)
        await self.listener.until_finals("bob", 1)

        # The stub hears a word per 200 ms: who spoke longer said more.
        words_of_alice = len(self.listener.finals("alice")[0].split())
        words_of_bob = len(self.listener.finals("bob")[0].split())
        self.assertIn(words_of_alice, range(6, 9))
        self.assertIn(words_of_bob, range(2, 5))
        self.assertEqual({who for who, *_ in self.listener.captions}, {"alice", "bob"})
        # A caption grows under one id, which its final closes.
        ids = [i for who, i, _, _ in self.listener.captions if who == "alice"]
        self.assertGreater(len(ids), 1)
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(
            [final for who, _, final, _ in self.listener.captions if who == "alice"][
                -2:
            ],
            [False, True],
        )

    async def test_each_utterance_is_a_caption(self) -> None:
        """A speaker who pauses gets a new caption for what comes next."""
        alice = await self.participant("alice")
        await self.ask_for_subtitles()

        await alice.say(1.0)
        await alice.say(1.0)
        await self.listener.until_finals("alice", 2)

        ids = {i for who, i, _, _ in self.listener.captions if who == "alice"}
        self.assertEqual(len(ids), 2)

    async def test_latecomer_is_captioned(self) -> None:
        """Someone who joins after the agent is transcribed too."""
        await self.participant("alice")
        await self.ask_for_subtitles()

        bob = await self.participant("bob")
        await bob.play(silence(1.5))
        await bob.say()
        await self.listener.until_finals("bob", 1)

    async def test_returning_participant_is_captioned_again(self) -> None:
        """Someone who leaves and comes back is transcribed again."""
        alice = await self.participant("alice")
        await self.ask_for_subtitles()
        await alice.say()
        await self.listener.until_finals("alice", 1)

        await alice.leave()
        await asyncio.sleep(1.0)
        await alice.join()
        await alice.play(silence(1.5))
        await alice.say()
        await self.listener.until_finals("alice", 2)

    async def test_room_with_its_agent_gets_no_second_one(self) -> None:
        """Asking again for subtitles does not double the captions."""
        alice = await self.participant("alice")
        await self.ask_for_subtitles()
        await self.ask_for_subtitles()

        await alice.say()
        await self.listener.until_finals("alice", 1)
        await asyncio.sleep(1.0)

        self.assertEqual(len(self.listener.finals("alice")), 1)
