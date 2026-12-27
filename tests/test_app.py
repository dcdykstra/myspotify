import gzip
import json
from datetime import UTC, datetime

import pytest

from collector import app
from collector.app import collect
from collector.listenbrainz import CollectorError

NOW = datetime(2026, 12, 26, 10, 0, 4, tzinfo=UTC)
PAGES = [{"payload": {"listens": [{"listened_at": 1, "recording_msid": "é"}]}}]


class FakeS3:
    def __init__(self):
        self.puts = []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)


@pytest.fixture
def s3():
    return FakeS3()


def pages(username, now, days):
    return PAGES


def failing(username, now, days):
    raise CollectorError("down")


def test_saves_replies_unchanged(s3):
    key = collect("someone", "bucket", s3, NOW, fetch=pages)
    assert key == "listens/20261226T100004Z.json.gz"
    assert (s3.puts[0]["Bucket"], s3.puts[0]["Key"]) == ("bucket", key)
    saved = json.loads(gzip.decompress(s3.puts[0]["Body"]))
    assert saved == {
        "format": 1,
        "fetched_at": "2026-12-26T10:00:04Z",
        "days": 30,
        "pages": PAGES,
    }


def test_asks_for_the_right_window(s3):
    asked = []
    collect("someone", "bucket", s3, NOW, days=60, fetch=lambda *a: asked.append(a) or PAGES)
    assert asked == [("someone", int(NOW.timestamp()), 60)]


def test_saves_a_file_when_nothing_was_played(s3):
    collect("someone", "bucket", s3, NOW, fetch=lambda *a: [{"payload": {"listens": []}}])
    assert len(s3.puts) == 1


def test_never_replaces_a_file(s3):
    collect("someone", "bucket", s3, NOW, fetch=pages)
    assert s3.puts[0]["IfNoneMatch"] == "*"


def test_saves_nothing_when_a_page_fails(s3):
    with pytest.raises(CollectorError):
        collect("someone", "bucket", s3, NOW, fetch=failing)
    assert s3.puts == []


@pytest.mark.parametrize("days", [0, -1, 366, "30", True])
def test_rejects_a_bad_window(s3, days):
    with pytest.raises(ValueError):
        collect("someone", "bucket", s3, NOW, days=days, fetch=pages)
    assert s3.puts == []


def test_does_not_log_the_username(s3, capsys):
    collect("someone", "bucket", s3, NOW, fetch=pages)
    assert "someone" not in capsys.readouterr().out


@pytest.mark.parametrize("event, days", [({}, 30), ({"days": 60}, 60), ({"source": "aws.events"}, 30)])
def test_handler_reads_its_settings(monkeypatch, event, days):
    asked = []
    monkeypatch.setenv("LISTENBRAINZ_USERNAME", "someone")
    monkeypatch.setenv("BUCKET", "bucket")
    monkeypatch.setattr(app.boto3, "client", lambda service: service)
    monkeypatch.setattr(
        app, "collect", lambda name, bucket, s3, now, days: asked.append((name, bucket, s3, days)) or "key"
    )
    assert app.handler(event, None) == {"key": "key"}
    assert asked == [("someone", "bucket", "s3", days)]
