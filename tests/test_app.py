import gzip
import io
import json
from datetime import UTC, datetime

import pytest
from botocore.exceptions import ClientError

from collector import app
from collector.app import collect
from collector.spotify import CollectorError

NOON = datetime(2026, 12, 26, 12, 0, 4, tzinfo=UTC)
LATER = datetime(2026, 12, 26, 12, 30, 4, tzinfo=UTC)
MORNING = datetime(2026, 12, 27, 10, 0, 4, tzinfo=UTC)


def reply(*numbers):
    return {
        "items": [
            {"played_at": f"play-{n}", "track": {"id": f"song-{n}", "name": "Privé"}}
            for n in numbers
        ]
    }


class FakeS3:
    def __init__(self):
        self.files = {}

    def put_object(self, Bucket, Key, Body, **options):
        assert Bucket == "bucket"
        if Key.startswith("listens/"):
            assert options["IfNoneMatch"] == "*"  # never replaces a file
        self.files[Key] = Body

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.files[Key])}

    def saved(self, key):
        return json.loads(gzip.decompress(self.files[key]))


@pytest.fixture
def s3():
    return FakeS3()


def test_saves_the_reply_unchanged(s3):
    key = collect("bucket", s3, NOON, reply(1, 2))
    assert key == "listens/20261226T120004Z.json.gz"
    assert s3.saved(key) == {
        "format": 2,
        "fetched_at": "2026-12-26T12:00:04Z",
        "possible_gap": False,
        "reply": reply(1, 2),
    }


def test_saves_nothing_without_a_new_play(s3):
    collect("bucket", s3, NOON, reply(1, 2))
    assert collect("bucket", s3, LATER, reply(1, 2)) is None
    assert collect("bucket", s3, LATER, reply(2, 3)) is not None


def test_always_saves_before_the_daily_load(s3):
    collect("bucket", s3, NOON, reply(1))
    assert collect("bucket", s3, MORNING, reply(1)) is not None
    assert collect("bucket", s3, MORNING.replace(minute=30), reply(1)) is None


@pytest.mark.parametrize(
    ("second", "gap"),
    [
        (range(50, 100), True),  # a full reply, and nothing in common
        (range(49, 99), False),  # one play in common
        (range(50, 90), False),  # not full, so nothing was cut off
    ],
)
def test_possible_gap(s3, second, gap):
    collect("bucket", s3, NOON, reply(*range(50)))
    assert s3.saved(collect("bucket", s3, LATER, reply(*second)))["possible_gap"] is gap


def test_an_empty_reply_does_not_forget_the_last_one(s3):
    collect("bucket", s3, NOON, reply(*range(50)))
    assert collect("bucket", s3, LATER, reply()) is None
    assert s3.saved(collect("bucket", s3, LATER, reply(*range(50, 100))))["possible_gap"]


def test_unreadable_memory_does_not_stop_collecting(s3):
    s3.files["state/latest.json"] = b"{"
    assert collect("bucket", s3, NOON, reply(1)) is not None


def test_other_storage_errors_are_not_hidden(s3, monkeypatch):
    def refuse(**kwargs):
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")

    monkeypatch.setattr(s3, "get_object", refuse)
    with pytest.raises(ClientError):
        collect("bucket", s3, NOON, reply(1))


def test_the_file_is_saved_before_the_memory(s3, monkeypatch):
    order = []
    monkeypatch.setattr(s3, "put_object", lambda **kwargs: order.append(kwargs["Key"]))
    collect("bucket", s3, NOON, reply(1))
    assert order == ["listens/20261226T120004Z.json.gz", "state/latest.json"]


def test_songs_never_appear_in_the_log(s3, capsys):
    collect("bucket", s3, NOON, reply(1))
    out = capsys.readouterr().out
    assert "Priv" not in out and "song-1" not in out


class FakeSSM:
    def __init__(self, order):
        self.order = order
        self.names = ["client_id", "client_secret", "refresh_token"]

    def get_parameters(self, Names, WithDecryption):
        assert WithDecryption
        assert sorted(Names) == [f"/listening-collector/{name}" for name in sorted(self.names)]
        folder = "/listening-collector/"
        return {"Parameters": [{"Name": folder + name, "Value": name} for name in self.names]}

    def put_parameter(self, **kwargs):
        self.order.append(kwargs)


@pytest.fixture
def aws(monkeypatch, s3):
    order = []
    ssm = FakeSSM(order)
    monkeypatch.setenv("BUCKET", "bucket")
    monkeypatch.setattr(app.boto3, "client", lambda name: {"s3": s3, "ssm": ssm}[name])
    monkeypatch.setattr(app.spotify, "refresh", lambda *a: ("short", "new"))
    monkeypatch.setattr(
        app.spotify, "recently_played", lambda token: order.append(token) or reply(1)
    )
    ssm.order = order
    return ssm


def test_a_new_refresh_token_is_saved_before_anything_else(aws):
    app.handler({}, None)
    assert aws.order == [
        {
            "Name": "/listening-collector/refresh_token",
            "Value": "new",
            "Type": "SecureString",
            "Overwrite": True,
        },
        "short",
    ]


def test_the_token_is_not_rewritten_when_unchanged(aws, monkeypatch):
    monkeypatch.setattr(app.spotify, "refresh", lambda *a: ("short", None))
    assert app.handler({}, None)["key"].startswith("listens/")
    assert aws.order == ["short"]


def test_missing_secrets_are_explained(aws):
    aws.names = ["client_id"]
    aws.get_parameters = lambda **kwargs: {"Parameters": []}
    with pytest.raises(CollectorError, match="collector.sign_in"):
        app.handler({}, None)
