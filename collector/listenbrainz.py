"""Read a person's public plays from ListenBrainz.

Errors never include the web address, because it contains the username.
"""

import http.client
import json
import time
import urllib.request
from urllib.error import HTTPError
from urllib.parse import quote

API = "https://api.listenbrainz.org/1"
PLAYS_PER_PAGE = 1000  # the most ListenBrainz allows
ATTEMPTS = 5
DAY = 86_400
UNEXPECTED = "ListenBrainz sent a reply in an unexpected format."


class CollectorError(Exception):
    """The plays could not be collected, so nothing should be saved."""


def get_json(url, *, opener=urllib.request.urlopen, sleep=time.sleep):
    request = urllib.request.Request(url, headers={"User-Agent": "listening-collector/1.0"})
    for attempt in range(ATTEMPTS):
        wait = 2**attempt
        try:
            with opener(request, timeout=30) as response:
                body = response.read()
        except HTTPError as error:
            if error.code == 404:
                raise CollectorError("ListenBrainz doesn't know this username.") from None
            if error.code != 429 and error.code < 500:
                raise CollectorError(f"ListenBrainz refused with status {error.code}.") from None
            problem = f"status {error.code}"
            if error.code == 429:
                wait = _rate_limit_wait(error.headers, wait)
        except (OSError, http.client.HTTPException) as error:
            problem = type(error).__name__
        else:
            try:
                return json.loads(body)
            except ValueError:
                raise CollectorError("ListenBrainz sent something that isn't JSON.") from None
        if attempt < ATTEMPTS - 1:
            sleep(wait)
    raise CollectorError(f"ListenBrainz failed {ATTEMPTS} times; the last was {problem}.")


def _rate_limit_wait(headers, default):
    try:
        return max(1, int(headers["X-RateLimit-Reset-In"]))
    except (TypeError, ValueError):
        return default


def fetch_pages(username, now, days, *, get=get_json):
    """Return ListenBrainz's unchanged replies covering the last `days` days.

    Replies can repeat a play or reach past the window. The loader skips plays it has.
    """
    pages = []
    max_ts = now + 1
    while True:
        page = get(
            f"{API}/user/{quote(username, safe='')}/listens?count={PLAYS_PER_PAGE}&max_ts={max_ts}"
        )
        try:
            listens = page["payload"]["listens"]
            times = [play["listened_at"] for play in listens]
        except (KeyError, TypeError):
            raise CollectorError(UNEXPECTED) from None
        if not isinstance(listens, list) or not all(type(ts) is int for ts in times):
            raise CollectorError(UNEXPECTED)
        pages.append(page)
        if not times or min(times) < now - days * DAY:
            return pages
        oldest = min(times)
        # max_ts leaves out its own second, so ask for the oldest second again in case
        # it continues on the next page, unless that would repeat the same request.
        max_ts = oldest + 1 if oldest + 1 < max_ts else oldest
