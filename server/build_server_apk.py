"""Publish an Android build preconfigured for this HomeCinema installation."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import ssl
import tempfile
from zipfile import ZipFile

from publish_android_tv import fingerprint, publish


ORIGIN_ASSET = "assets/homecinema-server.txt"
PLACEHOLDER_HOST = ".".join(("a" * 60, "b" * 60, "c" * 60, "d" * 62, "invalid"))
PLACEHOLDER_CA_SHA256 = "96bcec06264976f37460779acf28c5a7cfe8a3c0aae11a8ffcee05c0bddf08c6"
PEM_CERT = re.compile(rb"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----")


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


def configure_template(template, target, origin, ca_cert):
    with ZipFile(template) as source, ZipFile(target, "w") as apk:
        names = source.namelist()
        if ORIGIN_ASSET in names or len(names) != len(set(names)):
            raise ValueError("Unexpected server APK template")
        replacements = {}
        if ca_cert:
            with ca_cert.open("rb") as stream:
                pem = stream.read(65537)
            certificates = PEM_CERT.findall(pem)
            if len(pem) > 65536 or not certificates or PEM_CERT.sub(b"", pem).strip():
                raise ValueError("The Android trust file must contain only public PEM certificates")
            anchors = []
            configs = []
            for entry in names:
                if not entry.startswith("res/"):
                    continue
                if entry.endswith(".pem"):
                    data = source.read(entry).strip()
                    if PEM_CERT.fullmatch(data):
                        der = ssl.PEM_cert_to_DER_cert(data.decode("ascii"))
                        if hashlib.sha256(der).hexdigest() == PLACEHOLDER_CA_SHA256:
                            anchors.append(entry)
                elif entry.endswith(".xml"):
                    data = source.read(entry)
                    for encoding in ("ascii", "utf-16le"):
                        if data.count(PLACEHOLDER_HOST.encode(encoding)) == 1:
                            configs.append((entry, data, encoding))
            if len(anchors) != 1 or len(configs) != 1:
                raise ValueError("Expected one certificate and one domain placeholder in the Android template")
            replacements[anchors[0]] = b"\n".join(certificates) + b"\n"
            entry, config, encoding = configs[0]
            host = origin.removeprefix("https://")
            # Android trims domain text. Keep the compiled XML string pool offsets unchanged.
            replacements[entry] = config.replace(
                PLACEHOLDER_HOST.encode(encoding), host.ljust(len(PLACEHOLDER_HOST)).encode(encoding)
            )
        for entry in source.infolist():
            contents = replacements[entry.filename] if entry.filename in replacements else source.read(entry)
            apk.writestr(entry, contents)
        apk.writestr(ORIGIN_ASSET, origin + "\n")


def build(template, origin, identity, root, code, name, ca_cert=None):
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]{1,253}", origin):
        raise ValueError("Expected the installed HTTPS address")
    key, certificate = signing_identity(identity)
    with tempfile.TemporaryDirectory(prefix=".server-apk-", dir=root.parent) as temp:
        stage = Path(temp)
        configured = stage / "configured.apk"
        aligned = stage / "aligned.apk"
        signed = stage / "signed.apk"
        configure_template(template, configured, origin, ca_cert)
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
    cli.add_argument("--ca-cert", type=Path)
    args = cli.parse_args()
    build(args.template, args.origin, args.identity, args.root, args.code, args.name, args.ca_cert)
