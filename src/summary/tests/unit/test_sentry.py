"""Tests for the Sentry configuration.

Each test raises an error from code handling meeting content and inspects the
event Sentry would send: sensitive content is redacted and useful locals remain.
"""

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from threading import Thread
from unittest.mock import Mock

import httpx
import openai
import pytest
import requests
import sentry_sdk
from botocore.stub import Stubber
from sentry_sdk.integrations.logging import EventHandler, LoggingIntegration
from sentry_sdk.integrations.stdlib import StdlibIntegration
from sentry_sdk.transport import Transport

from summary.core import celery_worker, file_service, webhook_service
from summary.core import sentry as sentry_module
from summary.core.exceptions import CleanedValidationError
from summary.core.file_service import (
    DefinitiveRecordingDownloadError,
    FileService,
    FileServiceException,
    RetryableRecordingDownloadError,
)
from summary.core.llm_service import LLMException, LLMService
from summary.core.privacy import redact_url
from summary.core.shared_models import SummarizeWebhookSuccessPayload, WhisperXResponse

CANARY = "CANARY-MEETING-CONTENT"

SentryEvents = Callable[[], list[str]]


class _CapturingTransport(Transport):
    """Keep serialized events in memory instead of sending them."""

    def __init__(self):
        super().__init__()
        self.events: list[str] = []

    def capture_envelope(self, envelope):
        """Store each serialized event of the envelope."""
        for item in envelope.items:
            if item.type in {"event", "transaction"}:
                self.events.append(item.payload.get_bytes().decode())


@pytest.fixture
def sentry_events(request: pytest.FixtureRequest) -> Iterator[SentryEvents]:
    """Initialize Sentry as in production, with an in-memory transport."""
    transport = _CapturingTransport()
    sentry_sdk.init(
        dsn="https://public@sentry.example.com/1",
        release="test-release",
        transport=transport,
        traces_sample_rate=getattr(request, "param", None),
        send_default_pii=False,
        include_local_variables=True,
        before_send=sentry_module.before_send,
        before_send_transaction=sentry_module.before_send,
        before_breadcrumb=sentry_module.before_breadcrumb,
        event_scrubber=sentry_module.build_event_scrubber(),
        default_integrations=False,
        integrations=[
            LoggingIntegration(level=logging.DEBUG, event_level=None),
            StdlibIntegration(),
        ],
    )

    def flush() -> list[str]:
        sentry_sdk.flush()
        return transport.events

    yield flush
    sentry_sdk.init(release="test-release")  # Disable Sentry for the following tests


@pytest.fixture
def failed_recording_url(request: pytest.FixtureRequest) -> Iterator[str]:
    """Serve a failed recording download through the instrumented HTTP client."""
    status = getattr(request, "param", 404)

    class FailedRecordingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), FailedRecordingHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                f"http://127.0.0.1:{server.server_port}/recordings/recording-123.mp4"
                f"?X-Amz-Credential={CANARY}-credential"
                f"&X-Amz-Signature={CANARY}-signature"
            )
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("sentry_events", [1.0], indirect=True)
def test_sentry_http_span_excludes_signed_query(
    sentry_events: SentryEvents, failed_recording_url: str
) -> None:
    """The HTTP client span keeps its endpoint and omits the signed query."""
    with (
        sentry_sdk.isolation_scope(),
        sentry_sdk.start_transaction(name="recording download"),
    ):
        requests.get(failed_recording_url, timeout=5)

    [event] = sentry_events()
    assert CANARY not in event
    [span] = json.loads(event)["spans"]
    assert span["data"]["url"].endswith("/recordings/recording-123.mp4")
    assert "http.query" not in span["data"]
    assert "http.fragment" not in span["data"]


