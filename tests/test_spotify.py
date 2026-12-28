import base64
import io
from email.message import Message
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

import pytest

from collector import spotify
from collector.spotify import CollectorError


class FakeOpener:
    """Give each reply in turn, repeating the last one."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)


def http_error(status, body=b"{}", **headers):
    message = Message()
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    return HTTPError("https://example.com/private", status, "error", message, io.BytesIO(body))


def refresh(opener, waits=None):
    sleep = (waits if waits is not None else []).append
    return spotify.refresh("the-id", "the-secret", "old-token", opener=opener, sleep=sleep)


def test_refresh_sends_what_spotify_asks_for():
    opener = FakeOpener(b'{"access_token": "short"}')
    assert refresh(opener) == ("short", None)
    request = opener.requests[0]
    assert request.full_url == "https://accounts.spotify.com/api/token"
    login = base64.b64encode(b"the-id:the-secret").decode()
    assert request.get_header("Authorization") == f"Basic {login}"
    assert parse_qs(request.data.decode()) == {
        "grant_type": ["refresh_token"],
        "refresh_token": ["old-token"],
    }


def test_refresh_returns_a_replacement_token():
    opener = FakeOpener(b'{"access_token": "short", "refresh_token": "new"}')
    assert refresh(opener) == ("short", "new")


def test_an_ended_sign_in_is_explained_and_not_retried():
    opener = FakeOpener(http_error(400, b'{"error": "invalid_grant"}'))
    with pytest.raises(CollectorError, match="sign in again") as error:
        refresh(opener)
    assert len(opener.requests) == 1
    assert "token" not in str(error.value)


def test_exchange_code_sends_the_same_address():
    opener = FakeOpener(b'{"access_token": "short", "refresh_token": "new"}')
    assert spotify.exchange_code("the-id", "the-secret", "abc", opener=opener) == "new"
    assert parse_qs(opener.requests[0].data.decode()) == {
        "grant_type": ["authorization_code"],
        "code": ["abc"],
        "redirect_uri": ["http://127.0.0.1:8888/callback"],
    }


def test_asks_for_the_latest_50():
    opener = FakeOpener(b'{"items": []}')
    assert spotify.recently_played("short", opener=opener) == {"items": []}
    request = opener.requests[0]
    assert request.full_url == "https://api.spotify.com/v1/me/player/recently-played?limit=50"
    assert request.get_header("Authorization") == "Bearer short"


@pytest.mark.parametrize(
    "body",
    [b"<html>", b"[]", b"{}", b'{"items": {}}', b'{"items": [1]}', b'{"items": [{"track": {}}]}',
     b'{"items": [{"played_at": "x", "track": null}]}'],
)
def test_unexpected_reply_fails(body):
    with pytest.raises(CollectorError):
        spotify.recently_played("short", opener=FakeOpener(body))


@pytest.mark.parametrize("body", [b"{}", b"[]", b'{"access_token": null}'])
def test_unexpected_token_reply_fails(body):
    with pytest.raises(CollectorError):
        refresh(FakeOpener(body))


def test_waits_as_long_as_spotify_asks():
    waits = []
    opener = FakeOpener(http_error(429, Retry_After="7"), b'{"access_token": "short"}')
    assert refresh(opener, waits) == ("short", None)
    assert waits == [7]


def test_a_very_long_wait_fails_at_once():
    waits = []
    with pytest.raises(CollectorError):
        refresh(FakeOpener(http_error(429, Retry_After="80000")), waits)
    assert waits == []


@pytest.mark.parametrize("problem", [http_error(503), URLError("down"), TimeoutError()])
def test_gives_up_after_four_attempts(problem):
    waits = []
    opener = FakeOpener(problem)
    with pytest.raises(CollectorError) as error:
        refresh(opener, waits)
    assert (len(opener.requests), waits) == (4, [1, 2, 4])
    assert "private" not in str(error.value)
    assert error.value.__suppress_context__


def test_a_refusal_is_not_retried():
    opener = FakeOpener(http_error(403))
    with pytest.raises(CollectorError, match="403"):
        spotify.recently_played("short", opener=opener)
    assert len(opener.requests) == 1
