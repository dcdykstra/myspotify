import io
from email.message import Message
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from collector.listenbrainz import CollectorError, fetch_pages, get_json

NOW = 1_800_000_000
DAY = 86_400
URL = "https://api.listenbrainz.org/1/user/someone/listens?count=1000"


def play(ts, msid):
    return {"listened_at": ts, "recording_msid": msid}


def fake_api(plays, calls=None):
    """Answer as ListenBrainz does: newest first, and max_ts excludes its own second."""

    def get(url):
        if calls is not None:
            calls.append(url)
        query = parse_qs(urlsplit(url).query)
        max_ts, count = int(query["max_ts"][0]), int(query["count"][0])
        found = sorted(
            (p for p in plays if p["listened_at"] < max_ts),
            key=lambda p: p["listened_at"],
            reverse=True,
        )
        return {"payload": {"listens": found[:count]}}

    return get


def ids(pages):
    return {p["recording_msid"] for page in pages for p in page["payload"]["listens"]}


class FakeOpener:
    """Give each reply in turn, repeating the last one."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0
        self.requests = []

    def __call__(self, request, timeout):
        assert timeout == 30
        self.calls += 1
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)


def http_error(status, **headers):
    message = Message()
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    return HTTPError(URL, status, "error", message, io.BytesIO())


def test_gets_every_play_across_pages():
    plays = [play(NOW - 60 * i, f"p{i}") for i in range(1, 2501)]
    pages = fetch_pages("someone", NOW, 30, get=fake_api(plays))
    assert ids(pages) == {f"p{i}" for i in range(1, 2501)}


def test_keeps_plays_that_share_a_second_at_a_page_boundary():
    plays = [play(NOW - i, f"p{i}") for i in range(1, 1000)]
    plays += [play(NOW - 1000, "a"), play(NOW - 1000, "b")]
    assert {"a", "b"} <= ids(fetch_pages("someone", NOW, 30, get=fake_api(plays)))


def test_stops_once_past_the_window():
    calls = []
    plays = [play(NOW - DAY * i, f"p{i}") for i in range(1, 5000)]
    fetch_pages("someone", NOW, 30, get=fake_api(plays, calls))
    assert len(calls) == 1


def test_no_plays_gives_one_empty_page():
    pages = fetch_pages("someone", NOW, 30, get=fake_api([]))
    assert [p["payload"]["listens"] for p in pages] == [[]]


def test_username_is_escaped_in_the_address():
    calls = []
    fetch_pages("some one/x", NOW, 30, get=fake_api([], calls))
    assert urlsplit(calls[0]).path == "/1/user/some%20one%2Fx/listens"


@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"payload": {}},
        {"payload": {"listens": None}},
        [],
        {"payload": {"listens": [{"recording_msid": "no time"}]}},
        {"payload": {"listens": {}}},
        {"payload": {"listens": ""}},
        {"payload": {"listens": [play(None, "a")]}},
        {"payload": {"listens": [play("5", "a")]}},
    ],
)
def test_unexpected_reply_fails(reply):
    with pytest.raises(CollectorError):
        fetch_pages("someone", NOW, 30, get=lambda url: reply)


def test_waits_for_the_rate_limit_then_retries():
    waits = []
    opener = FakeOpener(http_error(429, X_RateLimit_Reset_In="7"), b'{"ok": 1}')
    assert get_json(URL, opener=opener, sleep=waits.append) == {"ok": 1}
    assert waits == [7]
    assert opener.requests[0].get_header("User-agent") == "listening-collector/1.0"


@pytest.mark.parametrize("problem", [http_error(503), URLError("down"), TimeoutError()])
def test_gives_up_after_five_attempts(problem):
    waits = []
    opener = FakeOpener(problem)
    with pytest.raises(CollectorError) as error:
        get_json(URL, opener=opener, sleep=waits.append)
    assert opener.calls == 5
    assert waits == [1, 2, 4, 8]
    assert "someone" not in str(error.value)


def test_unknown_user_is_not_retried_or_named():
    opener = FakeOpener(http_error(404))
    with pytest.raises(CollectorError) as error:
        get_json(URL, opener=opener, sleep=lambda seconds: None)
    assert opener.calls == 1
    assert "someone" not in str(error.value)
    assert "username" in str(error.value)
    assert error.value.__suppress_context__


def test_reply_that_is_not_json_fails():
    with pytest.raises(CollectorError):
        get_json(URL, opener=FakeOpener(b"<html>"), sleep=lambda seconds: None)
