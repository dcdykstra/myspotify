"""Talks to Spotify: signing in, and the owner's latest plays.

Errors never include a token, a secret or a song.
"""

import base64
import http.client
import json
import time
import urllib.request
from urllib.error import HTTPError
from urllib.parse import urlencode

TOKEN_URL = "https://accounts.spotify.com/api/token"
PLAYS_URL = "https://api.spotify.com/v1/me/player/recently-played?limit=50"
REDIRECT_URI = "http://127.0.0.1:8888/callback"  # must match the app's settings exactly
ATTEMPTS = 4
LONGEST_WAIT = 30  # seconds; the next run is only half an hour away
UNEXPECTED = "Spotify sent a reply in an unexpected format."


class CollectorError(Exception):
    """The plays could not be collected, so nothing should be saved."""


def refresh(client_id, client_secret, refresh_token, **how):
    """Return a one-hour access token, and a new refresh token if Spotify replaced it."""
    form = {"grant_type": "refresh_token", "refresh_token": refresh_token}
    reply = _token(client_id, client_secret, form, how)
    return reply["access_token"], reply.get("refresh_token")


def exchange_code(client_id, client_secret, code, **how):
    """Finish a sign-in and return its refresh token."""
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI}
    reply = _token(client_id, client_secret, form, how)
    if not reply.get("refresh_token"):
        raise CollectorError(UNEXPECTED)
    return reply["refresh_token"]


def recently_played(access_token, **how):
    """Spotify's unchanged reply with at most 50 plays, newest first."""
    reply = _send(PLAYS_URL, {"Authorization": f"Bearer {access_token}"}, None, **how)
    try:
        good = isinstance(reply["items"], list) and all(
            isinstance(item["played_at"], str) and isinstance(item["track"], dict)
            for item in reply["items"]
        )
    except (KeyError, TypeError):
        good = False
    if not good:
        raise CollectorError(UNEXPECTED)
    return reply


def _token(client_id, client_secret, form, how):
    login = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    headers = {
        "Authorization": f"Basic {login}",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    reply = _send(TOKEN_URL, headers, urlencode(form).encode(), **how)
    if not isinstance(reply, dict) or not reply.get("access_token"):
        raise CollectorError(UNEXPECTED)
    return reply


def _send(url, headers, data, *, opener=urllib.request.urlopen, sleep=time.sleep):
    request = urllib.request.Request(url, data=data, headers=headers)
    for attempt in range(ATTEMPTS):
        wait = 2**attempt
        try:
            with opener(request, timeout=20) as response:
                body = response.read()
        except HTTPError as error:
            if error.code == 429:
                wait = _seconds(error.headers.get("Retry-After"), wait)
                if wait > LONGEST_WAIT:
                    raise CollectorError(f"Spotify asked to wait {wait} seconds.") from None
            elif error.code < 500:
                raise CollectorError(_refusal(error)) from None
            problem = f"status {error.code}"
        except (OSError, http.client.HTTPException) as error:
            problem = type(error).__name__
        else:
            try:
                return json.loads(body)
            except ValueError:
                raise CollectorError("Spotify sent something that isn't JSON.") from None
        if attempt < ATTEMPTS - 1:
            sleep(wait)
    raise CollectorError(f"Spotify failed {ATTEMPTS} times; the last was {problem}.") from None


def _seconds(text, default):
    try:
        return max(1, int(text))
    except (TypeError, ValueError):
        return default


def _refusal(error):
    try:
        reason = json.loads(error.read())["error"]
    except (KeyError, OSError, TypeError, ValueError):
        reason = None
    if reason == "invalid_grant":
        return "The Spotify sign-in has ended or was refused: sign in again (see the README)."
    if reason == "invalid_client":
        return "Spotify doesn't accept the client ID or secret: sign in again (see the README)."
    return f"Spotify refused with status {error.code}."