@pytest.mark.parametrize(
    ("failed_recording_url", "error_class", "retryable"),
    [
        (404, DefinitiveRecordingDownloadError, False),
        (503, RetryableRecordingDownloadError, True),
    ],
    indirect=["failed_recording_url"],
)
def test_sentry_download_failure_excludes_signed_url(
    sentry_events: SentryEvents,
    failed_recording_url: str,
    caplog,
    error_class,
    retryable,
) -> None:
    """A failed download excludes signed URLs from logs, locals and breadcrumbs."""
    with caplog.at_level(logging.INFO):
        try:
            FileService()._download_from_cloud_storage_url(failed_recording_url)
        except error_class as exc:
            assert exc.__cause__ is None
            assert exc.__suppress_context__
            assert exc.args[1] == redact_url(failed_recording_url)
            sentry_sdk.capture_exception()
        else:
            pytest.fail("the download should have failed")

    [event] = sentry_events()
    assert CANARY not in event
    assert CANARY not in caplog.text
    status = 503 if retryable else 404
    message = (
        f"Recording download failed | error_type=HTTPError http_status={status}"
        f" retryable={retryable}"
    )
    redacted_url = redact_url(failed_recording_url)
    parsed = json.loads(event)
    [exception] = parsed["exception"]["values"]
    assert exception["type"] == error_class.__name__
    assert exception["value"] == message
    assert parsed["extra"]["upstream_url"] == redacted_url
    download_vars = next(
        frame_vars for frame_vars in _local_vars(event) if "extension" in frame_vars
    )
    assert download_vars["extension"] == "'.mp4'"
    assert download_vars["cloud_storage_url"] == "[Filtered]"
    assert download_vars["status_code"] == str(status)
    assert download_vars["retryable"] == str(retryable)
    breadcrumbs = parsed["breadcrumbs"]["values"]
    assert any(crumb.get("type") == "http" for crumb in breadcrumbs)
    assert any(
        crumb.get("category") == "summary.core.file_service" for crumb in breadcrumbs
    )
    assert all("message" not in crumb and "data" not in crumb for crumb in breadcrumbs)

    [error_log] = [
        record
        for record in caplog.records
        if record.name == file_service.__name__ and record.levelno == logging.ERROR
    ]
    EventHandler().handle(error_log)
    _, log_event = sentry_events()
    assert CANARY not in log_event
    parsed_log = json.loads(log_event)
    assert parsed_log["logentry"]["formatted"] == message
    assert parsed_log["extra"]["upstream_url"] == redacted_url


def test_sentry_chained_http_error_excludes_signed_url(
    sentry_events: SentryEvents, failed_recording_url: str
) -> None:
    """Sentry also filters signed URLs in explicitly chained HTTP errors."""
    try:
        try:
            response = requests.get(failed_recording_url, timeout=5)
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise RuntimeError("Download failed") from exc
    except RuntimeError:
        sentry_sdk.capture_exception()

    [event] = sentry_events()
    assert CANARY not in event
    exceptions = json.loads(event)["exception"]["values"]
    assert [item["type"] for item in exceptions] == [
        "HTTPError",
        "RuntimeError",
    ]
    assert redact_url(failed_recording_url) in exceptions[0]["value"]
    assert exceptions[1]["value"] == "Download failed"


def test_sentry_excludes_webhook_debug_content(
    sentry_events: SentryEvents, monkeypatch, settings_override, caplog
) -> None:
    """Raw DEBUG responses stay in application logs and out of Sentry events."""
    monkeypatch.setattr(webhook_service, "settings", settings_override)
    signed_url = f"https://storage.example.com/result?signature={CANARY}"
    response = Mock(status_code=200)
    response.json.return_value = {
        "id": "document-123",
        "content": CANARY,
        "url": signed_url,
    }
    monkeypatch.setattr(webhook_service.requests, "post", Mock(return_value=response))
    with caplog.at_level(logging.DEBUG):
        webhook_service.call_webhook_v2(
            tenant_id="test-tenant",
            payload=SummarizeWebhookSuccessPayload(
                job_id="job", summary_data_url=signed_url
            ),
        )
        try:
            raise RuntimeError("A later failure")
        except RuntimeError:
            sentry_sdk.capture_exception()

    assert CANARY in caplog.text
    [event] = sentry_events()
    assert CANARY not in event
    assert any(
        crumb.get("category") == "summary.core.webhook_service"
        and crumb.get("level") == "debug"
        for crumb in json.loads(event)["breadcrumbs"]["values"]
    )


def _transcript() -> WhisperXResponse:
    return WhisperXResponse.model_validate(
        {
            "segments": [
                {
                    "start": 0.0,
                    "end": 1.0,
                    "text": f"I don't know {CANARY}",
                    "speaker": "SPEAKER_01",
                    "words": [
                        {
                            "word": CANARY,
                            "start": 0.0,
                            "end": 1.0,
                            "score": 0.9,
                            "speaker": "SPEAKER_01",
                        }
                    ],
                }
            ]
        }
    )


