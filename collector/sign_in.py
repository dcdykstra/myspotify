"""Sign in to Spotify and store the result in AWS. Run it in AWS CloudShell:

    python3 -m collector.sign_in
"""

import secrets
import sys
from getpass import getpass
from urllib.parse import parse_qs, urlencode, urlsplit

import boto3

from collector import spotify, store
from collector.spotify import CollectorError


def link(client_id, state):
    query = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": spotify.REDIRECT_URI,
        "scope": "user-read-recently-played",
        "state": state,
    }
    return f"https://accounts.spotify.com/authorize?{urlencode(query)}"


def code_from(address, state):
    query = parse_qs(urlsplit(address.strip()).query)
    # `state` proves the address belongs to the link printed just now.
    if query.get("state") != [state]:
        raise CollectorError("That address belongs to a different sign-in. Run this again.")
    if "error" in query:
        raise CollectorError("Spotify access was not approved, so nothing was stored.")
    if "code" not in query:
        raise CollectorError("That address has no code in it. Copy the whole address.")
    return query["code"][0]


def main(ssm, ask=input, ask_hidden=getpass):
    client_id = ask("Client ID: ").strip()
    client_secret = ask_hidden("Client secret (stays hidden as you paste): ").strip()
    state = secrets.token_urlsafe()
    print("\nOpen this link in your browser and approve:\n")
    print(link(client_id, state))
    print("\nThe browser then shows a page that can't be reached. That is expected.")
    address = ask("Copy that page's whole address and paste it here: ")
    token = spotify.exchange_code(client_id, client_secret, code_from(address, state))
    # Try everything before storing it, so a mistake never replaces a working sign-in.
    access_token, replacement = spotify.refresh(client_id, client_secret, token)
    plays = spotify.recently_played(access_token)["items"]
    store.save(ssm, "client_id", client_id)
    store.save(ssm, "client_secret", client_secret)
    store.save(ssm, "refresh_token", replacement or token)
    print(f"\nDone. Spotify shared {len(plays)} recent plays, and the sign-in is stored.")
    print("It lasts 180 days. Enter today's date in Tostada: Listening, Settings.")


if __name__ == "__main__":
    try:
        main(boto3.client("ssm"))
    except CollectorError as error:
        sys.exit(str(error))
