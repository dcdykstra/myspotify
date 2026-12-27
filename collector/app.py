"""The AWS Lambda that saves recent ListenBrainz plays to S3 once a day."""

import gzip
import json
import os
from datetime import UTC, datetime

import boto3

from collector.listenbrainz import fetch_pages

DEFAULT_DAYS = 30
MAX_DAYS = 365


def collect(username, bucket, s3, now, days=DEFAULT_DAYS, *, fetch=fetch_pages):
    """Save every reply for the window as one new file, and return its name."""
    if type(days) is not int or not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be a whole number from 1 to {MAX_DAYS}.")
    pages = fetch(username, int(now.timestamp()), days)
    content = {
        "format": 1,
        "fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": days,
        "pages": pages,
    }
    key = f"listens/{now:%Y%m%dT%H%M%SZ}.json.gz"
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=gzip.compress(json.dumps(content).encode()),
        IfNoneMatch="*",  # fail rather than replace a file
    )
    print(f"Saved {len(pages)} page(s) to {key}")
    return key


def handler(event, context):
    """Run by the daily schedule. Send {"days": 60} by hand to recover from a long outage."""
    key = collect(
        os.environ["LISTENBRAINZ_USERNAME"],
        os.environ["BUCKET"],
        boto3.client("s3"),
        datetime.now(UTC),
        days=event.get("days", DEFAULT_DAYS),
    )
    return {"key": key}
