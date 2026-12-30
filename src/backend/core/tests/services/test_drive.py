"""Tests for the client of Drive's external API."""

# pylint: disable=redefined-outer-name

import json

import httpx2
import pytest

from core.services.drive import (
    DriveError,
    DriveResponseError,
    LasuiteDriveClient,
)

API = "https://drive.example.com/external_api/v1.0"
UPLOAD_URL = "https://storage.example.com/upload"
ITEM_ID = "6f0b2b43-bf2b-4c4f-9a35-7f34f3c1d0a1"

# Drive's answer, with a 403, to a file if user exceeds quota.
QUOTA_EXCEEDED = {
    "type": "client_error",
    "errors": [
        {
            "code": "user_quota_exceeded",
            "detail": "You have exceeded your storage limit.",
            "attr": None,
        }
    ],
}


@pytest.fixture
def drive():
    """Return a client calling Drive with a user token."""
    with LasuiteDriveClient("user-token", base_url=API) as client:
        yield client


def listing_params(page):
    """Return the query of a page of the listing searching the recordings folder."""
    return {
        "type": "folder",
        "title": "Recordings",
        "is_creator_me": "true",
        "page": str(page),
        "page_size": "100",
    }


def folder(title, depth=1, **overrides):
    """Return a folder item as Drive lists it."""
    return {
        "id": ITEM_ID,
        "type": "folder",
        "title": title,
        "depth": depth,
        "is_restricted": False,
        "user_role": "owner",
        **overrides,
    }


def test_drive_client_requires_configuration():
    """Without Drive's API URL, there is nothing to call."""
    with pytest.raises(DriveError, match="no base URL"):
        LasuiteDriveClient("user-token", base_url=None)


def test_drive_client_requires_token():
    """Drive is always called on behalf of a user."""
    with pytest.raises(DriveError, match="token"):
        LasuiteDriveClient("", base_url=API)


def test_drive_client_timeouts(httpx2_mock):
    """The API and the uploads have their own timeout."""
    httpx2_mock.add_response(method="POST", url=f"{API}/items/", json={})
    httpx2_mock.add_response(method="PUT", url=UPLOAD_URL)

    with LasuiteDriveClient(
        "user-token", base_url=API, api_timeout=7, upload_timeout=120
    ) as client:
        client.create_folder("Recordings")
        client.upload_content(
            policy_url=UPLOAD_URL,
            stream=iter([b"video"]),
            content_length=5,
            content_type="video/mp4",
        )

    api, upload = httpx2_mock.get_requests()
    assert api.extensions["timeout"] == {
        "connect": 10,
        "read": 7,
        "write": 7,
        "pool": 7,
    }
    assert upload.extensions["timeout"] == {
        "connect": 10,
        "read": 120,
        "write": 120,
        "pool": 120,
    }


@pytest.mark.parametrize("status_code", [401, 403, 429, 500])
def test_drive_error_from_http_error(status_code):
    """An error with an answer keeps its status code."""
    request = httpx2.Request("GET", API)
    response = httpx2.Response(status_code, request=request)

    error = DriveError.from_http_error(
        "Failed",
        httpx2.HTTPStatusError("Failed", request=request, response=response),
    )

    assert error.status_code == status_code
    assert str(error) == f"Failed ({status_code})"


@pytest.mark.parametrize(
    ("body", "detail", "code"),
    [
        # As Drive standardizes its errors
        (
            QUOTA_EXCEEDED,
            "You have exceeded your storage limit.",
            "user_quota_exceeded",
        ),
        # DRF's own error, which Drive does not send
        ({"detail": "Full"}, None, None),
        # Not strings
        ({"errors": [{"code": 1, "detail": ["a"]}]}, None, None),
        # No error in the list, or not a list of errors
        ({"errors": []}, None, None),
        ({"errors": ["Full"]}, None, None),
        ({"errors": "Full"}, None, None),
        # Not a dict
        (["Full"], None, None),
    ],
)
def test_drive_error_from_http_error_body(body, detail, code):
    """An error keeps the detail and the code of a JSON body."""
    request = httpx2.Request("POST", API)
    response = httpx2.Response(403, json=body, request=request)

    error = DriveError.from_http_error(
        "Failed",
        httpx2.HTTPStatusError("Failed", request=request, response=response),
    )

    assert error.status_code == 403
    assert error.detail == detail
    assert error.code == code


def test_drive_error_from_connection_error():
    """An error with no answer at all has no status code."""
    error = DriveError.from_http_error("Failed", httpx2.ConnectError("refused"))

    assert error.status_code is None
    assert str(error) == "Failed"


