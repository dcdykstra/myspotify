"""The AWS Lambda that saves the owner's latest Spotify plays to S3 every 30 minutes."""

import gzip
import json
import os
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError

from collector import spotify, store

STATE = "state/latest.json"
MOST_PLAYS = 50  # the most Spotify returns
DAILY_LOAD_HOUR = 10  # UTC; the hub loads new files at 10:30


def collect(bucket, s3, now, reply):
    """Save the reply as a new file if it has news, and return the file's name."""
    times = [item["played_at"] for item in reply["items"]]
    before = _previous(bucket, s3)
    new = set(times) - before
    # The run before the daily load always saves, so the hub can tell a quiet day from a fault.
    if not new and not (now.hour == DAILY_LOAD_HOUR and now.minute < 30):
        print("No new plays")
        return None
    # A full reply that shares nothing with the last one may have left plays out in between.
    gap = bool(before) and len(times) >= MOST_PLAYS and before.isdisjoint(times)
    content = {
        "format": 2,
        "fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "possible_gap": gap,
        "reply": reply,
    }
    key = f"listens/{now:%Y%m%dT%H%M%SZ}.json.gz"
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=gzip.compress(json.dumps(content).encode()),
        IfNoneMatch="*",  # fail rather than replace a file
    )
    # Written second: a failure in between repeats plays, and the hub skips those it has.
    if times:
        s3.put_object(Bucket=bucket, Key=STATE, Body=json.dumps(times).encode())
    print(f"Saved {len(new)} new play(s) to {key}" + (", after a possible gap" if gap else ""))
    return key


def _previous(bucket, s3):
    """When the plays in the last reply happened. Empty on the first run."""
    try:
        return set(json.loads(s3.get_object(Bucket=bucket, Key=STATE)["Body"].read()))
    except ClientError as error:
        if error.response["Error"]["Code"] != "NoSuchKey":
            raise
    except (TypeError, ValueError):
        print("The list of earlier plays is unreadable, so it starts again")
    return set()


def handler(event, context):
    ssm = boto3.client("ssm")
    secrets = store.read(ssm)
    access_token, replacement = spotify.refresh(
        secrets["client_id"], secrets["client_secret"], secrets["refresh_token"]
    )
    if replacement and replacement != secrets["refresh_token"]:
        # The old one has stopped working, so nothing may fail before this is saved.
        store.save(ssm, "refresh_token", replacement)
    reply = spotify.recently_played(access_token)
    return {"key": collect(os.environ["BUCKET"], boto3.client("s3"), datetime.now(UTC), reply)}