def _local_vars(event: str) -> list[dict]:
    """Return the local variables of every frame of the event."""
    return [
        frame.get("vars", {})
        for exception in json.loads(event)["exception"]["values"]
        for frame in exception["stacktrace"]["frames"]
    ]


@pytest.fixture
def s3_stubber(monkeypatch: pytest.MonkeyPatch) -> Iterator[Stubber]:
    """Stub the S3 client built by the file service."""
    monkeypatch.setattr(
        file_service,
        "settings",
        file_service.settings.model_copy(
            update={
                "aws_s3_endpoint_url": "garage:9000",
                "aws_s3_secure_access": False,
                "aws_s3_region_name": "fr-par",
                "aws_storage_bucket_name": "meet-media-storage",
            }
        ),
    )
    stubber = Stubber(file_service._build_s3_client())
    stubber.activate()
    monkeypatch.setattr(file_service, "_build_s3_client", lambda: stubber.client)
    yield stubber
    stubber.assert_no_pending_responses()


@pytest.mark.parametrize(
    ("kind", "path"),
    [("transcript", "transcripts/job-1.json"), ("summary", "summaries/job-1.txt")],
)
def test_sentry_upload_failure_redacts_content(
    sentry_events: SentryEvents, s3_stubber: Stubber, kind: str, path: str
) -> None:
    """S3 upload errors omit meeting content and the response's free-form text."""
    s3_stubber.add_client_error(
        "put_object",
        service_error_code="InvalidDigest",
        service_message=f"Untrusted storage response {CANARY}",
        http_status_code=400,
    )
    content = (
        {"transcript": _transcript()} if kind == "transcript" else {"summary": CANARY}
    )

    with pytest.raises(FileServiceException) as raised:
        getattr(FileService(), f"store_{kind}")(job_id="job-1", **content)
    sentry_sdk.capture_exception(raised.value)

    [event] = sentry_events()
    assert CANARY not in event
    parsed = json.loads(event)
    [exception] = parsed["exception"]["values"]
    assert exception["value"] == (
        "S3 upload failed | error_type=ClientError http_status=400"
    )
    assert parsed["extra"]["upstream_url"] == raised.value.upstream_url

    store_vars = next(
        frame_vars for frame_vars in _local_vars(event) if f"{kind}_path" in frame_vars
    )
    assert store_vars["job_id"] == "'job-1'"
    assert store_vars[f"{kind}_path"] == repr(path)
    assert store_vars["data"] == "[Filtered]"
    assert store_vars[kind] == "[Filtered]"


def test_sentry_llm_failure_redacts_prompts(
    sentry_events: SentryEvents, caplog
) -> None:
    """A failed LLM call does not send the prompts, even from OpenAI internals."""
    client = openai.OpenAI(
        api_key="test-key",
        base_url="https://llm.example.com/v1",
        max_retries=0,
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(500))
        ),
    )
    observability = Mock(is_enabled=False)
    observability.get_openai_client.return_value = client

    try:
        LLMService(observability).call(
            system_prompt="Summarize this meeting.",
            user_prompt=f"Transcript: {CANARY}",
            name="tldr",
        )
    except LLMException as exc:
        assert "error_type=InternalServerError http_status=500" in str(exc)
        assert exc.args[1] == "https://llm.example.com/v1/chat/completions"
        sentry_sdk.capture_exception()
    else:
        pytest.fail("the LLM call should have failed")

    [event] = sentry_events()
    assert CANARY not in event
    assert CANARY not in caplog.text
    parsed = json.loads(event)
    assert parsed["exception"]["values"][0]["value"] == (
        "LLM call failed | error_type=InternalServerError http_status=500"
    )
    assert (
        parsed["extra"]["upstream_url"] == "https://llm.example.com/v1/chat/completions"
    )
    assert (
        "LLM call failed | error_type=InternalServerError http_status=500"
        in caplog.text
    )


