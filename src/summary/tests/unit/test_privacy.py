"""Regression tests for observability privacy boundaries."""

import logging
from contextlib import nullcontext
from io import BytesIO
from unittest.mock import Mock

import pytest
import requests
import responses
from celery.exceptions import Retry

from summary.core import analytics, celery_worker, docs_service, webhook_service
from summary.core.exceptions import DefinitiveHTTPError, RetryableHTTPError
from summary.core.file_service import (
    CorruptedAudioFile,
    FileService,
    FileServiceException,
)
from summary.core.llm_service import LLMException, LLMService
from summary.core.privacy import redact_url
from summary.core.sentry import before_breadcrumb, before_send
from summary.core.shared_models import SummarizeWebhookSuccessPayload

CANARY = "sensitive-canary"
URL = f"https://user:password@example.com/file?signature={CANARY}#fragment"


def test_url_redaction():
    """Credentials and signed query strings are removed."""
    assert redact_url(URL) == "https://example.com/file?[redacted]"


def test_sentry_scrubs_events_and_breadcrumbs():
    """Keep application text and scrub URLs, request data, and breadcrumbs."""
    redacted_url = "https://example.com/file?[redacted]"
    event = {
        "request": {"url": URL, "data": CANARY, "query_string": CANARY},
        "logentry": {
            "message": "Download failed at %s",
            "formatted": f"Download failed at {URL}",
            "params": (URL,),
        },
        "exception": {
            "values": [
                {
                    "type": "ValueError",
                    "value": f"Download failed at {URL}",
                    "stacktrace": {"frames": [{"vars": {"job_id": "job-1"}}]},
                }
            ]
        },
        "extra": {"url": URL},
    }
    result = before_send(event, {})
    assert CANARY not in str(result)
    assert result["request"] == {"url": redacted_url}
    assert result["logentry"] == {
        "message": "Download failed at %s",
        "formatted": f"Download failed at {redacted_url}",
        "params": [redacted_url],
    }
    assert result["exception"]["values"][0]["type"] == "ValueError"
    assert result["exception"]["values"][0]["value"] == (
        f"Download failed at {redacted_url}"
    )
    assert result["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"] == {
        "job_id": "job-1"
    }
    assert before_breadcrumb({"message": CANARY, "data": {"url": URL}}, {}) == {}


@pytest.mark.parametrize("scheme", ["http", "HTTP", "hTtP", "https", "HTTPS", "hTtPs"])
def test_sentry_url_scrubbing_is_case_insensitive(scheme):
    """Scheme casing cannot bypass redaction of URLs nested in event strings."""
    event = {
        "extra": {
            "nested": [
                {
                    "detail": (
                        f"prefix <{scheme}://user:password@example.com/Path"
                        f"?signature={CANARY}#fragment> suffix"
                    )
                }
            ]
        }
    }
    result = before_send(event, {})
    assert result["extra"]["nested"][0]["detail"] == (
        f"prefix <{scheme.lower()}://example.com/Path?[redacted]> suffix"
    )
    assert CANARY not in str(result)


