"""Create a private password-login credential for the HomeCinema service."""

import argparse
from getpass import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    password = getpass("HomeCinema password: ")
    if not 12 <= len(password) <= 128 or password != getpass("Repeat password: "):
        parser.error("Use a matching password between 12 and 128 characters")
    salt = secrets.token_bytes(32)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310000)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(args.output, flags, 0o600), "w", encoding="utf-8") as file:
        json.dump({"salt": salt.hex(), "digest": digest.hex(), "key": secrets.token_hex(32)}, file)
        file.write("\n")


if __name__ == "__main__":
    main()