def test_sentry_redacts_whisperx_response_without_segments(sentry_events, monkeypatch):
    """Keep the transcript out of Sentry when WhisperX omits segments."""
    storage = Mock()
    storage.prepare_audio_file.return_value = nullcontext((Mock(), {"duration": 1}))
    monkeypatch.setattr(celery_worker, "file_service", storage)
    manager = Mock()
    monkeypatch.setattr(celery_worker, "metadata_manager", manager)
    response = Mock(status_code=200)
    response.json.return_value = {"text": CANARY}
    monkeypatch.setattr(celery_worker.requests, "post", Mock(return_value=response))

    with pytest.raises(CleanedValidationError, match="segments") as raised:
        celery_worker.process_audio_transcribe_v2_task.run(
            {
                "user_sub": "user",
                "tenant_id": "test-tenant",
                "received_at": "2026-01-01T10:00:00Z",
                "cloud_storage_url": "https://example.com/audio.wav",
                "language": "en",
            }
        )

    manager.track_transcription_metadata.assert_not_called()
    sentry_sdk.capture_exception(raised.value)
    [event] = sentry_events()
    assert CANARY not in event


def test_init_sentry_uses_the_event_scrubber(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sentry is initialized with local variables and the content scrubber."""
    settings = sentry_module.get_settings().model_copy(
        update={"sentry_is_enabled": True, "sentry_dsn": "https://k@example.com/1"}
    )
    monkeypatch.setattr(sentry_module, "get_settings", lambda: settings)
    init = Mock()
    monkeypatch.setattr(sentry_module.sentry_sdk, "init", init)

    sentry_module.init_sentry()

    init.assert_called_once()
    kwargs = init.call_args.kwargs
    assert kwargs["release"] == version("summary")
    assert kwargs["send_default_pii"] is False
    assert kwargs["max_request_body_size"] == "never"
    assert kwargs["include_local_variables"] is True
    denylist = kwargs["event_scrubber"].denylist
    assert {"data", "transcript", "content", "summary", "password"} <= set(denylist)


def test_init_sentry_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sentry is not initialized when disabled."""
    settings = sentry_module.get_settings().model_copy(
        update={"sentry_is_enabled": False, "sentry_dsn": "https://k@example.com/1"}
    )
    monkeypatch.setattr(sentry_module, "get_settings", lambda: settings)
    init = Mock()
    monkeypatch.setattr(sentry_module.sentry_sdk, "init", init)

    sentry_module.init_sentry()

    init.assert_not_called()


@pytest.mark.parametrize(
    ("path", "recording_tag"),
    [
        (
            "recordings/5f2a8c1e-3b7d-4e9a-8c6f-1d2e3f4a5b6c.ogg",
            {"recording_id": "5f2a8c1e-3b7d-4e9a-8c6f-1d2e3f4a5b6c"},
        ),
        (
            "recordings/5f2a8c1e-3b7d-4e9a-8c6f-1d2e3f4a5b6c.mp4",
            {"recording_id": "5f2a8c1e-3b7d-4e9a-8c6f-1d2e3f4a5b6c"},
        ),
        (
            "recordings/5f2a8c1e-3b7d-4e9a-8c6f-1d2e3f4a5b6c.mp3",
            {"recording_id": "5f2a8c1e-3b7d-4e9a-8c6f-1d2e3f4a5b6c"},
        ),
        ("audio.mp3", {}),
    ],
)
def test_sentry_task_events_identify_recording_and_owner(
    sentry_events: SentryEvents,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    recording_tag: dict,
) -> None:
    """Errors of a task carry its owner and the recording ID found in the URL."""
    monkeypatch.setattr(celery_worker, "metadata_manager", Mock())
    payload = {
        "user_sub": "owner-sub",
        "user_email": "owner@example.com",
        "cloud_storage_url": f"https://storage.example.com/bucket/{path}"
        f"?X-Amz-Signature={CANARY}",
        "language": "en",
        "tenant_id": "test-tenant",
        "received_at": "2026-01-01T00:00:00Z",
    }

    with sentry_sdk.isolation_scope():
        celery_worker.task_started_transcript(task_id="task-1", args=[payload])
        sentry_sdk.capture_message("Docs delivery failed")

    [event] = sentry_events()
    assert CANARY not in event
    parsed = json.loads(event)
    assert parsed["user"] == {"id": "owner-sub"}
    assert parsed["tags"] == {"user_email": "owner@example.com", **recording_tag}
