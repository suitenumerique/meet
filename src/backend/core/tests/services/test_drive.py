"""Tests for the client of Drive's external API."""

# pylint: disable=redefined-outer-name

import json

import httpx2
import pytest

from core.services.drive import (
    DriveConfigurationError,
    DriveError,
    DriveResponseError,
    LasuiteDriveClient,
    signs_header,
)

API = "https://drive.example.com/external_api/v1.0"
UPLOAD_URL = "https://storage.example.com/upload"
# As boto3 presigns a `put_object` with an ACL
SIGNED_ACL_URL = (
    f"{UPLOAD_URL}?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-SignedHeaders=content-length%3Bhost%3Bx-amz-acl&X-Amz-Signature=abc"
)
UNSIGNED_ACL_URL = (
    f"{UPLOAD_URL}?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-SignedHeaders=content-length%3Bhost&X-Amz-Signature=abc"
)
ITEM_ID = "6f0b2b43-bf2b-4c4f-9a35-7f34f3c1d0a1"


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


def test_drive_error_from_connection_error():
    """An error with no answer at all has no status code."""
    error = DriveError.from_http_error("Failed", httpx2.ConnectError("refused"))

    assert error.status_code is None
    assert str(error) == "Failed"


def test_find_root_folder_exact_match(drive, httpx2_mock):
    """Only a folder with that exact title, at the root, is returned."""
    httpx2_mock.add_response(
        method="GET",
        url=f"{API}/items/",
        match_params=listing_params(1),
        match_headers={"Authorization": "Bearer user-token"},
        json={
            "count": 5,
            "next": None,
            "results": [
                folder("Old Recordings", id="1"),
                folder("recordings", id="2"),
                folder("Recordings", depth=2, id="3"),
                folder("Recordings", type="restriction", id="4"),
                folder("Recordings", id="5"),
            ],
        },
    )

    assert drive.find_root_folder("Recordings")["id"] == "5"


def test_find_root_folder_on_a_later_page(drive, httpx2_mock):
    """Drive paginates its listing: pages are walked until the folder is found."""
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


@pytest.mark.parametrize("field", ["type", "title", "depth"])
def test_find_root_folder_item_without_field(drive, httpx2_mock, field):
    """A field Drive always serializes going missing is raised, not skipped."""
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
    httpx2_mock.add_response(method="POST", url=f"{API}/items/", json={"id": "file-id"})

    with pytest.raises(DriveError, match="upload policy"):
        drive.create_file(filename="room.mp4", size=5)


@pytest.mark.parametrize("status_code", [403, 502])
def test_request_failure(drive, httpx2_mock, status_code):
    """A failed call raises, with its status code."""
    httpx2_mock.add_response(
        method="POST", url=f"{API}/items/", status_code=status_code
    )

    with pytest.raises(DriveError) as excinfo:
        drive.create_folder("Recordings")

    assert excinfo.value.status_code == status_code


def test_delete_item(drive, httpx2_mock):
    """Deleting an item calls its endpoint."""
    httpx2_mock.add_response(
        method="DELETE", url=f"{API}/items/{ITEM_ID}/", status_code=204
    )

    drive.delete_item(ITEM_ID)

    assert len(httpx2_mock.get_requests()) == 1


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (SIGNED_ACL_URL, True),
        (SIGNED_ACL_URL.replace("x-amz-acl", "X-Amz-Acl"), True),
        (UNSIGNED_ACL_URL, False),
        (UPLOAD_URL, False),
    ],
)
def test_signs_header(url, expected):
    """A header is signed when the URL's X-Amz-SignedHeaders lists it."""
    assert signs_header(url, "x-amz-acl") is expected


def test_upload_content(drive, httpx2_mock):
    """The content is streamed to the presigned URL with its size and the ACL
    it signs."""
    httpx2_mock.add_response(method="PUT", url=SIGNED_ACL_URL)

    drive.upload_content(
        policy_url=SIGNED_ACL_URL,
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


def test_upload_content_acl_not_signed(drive, httpx2_mock):
    """An ACL the URL does not sign is not sent: the storage would refuse it."""
    httpx2_mock.add_response(method="PUT", url=UNSIGNED_ACL_URL)

    drive.upload_content(
        policy_url=UNSIGNED_ACL_URL,
        stream=iter([b"video"]),
        content_length=5,
        content_type="video/mp4",
        acl="private",
    )

    assert "x-amz-acl" not in httpx2_mock.get_request().headers


def test_upload_content_acl_missing(drive, httpx2_mock):
    """A URL signing an ACL, with none to send, is not uploaded to."""
    with pytest.raises(DriveConfigurationError, match="requires an ACL"):
        drive.upload_content(
            policy_url=SIGNED_ACL_URL,
            stream=iter([b"video"]),
            content_length=5,
            content_type="video/mp4",
        )

    assert not httpx2_mock.get_requests()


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
        json={},
    )

    with pytest.raises(DriveError) as excinfo:
        drive.share_with_emails(ITEM_ID, ["jane@example.com"], "owner")

    assert excinfo.value.status_code == 403
