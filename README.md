# Listening collector

A small AWS Lambda that saves the last 30 days of [ListenBrainz](https://listenbrainz.org) plays to a private S3 bucket every day at 10:00 UTC. ListenBrainz records the plays from Spotify. Another project reads the files.

Plays on ListenBrainz are public. The username and alert email are entered when deploying, so they are never stored here.

- Each run adds one compressed file, such as `listens/20261226T100004Z.json.gz`, holding ListenBrainz's replies unchanged. Files overlap, so late plays and missed days fix themselves.
- If any part of a run fails, nothing is saved and AWS sends an email.
- `src/` is older code that reads from Spotify directly. The collector doesn't use it.

## Test

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements-dev.txt
    .venv/Scripts/python -m pytest

## Deploy

Use AWS CloudShell, which has everything needed. Deploy from a fresh clone, because the whole folder is uploaded.

    git clone https://github.com/dcdykstra/myspotify.git && cd myspotify
    sam deploy --guided --stack-name listening-collector --capabilities CAPABILITY_IAM

Then confirm the subscription email from AWS, or no alerts will arrive.

## Run by hand

In the Lambda console, run a test with one of these:

| Event | Result |
|---|---|
| `{}` | Saves the last 30 days |
| `{"days": 60}` | Saves a longer window, up to 365 days, after a long outage |
| `{"days": 0}` | Fails on purpose, to check the alert email |

Removing the setup keeps the bucket and its files.
