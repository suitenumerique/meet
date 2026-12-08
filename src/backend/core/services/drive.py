"""Client for La Suite Drive's external API (resource server).

Drive exposes `/external_api/v1.0/*` to applications calling it on behalf of a
user, with either the user's OIDC access token or a token exchanged with Menshen.
See https://github.com/suitenumerique/drive/blob/main/docs/resource_server.md
"""

import logging
from urllib.parse import urlparse, urlunparse

import requests
from requests_toolbelt import StreamingIterator

logger = logging.getLogger(__name__)

# (connect, read) timeouts, in seconds. The upload one covers a
# whole recording being relayed to Drive's object storage.
API_TIMEOUT = (10, 30)
UPLOAD_TIMEOUT = (10, 1800)


class DriveError(Exception):
    """Raised when Drive's external API cannot fulfill a request."""

    def __init__(self, message: str, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code

    @classmethod
    def from_request_exception(cls, message: str, exc: requests.RequestException):
        """Build the error from a failed `requests` call, with its status code."""

        response = getattr(exc, "response", None)

        if response is None:
            # No answer at all: connection error, timeout...
            return cls(message)

        status_code = response.status_code
        return cls(f"{message} ({status_code})", status_code=status_code)


class LasuiteDriveClient:
    """Access Drive's external API on behalf of a user.

    The client is bound to a single user token: every call is performed as that
    user, and Drive applies its own permissions accordingly.
    """

    def __init__(
        self, token: str, *, base_url: str, upload_storage_netloc: str | None = None
    ):
        """Prepare a session authenticated with the user's token.

        `upload_storage_netloc`, development only, is the `host:port` to reach
        Drive's object storage at, see `_resolve_upload_target`.
        """

        self._base_url = (base_url or "").rstrip("/")
        self._upload_storage_netloc = upload_storage_netloc

        if not self._base_url:
            raise DriveError("Drive API is not configured: no base URL.")

        if not token:
            raise DriveError("A token is required to call Drive.")

        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
        )

    def __enter__(self):
        """Allow use as a context manager, closing the session on exit."""
        return self

    def __exit__(self, *args):
        """Close the underlying HTTP session."""
        self.close()

    def close(self):
        """Release the underlying HTTP session."""
        self._session.close()

    def _request(self, method, path, **kwargs):
        """Perform an authenticated call to the external API and return its body."""

        url = f"{self._base_url}{path}"
        kwargs.setdefault("timeout", API_TIMEOUT)

        try:
            response = self._session.request(method, url, **kwargs)
            response.raise_for_status()
        except requests.RequestException as exc:
            raise DriveError.from_request_exception(
                f"Drive call failed: {method} {path}", exc
            ) from exc

        if not response.content:
            return None

        try:
            return response.json()
        except ValueError as exc:
            raise DriveError(f"Drive returned a non-JSON body for {path}") from exc

    def find_root_folder(self, title: str) -> dict | None:
        """Return the folder titled `title` the user created at the root of Drive.

        Drive's title filter is a case-insensitive "contains" match, and the
        listing also holds items shared with the user: keep only an exact match,
        at the root, created by the user.
        """

        body = self._request(
            "GET",
            "/items/",
            params={"type": "folder", "title": title, "is_creator_me": "true"},
        )
        items = body.get("results", []) if isinstance(body, dict) else body or []

        return next(
            (
                item
                for item in items
                if item.get("type") == "folder"
                and item.get("title") == title
                and item.get("depth") == 1
            ),
            None,
        )

    def create_folder(self, title: str) -> dict:
        """Create a folder at the root of the user's Drive and return it."""

        return self._request("POST", "/items/", json={"type": "folder", "title": title})

    def create_file(
        self, *, filename: str, size: int, parent_id: str | None = None
    ) -> dict:
        """Create a file item, in `parent_id` or at the root, and return it.

        The returned item carries a `policy`: the presigned URL the content has
        to be uploaded to. Drive reserves `size` bytes and signs the URL for
        exactly that length.
        """

        path = f"/items/{parent_id}/children/" if parent_id else "/items/"
        item = self._request(
            "POST",
            path,
            json={"type": "file", "filename": filename, "size": size},
        )

        if not item or not item.get("policy"):
            raise DriveError(
                f"Drive did not return an upload policy for file '{filename}'."
            )

        return item

    def delete_item(self, item_id: str) -> None:
        """Delete an item, which Drive moves to the user's trash.

        Requires the `destroy` action on items in Drive's EXTERNAL_API setting.
        """

        self._request("DELETE", f"/items/{item_id}/")

    def _resolve_upload_target(self, policy_url: str) -> tuple[str, str | None]:
        """Return the address to connect to, and the `Host` header to send.

        Drive signs its upload URLs with the object storage domain meant for
        browsers, which may not resolve from dev split docker compose setup.
        The signature covers the `Host` header, so we swap the address we connect
        to but keep announcing the original host.
        """

        override = self._upload_storage_netloc

        if not override:
            return policy_url, None

        parsed = urlparse(policy_url)
        return urlunparse(parsed._replace(netloc=override)), parsed.netloc

    def upload_content(self, *, policy_url: str, stream, content_length, content_type):
        """Push `stream` to the presigned URL, without buffering it as a whole."""

        url, host_header = self._resolve_upload_target(policy_url)

        # `StreamingIterator` makes `requests` send the size instead of chunking the
        # body, which presigned S3 uploads reject.
        headers = {
            "Content-Type": content_type,
            "x-amz-acl": "private",
        }

        if host_header:
            headers["Host"] = host_header

        try:
            # A bare `requests.put`, not the authenticated session: the presigned
            # URL carries its own credentials
            response = requests.put(
                url,
                data=StreamingIterator(content_length, stream),
                headers=headers,
                timeout=UPLOAD_TIMEOUT,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise DriveError.from_request_exception(
                "Upload to Drive's object storage failed", exc
            ) from exc

    def complete_upload(self, item_id: str) -> None:
        """Inform Drive that the upload is over, making the file available."""

        self._request("POST", f"/items/{item_id}/upload-ended/", json={})

    def share_with_emails(self, item_id: str, emails: list[str], role: str) -> None:
        """Give `role` on an item to these emails.

        Lasuite Drive handles the notification of users. The batch is all or nothing,
        of at most Drive's `BATCH_SHARE_MAX_ROWS` emails.
        """

        self._request(
            "POST",
            f"/items/{item_id}/batch-share/",
            json={"rows": [{"email": email, "role": role} for email in emails]},
        )