def test_llm_exception_does_not_include_upstream_message(caplog):
    """LLM failures retain their category without logging upstream text."""
    observability = Mock(is_enabled=False)
    observability.get_openai_client.return_value.chat.completions.create.side_effect = (
        ValueError(CANARY)
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(LLMException) as exc:
        LLMService(observability).call("system", CANARY, "test")
    assert "error_type=ValueError http_status=None" in str(exc.value)
    assert CANARY not in str(exc.value)
    assert CANARY not in caplog.text
    assert exc.value.__suppress_context__


@pytest.mark.parametrize("log_level", [logging.DEBUG, logging.INFO])
def test_webhook_content_is_only_logged_at_debug(
    monkeypatch, caplog, settings_override, log_level
):
    """DEBUG retains response content; INFO and above only contain metadata."""
    monkeypatch.setattr(webhook_service, "settings", settings_override)
    response = Mock(status_code=200)
    response.json.return_value = {"id": "document-123", "content": CANARY}
    monkeypatch.setattr(webhook_service.requests, "post", Mock(return_value=response))
    payload = SummarizeWebhookSuccessPayload(job_id="job", summary_data_url=URL)
    with caplog.at_level(log_level):
        webhook_service.call_webhook_v2(tenant_id="test-tenant", payload=payload)
    assert (
        webhook_service.requests.post.call_args.kwargs["json"]["summary_data_url"]
        == URL
    )
    assert all(
        CANARY not in record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.INFO
    )
    if log_level == logging.DEBUG:
        assert any(
            record.levelno == logging.DEBUG and CANARY in record.getMessage()
            for record in caplog.records
        )
    else:
        assert CANARY not in caplog.text
    assert "Document document-123 submitted (HTTP 200)" in caplog.text


def test_webhook_failure_keeps_retry_category(monkeypatch, settings_override, caplog):
    """Webhook exceptions remain retryable without upstream text."""
    monkeypatch.setattr(webhook_service, "settings", settings_override)
    monkeypatch.setattr(
        webhook_service.requests,
        "post",
        Mock(side_effect=requests.ReadTimeout(URL)),
    )
    payload = SummarizeWebhookSuccessPayload(job_id="job", summary_data_url=URL)
    with pytest.raises(RetryableHTTPError) as exc:
        webhook_service.call_webhook_v2(tenant_id="test-tenant", payload=payload)
    assert isinstance(
        exc.value, tuple(celery_worker.call_webhook_v2_task.autoretry_for)
    )
    assert "error_type=ReadTimeout http_status=None" in str(exc.value)
    assert CANARY not in str(exc.value)
    assert exc.value.__suppress_context__
    assert (
        "Webhook delivery failed | error_type=ReadTimeout http_status=None"
        in caplog.text
    )
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    ("status", "error_class"), [(403, DefinitiveHTTPError), (503, RetryableHTTPError)]
)
def test_webhook_http_failure_logs_status(
    monkeypatch, settings_override, caplog, status, error_class
):
    """Webhook status failures retain their status and use the shared retry policy."""
    monkeypatch.setattr(webhook_service, "settings", settings_override)
    tenant = settings_override.get_authorized_tenant(tenant_id="test-tenant")
    payload = SummarizeWebhookSuccessPayload(job_id="job", summary_data_url=URL)
    with responses.RequestsMock() as upstream:
        upstream.post(tenant.webhook_url, status=status, body=CANARY)
        with pytest.raises(error_class, match="Webhook delivery failed") as exc:
            webhook_service.call_webhook_v2(tenant_id=tenant.id, payload=payload)
    assert f"error_type=HTTPError http_status={status}" in str(exc.value)
    assert (
        f"Webhook delivery failed | error_type=HTTPError http_status={status}"
        in caplog.text
    )
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    ("status", "error_class", "attempts"),
    [(403, DefinitiveHTTPError, 1), (503, RetryableHTTPError, 2)],
)
def test_docs_logs_final_status_after_retries(
    monkeypatch, caplog, status, error_class, attempts
):
    """Docs exposes the final HTTP status and classifies it for task retries."""
    settings = docs_service.settings.model_copy(
        update={"webhook_max_retries": 1, "webhook_status_forcelist": [503]}
    )
    monkeypatch.setattr(docs_service, "settings", settings)
    url = f"https://example.com/docs?signature={CANARY}"
    with responses.RequestsMock() as upstream:
        failure = upstream.post(url, status=status, body=CANARY)
        with pytest.raises(error_class, match="Docs delivery failed") as exc:
            docs_service._post_with_retries(url=url, data={"content": CANARY})
        assert failure.call_count == attempts
    assert exc.value.__suppress_context__
    assert f"error_type=HTTPError http_status={status}" in str(exc.value)
    assert exc.value.args[1] == "https://example.com/docs?[redacted]"
    assert (
        f"Docs delivery failed | error_type=HTTPError http_status={status}"
        in caplog.text
    )
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    ("status", "expected_error", "error_type"),
    [
        (400, CorruptedAudioFile, "HTTPError"),
        (401, DefinitiveHTTPError, "HTTPError"),
        (503, RetryableHTTPError, "HTTPError"),
        (200, RetryableHTTPError, "JSONDecodeError"),
        (None, RetryableHTTPError, "ReadTimeout"),
    ],
)
def test_whisperx_failure_keeps_safe_diagnostics(
    monkeypatch, caplog, status, expected_error, error_type
):
    """WhisperX logs failure metadata and keeps the existing task outcomes."""
    monkeypatch.setattr(
        celery_worker.file_service,
        "prepare_audio_file",
        Mock(return_value=nullcontext((BytesIO(b"audio"), {"duration": 1}))),
    )
    monkeypatch.setattr(celery_worker, "metadata_manager", Mock())
    url = f"{celery_worker.settings.whisperx_base_url.rstrip('/')}/audio/transcriptions"
    with responses.RequestsMock() as upstream:
        if status is None:
            upstream.post(url, body=requests.ReadTimeout(URL))
        else:
            upstream.post(url, status=status, body=CANARY)
        with pytest.raises(expected_error) as exc:
            celery_worker.transcribe_audio(
                task_id="job", language="en", cloud_storage_url=URL, raises=True
            )
    assert exc.value.__suppress_context__
    details = f"error_type={error_type} http_status={status}"
    assert details in str(exc.value)
    assert exc.value.args[1] == url
    assert any(
        record.levelno == logging.ERROR and details in record.getMessage()
        for record in caplog.records
    )
    assert CANARY not in str(exc.value)
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    ("status", "error_type"), [(404, "HTTPError"), (200, "JSONDecodeError")]
)
def test_metadata_download_failures_are_safe(caplog, status, error_type):
    """Metadata failures keep the status and conceal signed URLs and JSON."""
    url = f"https://example.com/metadata?signature={CANARY}"
    with responses.RequestsMock() as upstream:
        upstream.get(url, status=status, body=CANARY)
        with pytest.raises(
            FileServiceException, match="Metadata download failed"
        ) as exc:
            FileService().read_cloud_storage_json(url)
    assert exc.value.__suppress_context__
    assert f"error_type={error_type} http_status={status}" in str(exc.value)
    assert exc.value.args[1] == "https://example.com/metadata?[redacted]"
    assert f"error_type={error_type} http_status={status}" in caplog.text
    assert CANARY not in caplog.text