def test_find_root_folder_exact_match(drive, httpx2_mock):
    """Only an unrestricted folder with the exact title, at the root, is returned."""
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        match_headers={"Authorization": "Bearer user-token"},
        json={
            "count": 6,
            "next": None,
            "results": [
                folder("Old Recordings", id="1"),
                folder("recordings", id="2"),
                folder("Recordings", depth=2, id="3"),
                folder("Recordings", type="restriction", id="4"),
                folder("Recordings", is_restricted=True, id="5"),
                folder("Recordings", id="6"),
            ],
        },
    )

    assert drive.find_root_folder("Recordings")["id"] == "6"


@pytest.mark.parametrize("role", ["reader", "editor", "administrator", None])
def test_find_root_folder_not_owner(drive, httpx2_mock, role):
    """A folder the user created but no longer owns is not returned."""
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        json={
            "count": 1,
            "next": None,
            "results": [folder("Recordings", user_role=role)],
        },
    )

    assert drive.find_root_folder("Recordings") is None


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, "1"),
        ({"user_role": "editor"}, "2"),
        ({"is_restricted": True}, "3"),
        ({"user_role": "editor", "is_restricted": True}, "4"),
        ({"user_role": "reader"}, None),
    ],
)
def test_find_root_folder_filters(drive, httpx2_mock, filters, expected):
    """The role and the restriction to look for can be chosen, and match exactly."""
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        json={
            "count": 4,
            "next": None,
            "results": [
                folder("Recordings", id="4", user_role="editor", is_restricted=True),
                folder("Recordings", id="3", is_restricted=True),
                folder("Recordings", id="2", user_role="editor"),
                folder("Recordings", id="1"),
            ],
        },
    )

    found = drive.find_root_folder("Recordings", **filters)

    assert (found and found["id"]) == expected


def test_find_root_folder_on_a_later_page(drive, httpx2_mock):
    """Drive paginates its listing: pages are explored until the folder is found."""
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        json={
            "count": 3,
            "next": "https://elsewhere.example.com/items/?page=2",
            "results": [folder("Old Recordings", id="1")],
        },
    )
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(2),
        json={
            "count": 3,
            "next": f"{API}/items/?page=3",
            "results": [folder("Recordings", id="2")],
        },
    )
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(3),
        json={"count": 3, "next": None, "results": []},
        is_optional=True,
    )

    assert drive.find_root_folder("Recordings")["id"] == "2"
    assert [
        len(
            httpx2_mock.get_requests(
                url=f"{API}/items/", match_params=listing_params(page)
            )
        )
        for page in (1, 2, 3)
    ] == [1, 1, 0]  # Pages are fetched lazily: none after the match.


def test_find_root_folder_missing_from_every_page(drive, httpx2_mock):
    """Every page is read before concluding the folder does not exist."""
    for number in (1, 2):
        httpx2_mock.add_response(
            method="GET",
            url=f"{API}/items/",
            match_params=listing_params(number),
            json={
                "count": 2,
                "next": f"{API}/items/?page=2" if number == 1 else None,
                "results": [folder("Old Recordings", id=str(number))],
            },
        )

    assert drive.find_root_folder("Recordings") is None
    assert len(httpx2_mock.get_requests()) == 2


def test_find_root_folder_missing(drive, httpx2_mock):
    """No matching folder gives None."""
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        json={"count": 0, "next": None, "results": []},
    )

    assert drive.find_root_folder("Recordings") is None


@pytest.mark.parametrize(
    "field", ["type", "title", "depth", "is_restricted", "user_role"]
)
def test_find_root_folder_item_without_field(drive, httpx2_mock, field):
    """A field Drive always serializes missing is raised, not skipped."""
    item = folder("Recordings")
    del item[field]
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        json={"count": 1, "next": None, "results": [item]},
    )

    with pytest.raises(DriveResponseError, match=f"without '{field}'"):
        drive.find_root_folder("Recordings")


@pytest.mark.parametrize(
    "body",
    [
        [folder("Recordings")],
        {"count": 1, "results": [folder("Recordings")]},
        {"count": 1, "next": None},
    ],
    ids=["unpaginated", "without-next", "without-results"],
)
def test_find_root_folder_unexpected_listing(drive, httpx2_mock, body):
    """A listing that is not Drive's paginated one is raised."""
    httpx2_mock.add_response(
        method="GET", url=f"{API}/items/", match_params=listing_params(1), json=body
    )

    with pytest.raises(DriveResponseError, match="unexpected listing"):
        drive.find_root_folder("Recordings")


def test_create_folder(drive, httpx2_mock):
    """A folder is created at the root of the user's Drive."""
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/",
        match_json={"type": "folder", "title": "Recordings"},
        json=folder("Recordings"),
    )

    assert drive.create_folder("Recordings")["id"] == ITEM_ID


def test_create_file_in_folder(drive, httpx2_mock):
    """A file is created in its folder, with an upload policy."""
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{ITEM_ID}/children/",
        match_json={"type": "file", "filename": "room.mp4", "size": 5},
        json={"id": "file-id", "policy": "https://storage.example.com/upload"},
    )

    item = drive.create_file(filename="room.mp4", size=5, parent_id=ITEM_ID)

    assert item["policy"] == "https://storage.example.com/upload"


