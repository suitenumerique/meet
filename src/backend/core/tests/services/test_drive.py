"""Tests for the client of Drive's external API."""

# pylint: disable=redefined-outer-name

import io
import json

import pytest
import requests
import responses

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
    response = requests.Response()
    response.status_code = status_code

    error = DriveError.from_request_exception(
        "Failed", requests.HTTPError(response=response)
    )

    assert error.status_code == status_code
    assert str(error) == f"Failed ({status_code})"


def test_drive_error_from_connection_error():
    """An error with no answer at all has no status code."""
    error = DriveError.from_request_exception(
        "Failed", requests.ConnectionError("refused")
    )

    assert error.status_code is None
    assert str(error) == "Failed"


@responses.activate
def test_find_root_folder_exact_match(drive):
    """Only a folder with that exact title, at the root, is returned."""
    responses.get(
        f"{API}/items/",
        match=[
            responses.matchers.query_param_matcher(
                {
                    "type": "folder",
                    "title": "Recordings",
                    "is_creator_me": "true",
                    "page": "1",
                    "page_size": "100",
                }
            ),
            responses.matchers.header_matcher({"Authorization": "Bearer user-token"}),
        ],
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


@responses.activate
def test_find_root_folder_on_a_later_page(drive):
    """Drive paginates its listing: pages are walked until the folder is found."""
    page_1 = responses.get(
        f"{API}/items/",
        match=[
            responses.matchers.query_param_matcher({"page": "1"}, strict_match=False)
        ],
        json={
            "count": 3,
            "next": "https://elsewhere.example.com/items/?page=2",
            "results": [folder("Old Recordings", id="1")],
        },
    )
    page_2 = responses.get(
        f"{API}/items/",
        match=[
            responses.matchers.query_param_matcher({"page": "2"}, strict_match=False)
        ],
        json={
            "count": 3,
            "next": f"{API}/items/?page=3",
            "results": [folder("Recordings", id="2")],
        },
    )
    page_3 = responses.get(
        f"{API}/items/",
        match=[
            responses.matchers.query_param_matcher({"page": "3"}, strict_match=False)
        ],
        json={"count": 3, "next": None, "results": []},
    )

    assert drive.find_root_folder("Recordings")["id"] == "2"
    assert page_1.call_count == 1
    assert page_2.call_count == 1
    # Pages are fetched lazily: the one after the match is never asked for.
    assert page_3.call_count == 0


@responses.activate
def test_find_root_folder_missing_from_every_page(drive):
    """Every page is read before concluding the folder does not exist."""
    pages = [
        responses.get(
            f"{API}/items/",
            match=[
                responses.matchers.query_param_matcher(
                    {"page": str(number)}, strict_match=False
                )
            ],
            json={
                "count": 2,
                "next": f"{API}/items/?page=2" if number == 1 else None,
                "results": [folder("Old Recordings", id=str(number))],
            },
        )
        for number in (1, 2)
    ]

    assert drive.find_root_folder("Recordings") is None
    assert [page.call_count for page in pages] == [1, 1]


@responses.activate
def test_find_root_folder_missing(drive):
    """No matching folder gives None."""
    responses.get(f"{API}/items/", json={"count": 0, "next": None, "results": []})

    assert drive.find_root_folder("Recordings") is None


@pytest.mark.parametrize("field", ["type", "title", "depth"])
@responses.activate
def test_find_root_folder_item_without_field(drive, field):
    """A field Drive always serializes going missing is raised, not skipped."""
    item = folder("Recordings")
    del item[field]
    responses.get(f"{API}/items/", json={"count": 1, "next": None, "results": [item]})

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
@responses.activate
def test_find_root_folder_unexpected_listing(drive, body):
    """A listing that is not Drive's paginated one is raised."""
    responses.get(f"{API}/items/", json=body)

    with pytest.raises(DriveResponseError, match="unexpected listing"):
        drive.find_root_folder("Recordings")


@responses.activate
def test_create_folder(drive):
    """A folder is created at the root of the user's Drive."""
    responses.post(
        f"{API}/items/",
        match=[
            responses.matchers.json_params_matcher(
                {"type": "folder", "title": "Recordings"}
            )
        ],
        json=folder("Recordings"),
    )

    assert drive.create_folder("Recordings")["id"] == ITEM_ID


@responses.activate
def test_create_file_in_folder(drive):
    """A file is created in its folder, with an upload policy."""
    responses.post(
        f"{API}/items/{ITEM_ID}/children/",
        match=[
            responses.matchers.json_params_matcher(
                {"type": "file", "filename": "room.mp4", "size": 5}
            )
        ],
        json={"id": "file-id", "policy": "https://storage.example.com/upload"},
    )

    item = drive.create_file(filename="room.mp4", size=5, parent_id=ITEM_ID)

    assert item["policy"] == "https://storage.example.com/upload"


@responses.activate
def test_create_file_at_root(drive):
    """Without a folder, a file is created at the root."""
    responses.post(
        f"{API}/items/",
        json={"id": "file-id", "policy": "https://storage.example.com/upload"},
    )

    assert drive.create_file(filename="room.mp4", size=5)["id"] == "file-id"


@responses.activate
def test_create_file_without_policy(drive):
    """A file Drive gives no upload policy for cannot be uploaded."""
    responses.post(f"{API}/items/", json={"id": "file-id"})

    with pytest.raises(DriveError, match="upload policy"):
        drive.create_file(filename="room.mp4", size=5)


@responses.activate
@pytest.mark.parametrize("status_code", [403, 502])
def test_request_failure(drive, status_code):
    """A failed call raises, with its status code."""
    responses.post(f"{API}/items/", status=status_code)

    with pytest.raises(DriveError) as excinfo:
        drive.create_folder("Recordings")

    assert excinfo.value.status_code == status_code


@responses.activate
def test_delete_item(drive):
    """Deleting an item calls its endpoint."""
    responses.delete(f"{API}/items/{ITEM_ID}/", status=204)

    drive.delete_item(ITEM_ID)

    assert len(responses.calls) == 1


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


@responses.activate
def test_upload_content(drive):
    """The content is streamed to the presigned URL with its size and the ACL
    it signs."""
    responses.put(SIGNED_ACL_URL)

    drive.upload_content(
        policy_url=SIGNED_ACL_URL,
        stream=io.BytesIO(b"video"),
        content_length=5,
        content_type="video/mp4",
        acl="private",
    )

    request = responses.calls[0].request
    assert request.headers["Content-Length"] == "5"
    assert request.headers["Content-Type"] == "video/mp4"
    assert request.headers["x-amz-acl"] == "private"
    assert "Authorization" not in request.headers


@responses.activate
def test_upload_content_acl_not_signed(drive):
    """An ACL the URL does not sign is not sent: the storage would refuse it."""
    responses.put(UNSIGNED_ACL_URL)

    drive.upload_content(
        policy_url=UNSIGNED_ACL_URL,
        stream=io.BytesIO(b"video"),
        content_length=5,
        content_type="video/mp4",
        acl="private",
    )

    assert "x-amz-acl" not in responses.calls[0].request.headers


@responses.activate
def test_upload_content_acl_missing(drive):
    """A URL signing an ACL, with none to send, is not uploaded to."""
    with pytest.raises(DriveConfigurationError, match="requires an ACL"):
        drive.upload_content(
            policy_url=SIGNED_ACL_URL,
            stream=io.BytesIO(b"video"),
            content_length=5,
            content_type="video/mp4",
        )

    assert not responses.calls


@responses.activate
def test_upload_content_failure(drive):
    """A failed upload raises, with its status code."""
    responses.put(UPLOAD_URL, status=503)

    with pytest.raises(DriveError) as excinfo:
        drive.upload_content(
            policy_url=UPLOAD_URL,
            stream=io.BytesIO(b"video"),
            content_length=5,
            content_type="video/mp4",
        )

    assert excinfo.value.status_code == 503


@responses.activate
def test_complete_upload(drive):
    """Drive is told when the upload is over."""
    responses.post(f"{API}/items/{ITEM_ID}/upload-ended/", json={"id": ITEM_ID})

    drive.complete_upload(ITEM_ID)

    assert len(responses.calls) == 1


@responses.activate
def test_share_with_emails(drive):
    """The emails are shared in a single batch."""
    responses.post(
        f"{API}/items/{ITEM_ID}/batch-share/",
        json={"accesses_created": 1, "invitations_created": 1, "skipped": []},
    )

    drive.share_with_emails(ITEM_ID, ["jane@example.com", "john@example.com"], "owner")

    assert len(responses.calls) == 1
    assert json.loads(responses.calls[0].request.body) == {
        "rows": [
            {"email": "jane@example.com", "role": "owner"},
            {"email": "john@example.com", "role": "owner"},
        ]
    }


@responses.activate
def test_share_with_emails_failure(drive):
    """A batch Drive refuses raises, with its status code."""
    responses.post(f"{API}/items/{ITEM_ID}/batch-share/", status=403, json={})

    with pytest.raises(DriveError) as excinfo:
        drive.share_with_emails(ITEM_ID, ["jane@example.com"], "owner")

    assert excinfo.value.status_code == 403
