"""Publish an Android build preconfigured for this HomeCinema installation."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from publish_android_tv import fingerprint, publish


ORIGIN_ASSET = "assets/homecinema-server.txt"


def signing_identity(directory):
    key = directory / "signing.pk8"
    certificate = directory / "certificate.pem"
    if not directory.exists():
        with tempfile.TemporaryDirectory(prefix=".apk-key-", dir=directory.parent) as temp:
            stage = Path(temp) / "identity"
            stage.mkdir(mode=0o700)
            private = Path(temp) / "private.pem"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-days", "36500",
                 "-subj", "/CN=HomeCinema Android", "-keyout", private, "-out", stage / certificate.name],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            subprocess.run(
                ["openssl", "pkcs8", "-topk8", "-nocrypt", "-outform", "DER", "-in", private,
                 "-out", stage / key.name],
                check=True,
            )
            (stage / key.name).chmod(0o600)
            os.rename(stage, directory)
    if directory.is_symlink() or not key.is_file() or not certificate.is_file():
        raise ValueError("Restore the Android signing identity before rebuilding the server APK")
    return key, certificate


def build(template, origin, identity, root, code, name):
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]{1,253}", origin):
        raise ValueError("Expected the installed HTTPS address")
    key, certificate = signing_identity(identity)
    with tempfile.TemporaryDirectory(prefix=".server-apk-", dir=root.parent) as temp:
        stage = Path(temp)
        configured = stage / "configured.apk"
        aligned = stage / "aligned.apk"
        signed = stage / "signed.apk"
        shutil.copyfile(template, configured)
        with ZipFile(configured, "a") as apk:
            if ORIGIN_ASSET in apk.namelist():
                raise ValueError("The Android template already contains a server")
            apk.writestr(ORIGIN_ASSET, origin + "\n")
        subprocess.run(["zipalign", "-f", "4", configured, aligned], check=True)
        subprocess.run(
            ["apksigner", "sign", "--key", key, "--cert", certificate, "--v1-signing-enabled", "false",
             "--out", signed, aligned],
            check=True,
        )
        subprocess.run(["apksigner", "verify", signed], check=True)
        size, digest = fingerprint(signed)
        publish(root, signed, {"versionCode": code, "versionName": name, "size": size, "sha256": digest},
                personalized=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("template", type=Path)
    cli.add_argument("origin")
    cli.add_argument("identity", type=Path)
    cli.add_argument("root", type=Path)
    cli.add_argument("code", type=int)
    cli.add_argument("name")
    args = cli.parse_args()
    build(args.template, args.origin, args.identity, args.root, args.code, args.name)