def test_create_file_at_root(drive, httpx2_mock):
    """Without a folder, a file is created at the root."""
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/",
        json={"id": "file-id", "policy": "https://storage.example.com/upload"},
    )

    assert drive.create_file(filename="room.mp4", size=5)["id"] == "file-id"


def test_create_file_without_policy(drive, httpx2_mock):
    """A file Drive gives no upload policy for cannot be uploaded."""
    httpx2_mock.add_response(
        method="POST", url=f"{API}/items/", json={"id": "file-id", "policy": None}
    )

    with pytest.raises(DriveError, match="upload policy"):
        drive.create_file(filename="room.mp4", size=5)


@pytest.mark.parametrize(
    ("status_code", "body", "detail"),
    [
        (403, None, None),
        (502, None, None),
        (403, QUOTA_EXCEEDED, "You have exceeded your storage limit."),
    ],
)
def test_request_failure(drive, httpx2_mock, status_code, body, detail):
    """A failed call raises with its status code and what Drive answered, if any."""
    httpx2_mock.add_response(
        method="POST", url=f"{API}/items/", status_code=status_code, json=body
    )

    with pytest.raises(DriveError) as excinfo:
        drive.create_file(filename="room.mp4", size=5)

    assert excinfo.value.status_code == status_code
    assert excinfo.value.detail == detail


def test_delete_item(drive, httpx2_mock):
    """Deleting an item calls its endpoint."""
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{ITEM_ID}/", status_code=204
    )

    drive.delete_item(ITEM_ID)

    assert len(httpx2_mock.get_requests()) == 1


def test_upload_content(drive, httpx2_mock):
    """The content is streamed to the presigned URL with its size and ACL."""
    httpx2_mock.add_response(method="PUT", url=UPLOAD_URL)

    drive.upload_content(
        policy_url=UPLOAD_URL,
        stream=iter([b"vid", b"eo"]),
        content_length=5,
        content_type="video/mp4",
        acl="private",
    )

    request = httpx2_mock.get_request()
    assert request.content == b"video"
    assert request.headers["Content-Length"] == "5"
    assert "Transfer-Encoding" not in request.headers
    assert request.headers["Content-Type"] == "video/mp4"
    assert request.headers["x-amz-acl"] == "private"
    assert "Authorization" not in request.headers


def test_upload_content_no_acl(drive, httpx2_mock):
    """No ACL is sent unless one is given."""
    httpx2_mock.add_response(method="PUT", url=UPLOAD_URL)

    drive.upload_content(
        policy_url=UPLOAD_URL,
        stream=iter([b"video"]),
        content_length=5,
        content_type="video/mp4",
    )

    assert "x-amz-acl" not in httpx2_mock.get_request().headers


def test_upload_content_failure(drive, httpx2_mock):
    """A failed upload raises, with its status code."""
    httpx2_mock.add_response(method="PUT", url=UPLOAD_URL, status_code=503)

    with pytest.raises(DriveError) as excinfo:
        drive.upload_content(
            policy_url=UPLOAD_URL,
            stream=iter([b"video"]),
            content_length=5,
            content_type="video/mp4",
        )

    assert excinfo.value.status_code == 503


def test_complete_upload(drive, httpx2_mock):
    """Drive is told when the upload is over."""
    httpx2_mock.add_response(
        method="POST", url=f"{API}/items/{ITEM_ID}/upload-ended/", json={"id": ITEM_ID}
    )

    drive.complete_upload(ITEM_ID)

    assert len(httpx2_mock.get_requests()) == 1


def test_share_with_emails(drive, httpx2_mock):
    """The emails are shared in a single batch."""
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{ITEM_ID}/batch-share/",
        json={"accesses_created": 1, "invitations_created": 1, "skipped": []},
    )

    drive.share_with_emails(ITEM_ID, ["jane@example.com", "john@example.com"], "owner")

    [request] = httpx2_mock.get_requests()
    assert json.loads(request.content) == {
        "rows": [
            {"email": "jane@example.com", "role": "owner"},
            {"email": "john@example.com", "role": "owner"},
        ]
    }


def test_share_with_emails_failure(drive, httpx2_mock):
    """A batch Drive refuses raises, with its status code."""
    httpx2_mock.add_response(
        method="POST",
        url=f"{API}/items/{ITEM_ID}/batch-share/",
        status_code=403,
        json={
            "type": "client_error",
            "errors": [
                {
                    "code": "permission_denied",
                    "detail": "Batch sharing from an imported file is not enabled.",
                    "attr": None,
                }
            ],
        },
    )

    with pytest.raises(DriveError) as excinfo:
        drive.share_with_emails(ITEM_ID, ["jane@example.com"], "owner")

    assert excinfo.value.status_code == 403
    assert excinfo.value.detail == "Batch sharing from an imported file is not enabled."
