# Experimental Stack

This is an experimental part of the stack.  It currently lacks proper observability, unit tests, and other production-grade features. This serves as the base for AI features in Visio.

## How it works 

Please refer to the [Recording feature documentation](https://github.com/suitenumerique/meet/blob/main/docs/self-hosting/configuration/recording.md) and the [Transcription feature documentation](https://github.com/suitenumerique/meet/blob/main/docs/self-hosting/configuration/transcription.md).

## How to develop

(To develop locally follow the instructions on [developing LaSuite Meet locally](https://github.com/suitenumerique/meet/blob/main/docs/contributing/develop.md))

From the root of the project:

```sh
make bootstrap
```

Configure your env values in `env.d/summary` to properly set up WhisperX and the LLM API you will call.

```sh
make run
```

If you want to develop on the Celery workers with hot reloading, run:

```sh
docker compose watch celery-summary-transcribe celery-summary-summarize
```

Compose rebuilds the workers when the source or dependencies change.
After changing `pyproject.toml` or `uv.lock`, rebuild the API as well.
To update all three services from the repository root, run

```sh
docker compose up -d --build app-summary-dev celery-summary-transcribe celery-summary-summarize
```
