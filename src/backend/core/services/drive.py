"""Client for La Suite Drive's external API (resource server).

Drive exposes `/external_api/v1.0/*` to applications calling it on behalf of a
user, with either the user's OIDC access token or a token exchanged with Menshen.
See https://github.com/suitenumerique/drive/blob/main/docs/resource_server.md
"""

import logging
from collections.abc import Iterable

import httpx2

logger = logging.getLogger(__name__)

# Timeouts, in seconds. Once connected, they bound each read and write, not the
# whole exchange: a long upload goes on for as long as it makes progress.
CONNECT_TIMEOUT = 10
DEFAULT_API_TIMEOUT = 30
DEFAULT_UPLOAD_TIMEOUT = 300

# Items requested per page when listing; Drive caps it at its MAX_PAGE_SIZE (200).
LIST_PAGE_SIZE = 100


class DriveError(Exception):
    """Raised when Drive's external API cannot fulfill a request."""

    def __init__(self, message: str, *, status_code=None, detail=None, code=None):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail
        self.code = code

    @classmethod
    def from_http_error(cls, message: str, exc: httpx2.HTTPError):
        """Build the error from a failed HTTP call, with its status code."""

        if not isinstance(exc, httpx2.HTTPStatusError):
            # No answer at all: connection error, timeout...
            return cls(message)

        status_code = exc.response.status_code
        detail, code = read_error(exc.response)
        return cls(
            f"{message} ({status_code})",
            status_code=status_code,
            detail=detail,
            code=code,
        )


def read_error(response: httpx2.Response) -> tuple[str | None, str | None]:
    """Return the detail and the code of the error Drive answered, if any.

    Drive standardizes its errors, `{"errors": [{"code": ..., "detail": ...}]}`: the
    first one is read.

    The body may be anything: the object storage answers XML, a proxy HTML.
    """

    try:
        error = response.json()["errors"][0]
        detail, code = error.get("detail"), error.get("code")
    except ValueError, LookupError, TypeError, AttributeError, httpx2.StreamError:
        return None, None

    return (
        detail if isinstance(detail, str) else None,
        code if isinstance(code, str) else None,
    )


class DriveResponseError(DriveError):
    """Raised when Drive answers, but not as its versioned API defines.

    A breaking change on Drive's side: trying again would not help.
    """


class LasuiteDriveClient:
    """Access Drive's external API on behalf of a user."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str,
        api_timeout: float = DEFAULT_API_TIMEOUT,
        upload_timeout: float = DEFAULT_UPLOAD_TIMEOUT,
    ):
        """Prepare a client authenticated with the user's token."""

        if not base_url:
            raise DriveError("Drive API is not configured: no base URL.")

        if not token:
            raise DriveError("A token is required to call Drive.")

        self._upload_timeout = httpx2.Timeout(upload_timeout, connect=CONNECT_TIMEOUT)
        self._client = httpx2.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx2.Timeout(api_timeout, connect=CONNECT_TIMEOUT),
        )

    def __enter__(self):
        """Allow use as a context manager, closing the client on exit."""
        return self

    def __exit__(self, *args):
        """Close the underlying HTTP client."""
        self.close()

    def close(self):
        """Release the underlying HTTP client."""
        self._client.close()

    def _request(self, method, path, **kwargs):
        """Perform an authenticated call to the external API and return its body."""

        try:
            response = self._client.request(method, path, **kwargs)
            response.raise_for_status()
        except httpx2.HTTPError as exc:
            raise DriveError.from_http_error(
                f"Drive call failed: {method} {path}", exc
            ) from exc

        if not response.content:
            return None

        try:
            return response.json()
        except ValueError as exc:
            raise DriveError(f"Drive returned a non-JSON body for {path}") from exc

    def find_root_folder(
        self, title: str, *, user_role: str = "owner", is_restricted: bool = False
    ) -> dict | None:
        """Return the folder titled `title` the user created at the root of Drive.

        `user_role` is the exact role the user must hold on it, not a minimum.

        Drive's title filter is a case-insensitive "contains" match, its folder
        filter also lets restricted entries through, and the listing holds the
        highest items the user reaches: keep only an exact match, at the root.
        """

        try:
            return next(
                (
                    item
                    for item in self._list_items(
                        {"type": "folder", "title": title, "is_creator_me": "true"}
                    )
                    if item["type"] == "folder"
                    and item["title"] == title
                    and item["depth"] == 1
                    and item["user_role"] == user_role
                    and item["is_restricted"] == is_restricted
                ),
                None,
            )
        except KeyError as exc:
            raise DriveResponseError(f"Drive listed an item without {exc}") from exc

    def _list_items(self, params: dict):
        """Yield the items of Drive's paginated listing, fetching pages lazily."""

        page = 1

        while True:
            body = self._request(
                "GET",
                "/items/",
                params={**params, "page": page, "page_size": LIST_PAGE_SIZE},
            )

            try:
                results, has_next = body["results"], body["next"]
            except (KeyError, TypeError) as exc:
                raise DriveResponseError(
                    "Drive returned an unexpected listing."
                ) from exc

            yield from results

            if not has_next:
                return

            page += 1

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

    def upload_content(
        self,
        *,
        policy_url: str,
        stream: Iterable[bytes],
        content_length: int,
        content_type,
        acl: str | None = None,
    ):
        """Push the chunks of `stream` to the presigned URL, without buffering
        them as a whole.

        `acl` must be the one Drive signed (its AWS_S3_UPLOAD_ACL), or None when it
        signed none: the object storage refuses the upload otherwise.
        """

        # An explicit Content-Length makes httpx2 send the size instead of chunking
        # the body, which presigned S3 uploads reject.
        headers = {
            "Content-Length": str(content_length),
            "Content-Type": content_type,
        }

        if acl:
            headers["x-amz-acl"] = acl

        try:
            # A bare `httpx2.put`, not the authenticated client: the presigned
            # URL carries its own credentials
            response = httpx2.put(
                policy_url,
                content=stream,
                headers=headers,
                timeout=self._upload_timeout,
            )
            response.raise_for_status()
        except httpx2.HTTPError as exc:
            # Not chained: httpx2's error message holds the presigned URL.
            raise DriveError.from_http_error(
                "Upload to Drive's object storage failed", exc
            ) from None

    def complete_upload(self, item_id: str) -> None:
        """Inform Drive that the upload is over.

        This launches file analysis (unless disabled) before making the file available.
        """

        self._request("POST", f"/items/{item_id}/upload-ended/", json={})

    def share_with_emails(self, item_id: str, emails: list[str], role: str) -> None:
        """Give `role` on an item to these emails.

        If a user has already been invited with a different role, the invitation is
        not recreated and their existing role remains unchanged.

        LaSuite Drive handles the notification of users. The batch is all or nothing,
        with an upper limit of at most `SHARE_IMPORT_FILE_MAX_ROWS` (Drive's setting)
        emails.
        """

        self._request(
            "POST",
            f"/items/{item_id}/batch-share/",
            json={"rows": [{"email": email, "role": role} for email in emails]},
        )
