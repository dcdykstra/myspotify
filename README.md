# Listening collector

A small AWS Lambda that asks Spotify for the owner's latest plays every 30 minutes and saves them to a private S3 bucket. Another project reads the files every morning.

- Spotify returns at most 50 plays. Each run asks for all of them, so runs overlap and late plays are caught.
- A run adds one compressed file, such as `listens/20261228T100004Z.json.gz`, with Spotify's reply unchanged. Without new plays it adds nothing, except at 10:00 UTC, just before the files are read.
- `possible_gap` in a file means more than 50 plays may have finished since the run before.
- After 3 failed runs in a row, AWS sends an email.
- `src/` is older code. The collector doesn't use it.

## Test

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements-dev.txt
    .venv/Scripts/python -m pytest

## Sign in to Spotify

Needed once, and again every 180 days. In the [Spotify dashboard](https://developer.spotify.com/dashboard), the app needs the redirect address `http://127.0.0.1:8888/callback`.

In AWS CloudShell, in the region where the collector runs:

    git clone https://github.com/dcdykstra/myspotify.git && cd myspotify
    python3 -m collector.sign_in

After you approve, the browser shows a page that can't be reached. That is expected: copy its whole address into CloudShell. The client ID, secret and token are stored encrypted in Parameter Store, under `/listening-collector/`.

## Deploy

Sign in first. Then, in the same fresh clone:

    sam deploy --guided --stack-name listening-collector --capabilities CAPABILITY_IAM

Use the same alert email as before, and confirm AWS's subscription email if one arrives.

## Run by hand

In the Lambda console, run a test with `{}`. Removing the setup keeps the bucket and its files.
