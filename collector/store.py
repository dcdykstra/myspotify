"""Keeps the Spotify secrets, encrypted, in AWS Parameter Store."""

from collector.spotify import CollectorError

FOLDER = "/listening-collector/"
NAMES = ("client_id", "client_secret", "refresh_token")


def read(ssm):
    reply = ssm.get_parameters(Names=[FOLDER + name for name in NAMES], WithDecryption=True)
    found = {item["Name"].removeprefix(FOLDER): item["Value"] for item in reply["Parameters"]}
    if set(found) != set(NAMES):
        raise CollectorError("The Spotify secrets are missing: run python -m collector.sign_in.")
    return found


def save(ssm, name, value):
    ssm.put_parameter(Name=FOLDER + name, Value=value, Type="SecureString", Overwrite=True)