@pytest.mark.parametrize(
    ("error_class", "status"), [(RetryableHTTPError, 503), (DefinitiveHTTPError, 403)]
)
def test_safe_http_error_round_trips_through_celery(error_class, status):
    """Celery preserves the exception class and redacted diagnostic arguments."""
    error = error_class("Webhook delivery failed", URL, "HTTPError", status)
    backend = celery_worker.celery.backend

    restored = backend.exception_to_python(backend.prepare_exception(error))

    assert type(restored) is error_class
    assert restored.args == error.args
    assert CANARY not in str(restored)


@pytest.mark.parametrize(
    ("error_class", "status", "expected_error"),
    [(RetryableHTTPError, 503, Retry), (DefinitiveHTTPError, 403, DefinitiveHTTPError)],
)
def test_summary_task_only_retries_retryable_http_errors(
    monkeypatch, error_class, status, expected_error
):
    """The summary task's general retry rule excludes definitive HTTP failures."""
    error = error_class("Docs delivery failed", URL, "HTTPError", status)
    monkeypatch.setattr(
        celery_worker, "summarize_transcription_internals", Mock(side_effect=error)
    )
    task = celery_worker.summarize_v2_task
    retry = Mock(side_effect=Retry)
    monkeypatch.setattr(task, "retry", retry)
    with pytest.raises(expected_error):
        task.run(
            {
                "tenant_id": "test-tenant",
                "user_sub": "user",
                "received_at": "2026-01-01T10:00:00Z",
                "content": "transcript",
            }
        )
    if expected_error is Retry:
        retry.assert_called_once_with(exc=error)
    else:
        retry.assert_not_called()


def test_analytics_failure_does_not_chain_payload(monkeypatch):
    """Analytics errors do not expose arbitrary client exception text."""
    client = analytics.Analytics()
    client._client = Mock()
    client._client.capture.side_effect = ValueError(CANARY)
    with pytest.raises(analytics.AnalyticsException) as exc:
        client.capture("event", "user")
    assert CANARY not in str(exc.value)
    assert exc.value.__suppress_context__


@pytest.mark.parametrize("log_level", [logging.DEBUG, logging.INFO, logging.ERROR])
def test_celery_log_filter_respects_log_level(log_level):
    """Celery trace values remain available in DEBUG only."""
    record = logging.LogRecord(
        "celery.app.trace", log_level, "", 0, "%s", (CANARY,), None
    )
    record.data = {"name": "task", "id": "job", "return_value": URL}
    assert celery_worker.CeleryLogPrivacyFilter().filter(record)
    if log_level == logging.DEBUG:
        assert CANARY in record.getMessage()
        assert record.data["return_value"] == URL
    else:
        assert CANARY not in record.getMessage()
        assert record.data == {}


def test_task_arguments_have_private_display_representations(monkeypatch):
    """The actual task arguments are delivered but their event repr is hidden."""
    publish = Mock()
    monkeypatch.setattr(celery_worker.Task, "apply_async", publish)
    task = celery_worker.PrivateTask()
    task.apply_async(args=[CANARY], kwargs={"url": URL})
    assert publish.call_args.kwargs["args"] == [CANARY]
    assert publish.call_args.kwargs["argsrepr"] == "[Filtered]"
    assert publish.call_args.kwargs["kwargsrepr"] == "[Filtered]"


def test_analytics_source_url_removes_signature():
    """Task analytics keeps the source path without credentials or signature."""
    from datetime import datetime, timezone  # noqa: PLC0415

    from summary.core.models import TranscribeTaskJob  # noqa: PLC0415

    manager = analytics.MetadataManager()
    manager._is_disabled = False
    manager.has_task_id = Mock(return_value=False)
    manager._save_metadata = Mock()
    payload = TranscribeTaskJob(
        user_sub="user",
        tenant_id="tenant",
        cloud_storage_url=URL,
        language="en",
        received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    manager.create("job", payload)
    metadata = manager._save_metadata.call_args.args[1]
    assert metadata["source_url"] == "https://example.com/file?[redacted]"
    assert CANARY not in str(metadata)


def test_invalid_llm_json_is_sanitized():
    """Invalid structured LLM output retains a retryable LLM category."""
    with pytest.raises(LLMException) as exc:
        celery_worker.parse_llm_json(CANARY)
    assert CANARY not in str(exc.value)
    assert exc.value.__suppress_context__


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (None, "[redacted]"),
        ("example.com/path", "[redacted]"),
        ("ftp://example.com/path", "[redacted]"),
        ("https:///path", "[redacted]"),
        ("https://[invalid?secret=value", "[redacted]"),
        ("https://example.com/path#fragment", "https://example.com/path"),
        ("https://example.com/path#fragment?secret", "https://example.com/path"),
        ("https://example.com/path?", "https://example.com/path?[redacted]"),
    ],
)
def test_redact_url_edge_cases(url, expected):
    """Malformed and non-string URLs do not expose credentials or query data."""
    assert redact_url(url) == expected
