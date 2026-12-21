"""Errors suitable for logging and transport."""

from collections.abc import Collection
from typing import get_args

from pydantic import SecretStr, ValidationError
from pydantic_core import ErrorType, PydanticCustomError
from requests import RequestException
from requests.exceptions import InvalidSchema, InvalidURL, MissingSchema, URLRequired

from summary.core.privacy import redact_url

_BUILTIN_ERROR_TYPES = frozenset(get_args(ErrorType))


class RedactedHTTPError(Exception):
    """An upstream failure with diagnostics safe for logs and task results."""

    def __init__(
        self,
        message: str,
        url: str,
        error_type: str,
        status_code: int | None,
        retryable: bool | None = None,
    ) -> None:
        """Store only the operation, redacted URL, and safe metadata in the args."""
        super().__init__(message, redact_url(url), error_type, status_code, retryable)

    @property
    def upstream_url(self) -> str:
        """Return the redacted endpoint stored for diagnostics."""
        return self.args[1]

    def __str__(self) -> str:
        """Summarize the upstream failure."""
        message, _, error_type, status_code, retryable = self.args
        details = f"{message} | error_type={error_type} http_status={status_code}"
        if retryable is not None:
            details += f" retryable={retryable}"
        return details


class RetryableHTTPError(RedactedHTTPError):
    """An upstream failure eligible for a task retry."""


class DefinitiveHTTPError(RedactedHTTPError):
    """An upstream failure that should fail the task immediately."""


def request_error_class(
    exc: RequestException, retryable_statuses: Collection[int] | None = None
) -> type[RetryableHTTPError] | type[DefinitiveHTTPError]:
    """Classify request failures using the configured statuses by default."""
    if exc.response is not None:
        if retryable_statuses is None:
            # Config imports this module through the shared types.
            from summary.core.config import get_settings  # noqa: PLC0415

            retryable_statuses = get_settings().http_retryable_status_list
        retryable = exc.response.status_code in retryable_statuses
    else:
        retryable = not isinstance(
            exc, (InvalidURL, InvalidSchema, MissingSchema, URLRequired)
        )
    return RetryableHTTPError if retryable else DefinitiveHTTPError


def clean_validation_errors(errors: list[dict]) -> list[dict]:
    """Mask SecretStr values, including those nested in validation input."""

    def clean(value):
        if isinstance(value, SecretStr):
            return "[redacted]"
        if isinstance(value, Exception):
            # Do not retain validator exception objects, whose args may hold secrets.
            return str(value)
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, tuple):
            return tuple(clean(item) for item in value)
        return value

    return clean(errors)


class CleanedValidationError(ValidationError):
    """A new Pydantic exception with secret inputs replaced by a marker."""

    def __init__(self, error, *args, secret_input=False, **kwargs):
        """State is initialized by Pydantic during __new__."""

    def __new__(cls, error, *args, secret_input=False, **kwargs):
        """Accept an original error, or Pydantic's native construction arguments."""
        if not isinstance(error, ValidationError):
            # Pydantic uses this path when constructing or unpickling the error.
            return super().__new__(cls, error, *args, **kwargs)

        details = clean_validation_errors(error.errors(include_url=False))
        for detail in details:
            if secret_input:
                # An adapter may have received the unwrapped value of a SecretStr.
                detail["input"] = "[redacted]"
        return cls._from_details(error.title, details)

    @classmethod
    def _from_details(cls, title, details):
        """Reconstruct builtin and custom Pydantic error codes."""
        for detail in details:
            if detail["type"] not in _BUILTIN_ERROR_TYPES:
                detail["type"] = PydanticCustomError(
                    detail["type"], detail["msg"], detail.get("ctx")
                )
        return cls.from_exception_data(title, details, hide_input=True)

    def __reduce__(self):
        """Preserve custom error codes when Celery pickles the exception."""
        return self._from_details, (self.title, self.errors(include_url=False))
