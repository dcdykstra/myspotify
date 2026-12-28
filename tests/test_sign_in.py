from urllib.parse import parse_qs, urlsplit

import pytest

from collector import sign_in
from collector.spotify import CollectorError

BACK = "http://127.0.0.1:8888/callback"


def test_the_link_asks_only_to_read_recent_plays():
    link = urlsplit(sign_in.link("the-id", "abc"))
    assert link.netloc + link.path == "accounts.spotify.com/authorize"
    assert parse_qs(link.query) == {
        "client_id": ["the-id"],
        "response_type": ["code"],
        "redirect_uri": [BACK],
        "scope": ["user-read-recently-played"],
        "state": ["abc"],
    }


def test_reads_the_code_from_the_address():
    assert sign_in.code_from(f" {BACK}?code=xyz&state=abc\n", "abc") == "xyz"


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("?error=access_denied&state=abc", "not approved"),
        ("?code=xyz&state=other", "different sign-in"),
        ("?code=xyz", "different sign-in"),
        ("?state=abc", "no code"),
        ("", "different sign-in"),
    ],
)
def test_refuses_other_addresses(query, message):
    with pytest.raises(CollectorError, match=message):
        sign_in.code_from(BACK + query, "abc")


@pytest.fixture
def run(monkeypatch):
    saved = []
    monkeypatch.setattr(sign_in.secrets, "token_urlsafe", lambda: "abc")
    monkeypatch.setattr(sign_in.spotify, "exchange_code", lambda *a: "new")
    monkeypatch.setattr(sign_in.spotify, "refresh", lambda *a: ("short", None))
    monkeypatch.setattr(sign_in.spotify, "recently_played", lambda token: {"items": [1, 2]})
    answers = iter([" the-id ", f"{BACK}?code=xyz&state=abc"])

    class SSM:
        def put_parameter(self, Name, Value, Type, Overwrite):
            assert Type == "SecureString" and Overwrite
            saved.append((Name.rsplit("/", 1)[1], Value))

    def run():
        sign_in.main(SSM(), ask=lambda prompt: next(answers), ask_hidden=lambda prompt: " hush ")
        return saved

    return run


def test_stores_the_three_secrets_and_prints_none(run, capsys):
    assert run() == [("client_id", "the-id"), ("client_secret", "hush"), ("refresh_token", "new")]
    out = capsys.readouterr().out
    assert "hush" not in out and "new" not in out.split()
    assert "2 recent plays" in out


def test_stores_nothing_if_spotify_refuses_to_share_plays(run, monkeypatch):
    def refuse(token):
        raise CollectorError("refused")

    monkeypatch.setattr(sign_in.spotify, "recently_played", refuse)
    stored = []
    monkeypatch.setattr(sign_in.store, "save", lambda *a: stored.append(a))
    with pytest.raises(CollectorError):
        run()
    assert stored == []
