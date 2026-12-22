# Real-time Subtitles

A LiveKit agent turns speech into live captions with a speech-to-text (STT) provider, as [How do live subtitles work?](../../overview/how-meet-works.md#subtitles) shows.

## Who sees it, and what it costs

- Any participant can start subtitles, anonymous ones in a public room included.
- The **Show subtitles** button shows on computers only.
- Subtitles do not start in a room whose [end-to-end encryption](../../reference/env-variables.md#ENCRYPTION_ENABLED) is on, as the agent cannot read its audio.
- With [`FRONTEND_ANALYTICS`](../../reference/env-variables.md#FRONTEND_ANALYTICS) set, it shows only to users with the [PostHog](https://posthog.com/docs/feature-flags) feature flag `subtitles`.

The [multi-user transcriber agent](https://github.com/suitenumerique/meet/blob/main/src/agents/multi_user_transcriber.py) opens one STT stream per participant, and leaves the room once nobody has displayed subtitles for [`SUBTITLE_IDLE_TIMEOUT_S`](../../reference/env-variables.md#SUBTITLE_IDLE_TIMEOUT_S) seconds. So the provider's bill grows with participants × time, and the agent's CPU, memory and network with participants, though one agent serves several rooms.

Nemotron is the exception: its stream is open only while its participant speaks, so a self-hosted GPU is sized for the people speaking at one time, as [Size it](#size-it) shows.

## Setup

### Step 1: Backend

[`ROOM_SUBTITLE_AGENT_NAME`](../../reference/env-variables.md#ROOM_SUBTITLE_AGENT_NAME) and the agent's [`TRANSCRIBER_AGENT_NAME`](../../reference/env-variables.md#TRANSCRIBER_AGENT_NAME) both default to `multi-user-transcriber`: to rename the agent, set both to the same name.

=== "Docker Compose"

    Uncomment the Live subtitles line of `env.d/common`, [`ROOM_SUBTITLE_ENABLED`](../../reference/env-variables.md#ROOM_SUBTITLE_ENABLED).

=== "Kubernetes"

    Uncomment the Live subtitles line of `backend.envVars` in your `values.yaml`, [`ROOM_SUBTITLE_ENABLED`](../../reference/env-variables.md#ROOM_SUBTITLE_ENABLED).

### Step 2: Agent

Every agent variable, with its default, is in [Environment Variables: Subtitles agent](../../reference/env-variables.md#subtitles-agent).

=== "Docker Compose"

    Download the agent's environment, then fill its LiveKit secret with the Meet stack's script:

    ```bash
    cd ~/docker/meet
    RAW="https://raw.githubusercontent.com/suitenumerique/meet/refs/heads/main"
    curl -fsSL --output-dir env.d --remote-name-all \
      $RAW/env.d/production.dist/multi-user-transcriber
    ```

    ```console
    $ bash generate-secrets.sh
    ...
    set LIVEKIT_API_SECRET in multi-user-transcriber
    kept LIVEKIT_API_SECRET in livekit-server.yaml: no placeholder left
    ```

    Then put your provider's key in place of `your-deepgram-api-key` in `env.d/multi-user-transcriber`, or set `STT_PROVIDER` and the lines of another provider there:

    ```dotenv title="env.d/multi-user-transcriber"
    STT_PROVIDER=deepgram
    DEEPGRAM_API_KEY=your-deepgram-api-key
    ```

    `compose.yml` holds the agent under the `subtitles` profile. Turn it on with [`COMPOSE_PROFILES`](https://docs.docker.com/compose/how-tos/profiles/) in the Meet stack's `.env`, comma-separated after any profile already there:

    ```dotenv title=".env"
    COMPOSE_PROFILES=subtitles
    ```

    Start the agent, and recreate the backend with Step 1's settings:

    ```bash
    docker compose up -d
    ```

=== "Kubernetes"

    The chart runs the agent as `agentSubtitles`, which the [Helm Deployment](../kubernetes/helm.md#download-the-values) values turn off. Put the Deepgram API key in a Secret:

    ```bash
    kubectl -n meet create secret generic meet-deepgram \
      --from-literal=api-key="<your Deepgram API key>"
    ```

    Then turn the agent on: under `agentSubtitles` in your `values.yaml`, set `replicas: 1` and uncomment `envVars`.

    ```bash
    helm upgrade meet meet/meet --namespace meet --values values.yaml
    ```

## STT providers

| | Deepgram | Nemotron via NeMo-Speech.cpp | Kyutai Moshi | Voxtral via vLLM |
|---|---|---|---|---|
| [`STT_PROVIDER`](../../reference/env-variables.md#STT_PROVIDER) | `deepgram` | `nemotron` | `kyutai` | `voxtral-vllm` |
| Runs | In Deepgram's cloud | Self-hosted, on a GPU | Self-hosted, on a GPU | Self-hosted, on a GPU |
| Setup | Sign up at [deepgram.com](https://deepgram.com/) and create an API key | Follow [Self-hosting Nemotron](#self-hosting-nemotron) | Deploy a [Kyutai STT](https://github.com/kyutai-labs/delayed-streams-modeling) service | Deploy [vLLM](https://docs.vllm.ai/) serving [Voxtral](https://mistral.ai/news/voxtral), `mistralai/Voxtral-Mini-4B-Realtime-2602` or a compatible model, with a realtime WebSocket endpoint |
| Cost | Per minute | Your infrastructure only | Your infrastructure only | Your infrastructure only |
| Audio | Sent to Deepgram | Stays on your servers | Stays on your servers | Stays on your servers |
| Notes | Many languages | 40 locales. Needs [`ENABLE_SILERO_VAD=true`](../../reference/env-variables.md#ENABLE_SILERO_VAD), the default | | Keep [`ENABLE_SILERO_VAD=true`](../../reference/env-variables.md#ENABLE_SILERO_VAD): voxtral-vllm has no server-side endpointing, the detection of when a speaker stops |

## Test it

1. Join a room from a browser.
2. Click **Show subtitles** in the meeting controls.
3. Speak: captions appear.

When they do not, see [Subtitles issues](../../reference/troubleshooting.md#subtitles-issues), and check the agent's logs for errors:

```bash
docker compose logs -f multi-user-transcriber
```

## Self-hosting Nemotron

[Nemotron 3.5 ASR](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) is NVIDIA's streaming speech-to-text model: 40 language-locales, French, English, German and Spanish among the 19 it calls transcription-ready, with punctuation, under the OpenMDW 1.1 licence. [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) serves it from one GPU, and the audio never leaves your servers.

This section sets that server up and tunes it. It was written against NeMo-Speech.cpp 0.3.1.

!!! note "What NVIDIA supports"
    NeMo-Speech.cpp's documentation names [NVIDIA NIM](https://build.nvidia.com/explore/speech) as the supported production path, and its own server as one for local use and direct integration. It has no TLS in its default builds and one API key for everybody. Run it on a private network, behind the key, as below.

### How the agent uses the server

The subtitles agent opens a WebSocket to the server each time a participant starts to speak, and sends their 16 kHz audio as it is spoken, in messages of one model chunk, 160 ms by default. The server answers with the text as it grows, then with a final, and the agent closes the socket.

The agent's own voice detection, Silero, decides what is speech, so Nemotron needs [`ENABLE_SILERO_VAD=true`](../../reference/env-variables.md#ENABLE_SILERO_VAD), the default: the agent refuses to start without it. Only speech reaches the server, each utterance on a socket and a recognition stream of its own. So the server's load follows the people speaking, not the people in the meetings. A final comes when the speaker pauses for about half a second, or at their next short pause once they have spoken for 30 seconds, and after 60 seconds without one.

Three settings of the server bound what it takes. Size them from the same count, the speakers at one time across all rooms:

| Limit | Server setting | Default | When it is reached |
|---|---|---|---|
| Open WebSockets | `http.threads` | 4 | New sockets wait, and their utterances lose their captions |
| Recognition streams | `asr.batching.state_arena_slots` | 16 | The stream is refused, and its utterance loses its caption |
| GPU time | the GPU | | Captions fall behind, then utterances lose theirs |

NeMo-Speech.cpp's defaults fit a laptop demo: four people speaking fill the first one. The image raises them, as [Start the server](#start-the-server) shows.

### Get the image

[meet-asr-nemotron](https://github.com/suitenumerique/meet-asr-nemotron) builds NeMo-Speech.cpp 0.3.1 with speech recognition only, and publishes it to Docker Hub as `lasuite/meet-asr-nemotron`, with the model and a configuration inside. There is nothing to build or to download first.

The published image runs on Ada GPUs (L40, L40S, L4, RTX 40xx) and Hopper ones (H100, H200), with a driver that supports CUDA 12.8 or newer. For another GPU, build it for yours as its [README](https://github.com/suitenumerique/meet-asr-nemotron#build) shows, and name your image in `NEMO_SPEECH_IMAGE` below.

### Start the server

[`nemo-speech.yaml`](https://github.com/suitenumerique/meet/blob/main/docs/examples/nemo-speech/nemo-speech.yaml) is the server's configuration, with the reason for each line. It holds the values of the image's own [`asr.yaml`](https://github.com/suitenumerique/meet-asr-nemotron/blob/main/asr.yaml), 256 recognition streams and 272 HTTP workers, so 256 speakers at one time. The stack mounts it over the one of the image: change it there.

The server runs as its own stack, from [`docs/examples/nemo-speech/`](https://github.com/suitenumerique/meet/tree/main/docs/examples/nemo-speech), on a host with the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html):

```bash
mkdir -p ~/docker/nemo-speech && cd ~/docker/nemo-speech
RAW="https://raw.githubusercontent.com/suitenumerique/meet/refs/heads/main"
curl -fsSL --remote-name-all $RAW/docs/examples/nemo-speech/{compose.yml,nemo-speech.yaml}
curl -fsSL -o .env $RAW/docs/examples/nemo-speech/.env.example
```

Put the output of `openssl rand -hex 32` in place of `<generate a secret>` in `.env`, then start it:

```bash
docker compose up -d
```

It joins the Meet stack's internal network, where the agent reaches it as `ws://nemo-speech:8080`. On another host than Meet, publish its port on a private address instead, as `compose.yml` shows.

The server is ready once it has loaded the model and warmed the GPU up. Its own CLI asks it, and answers with `"ready":true` and the `asr` capability, or with an error until then:

```bash
docker compose exec nemo-speech /opt/nemo-speech/bin/nemo-speech health
```

With `asr.backend.gpu: 0`, a server that finds no GPU stops rather than fall back to the CPU.

### Point the agent at it

Set these in the agent's environment, with the server's key. [Environment Variables: Subtitles agent](../../reference/env-variables.md#subtitles-agent) lists the others.

=== "Docker Compose"

    ```dotenv title="env.d/multi-user-transcriber"
    STT_PROVIDER=nemotron
    NEMOTRON_STT_BASE_URL=ws://nemo-speech:8080
    NEMOTRON_STT_API_KEY=<the key of the server's .env>
    NEMOTRON_STT_LANGUAGE=fr-FR
    ENABLE_SILERO_VAD=true
    ```

    ```bash
    docker compose up -d multi-user-transcriber
    ```

=== "Kubernetes"

    Store the key as a secret, then set these under `agentSubtitles.envVars` in your `values.yaml`, with the address the agent's pods reach the server at:

    ```bash
    kubectl -n meet create secret generic meet-nemo-speech \
      --from-literal=api-key="<the key of the server's .env>"
    ```

    ```yaml
    STT_PROVIDER: "nemotron"
    NEMOTRON_STT_BASE_URL: "ws://<the server's address>:8080"
    NEMOTRON_STT_LANGUAGE: "fr-FR"
    ENABLE_SILERO_VAD: "true"
    NEMOTRON_STT_API_KEY:
      secretKeyRef:
        name: meet-nemo-speech
        key: api-key
    ```

    Then upgrade the release, as in [Step 2](#step-2-agent).

If the agent runs behind an `HTTPS_PROXY`, add the server's host to its `NO_PROXY`: the WebSocket would go through the proxy otherwise.

### Language

[`NEMOTRON_STT_LANGUAGE`](../../reference/env-variables.md#NEMOTRON_STT_LANGUAGE) takes one of the model's locales, such as `fr-FR`, `en-US`, `en-GB` or `de-DE`. Unset or `auto`, the model detects the language of each utterance, which the model card measures as slightly less accurate on average, and which a short utterance can get wrong.

Write the locale exactly: the server falls back to detection, without an error, on a code the model does not know.

### Latency and accuracy

The model reads audio in chunks, and transcribes better the longer they are. The server's `asr.streaming.rnnt_right_context` picks the chunk, and a caption cannot come sooner than its chunk ends. Word error rates are the [model card](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)'s, with the language given:

| `rnnt_right_context` | Chunk | French WER | Average WER, transcription-ready locales |
|---|---|---|---|
| `0` | 80 ms | 10.97 | 10.38 |
| `1`, the default | 160 ms | 10.60 | 10.00 |
| `3` | 320 ms | 9.79 | 9.49 |
| `6` | 560 ms | 9.45 | 9.12 |
| `13` | 1120 ms | 9.03 | 8.84 |

For captions, 320 ms is a fair trade: 0.16 seconds later than the default, for about 8% fewer errors in French. Longer chunks also cost less GPU time per second of speech, and the room fewer updates: the caption of an utterance is sent again, whole, each time a chunk adds to it. Set the agent's [`NEMOTRON_STT_CHUNK_MS`](../../reference/env-variables.md#NEMOTRON_STT_CHUNK_MS) to the server's chunk: the agent sends one chunk per message, as soon as it is spoken. The server computes together the chunks that reach it within `asr.batching.ingress_cohort_delay_us` of each other, 20 ms by default.

A chunk leaves the agent about 50 ms after its last sample is spoken, measured with a server that answered at once. On a 2-core test machine it took about 5% of a core per open microphone, 7% while its participant spoke, and under 2% per muted one, whose silence skips the voice detection.

### Size it

Count the people speaking at one time: in most meetings, one. Under load, `GET /v1/models` on the server, with the key, shows `batch_stats.mean_batch`: how many streams it computed together.

Published figures give the order of magnitude, none of them for this server under your load:

- NeMo-Speech.cpp's [benchmarks](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/main/BENCHMARK.md) have the English model of the same size take 2.3 ms per 160 ms chunk on an RTX 4090, one stream at a time.
- The model card reports 240 streams at one time with 80 ms chunks on an H100, and 2,400 with 1120 ms chunks.

Then set the server's limits above the count you plan for:

- `asr.batching.state_arena_slots` to the streams at one time. The state of each slot lives on the GPU: check its memory after raising it.
- `http.threads` above that count too, with room to spare: a socket is open only while its participant speaks, and each health probe needs a free worker. Up to 1024.

One server process computes on one GPU, one batch at a time, so a second process on the same GPU only takes turns with the first. For more capacity or a spare, run one server per GPU behind a load balancer that spreads WebSocket connections. The agent opens a new one for every utterance, so the load spreads by itself.

For the last few percent, NeMo-Speech.cpp's [batching guide](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/main/docs/development/asr-batching.md) converts the model to a layout made for its CUDA kernels, planar Q8, and explains `max_queue_delay_us` and `ingress_cohort_delay_us`, the waits that gather a batch.

### When the server restarts or slows down

Each utterance is sent once, on a connection of its own. One that fails keeps the text it has shown and gets no more, and the next one starts afresh. Nothing is sent a second time, and nobody has to turn subtitles on again:

- **A restart or an outage.** What is said meanwhile gets no caption. Captions are back with the first utterance that starts after the server is.
- **An overloaded server.** The agent does not slow down for it: captions fall behind. An utterance is given up when the server takes more than 10 seconds to get to it, to take one of its messages or to confirm its end, and that frees its place on the server. [Size the server](#size-it) so that it keeps up.
- **A setting the server refuses**, such as a wrong key. Every utterance is refused, and logged. Captions come with the first utterance after the setting is fixed.

Each lost caption is a line of the agent's log, `nemotron: an utterance lost its caption:`, with its reason:

| Reason in the agent log | Meaning | Fix |
|---|---|---|
| `server rejected WebSocket connection: HTTP 401`, or `invalid bearer token` | Wrong or missing key | Set [`NEMOTRON_STT_API_KEY`](../../reference/env-variables.md#NEMOTRON_STT_API_KEY) to the server's `NEMO_SPEECH_HTTP_API_KEY` |
| `server rejected WebSocket connection: HTTP 404` | No realtime transcription at that address | Check [`NEMOTRON_STT_BASE_URL`](../../reference/env-variables.md#NEMOTRON_STT_BASE_URL), and that the server loaded an ASR model |
| `Connect call failed`, or `Name or service not known` | Nothing answers at that address | Start the server, or check [`NEMOTRON_STT_BASE_URL`](../../reference/env-variables.md#NEMOTRON_STT_BASE_URL) |
| `timed out during opening handshake` | Every HTTP worker holds a socket | Raise `http.threads` |
| `the server answered an error: ... arena is full` | More streams than `state_arena_slots` | Raise it |
| `the server did not answer in time` | The server is more than 10 seconds late, or stuck | Longer chunks, fewer streams per GPU, or another GPU |
| `the server is ...s late` | The utterance waited more than 10 seconds behind one the server was slow with | As above |
| `no close frame received or sent` | The connection was cut, as when the server restarts | |
