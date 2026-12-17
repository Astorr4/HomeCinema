#!/usr/bin/env python3
"""Publish a signed Android TV release to the existing protected HomeCinema site."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


LOCK = Path("/run/lock/homecinema-android-torrclient.lock")
MAX_APK = 128 * 1024 * 1024


def release_info(manifest):
    with manifest.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError("Update metadata too large")
    data = json.loads(raw)
    code = data["versionCode"]
    name = data["versionName"]
    size = data["size"]
    digest = data["sha256"]
    if (type(code) is not int or code < 1 or type(size) is not int or not 1 <= size <= MAX_APK
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,39}", name)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ValueError("Invalid release metadata")
    return data


def fingerprint(apk):
    with apk.open("rb") as stream:
        return apk.stat().st_size, hashlib.file_digest(stream, "sha256").hexdigest()


def publish(root, apk, release, personalized=False):
    updates = root / ("homecinema-server-updates" if personalized else "homecinema-updates")
    updates.mkdir(mode=0o755, exist_ok=True)
    latest = updates / "latest.json"
    stable = root / ("HomeCinema-server.apk" if personalized else "HomeCinema.apk")
    code = release["versionCode"]
    versioned = updates / f"{code}.apk"
    wanted = release["size"], release["sha256"]
    previous = release_info(latest) if latest.exists() else None
    if previous and (code < previous["versionCode"] or
                     code == previous["versionCode"] and release != previous):
        raise ValueError("versionCode must increase for a different release")

    with tempfile.TemporaryDirectory(prefix=".release-", dir=updates) as stage_dir:
        stage = Path(stage_dir)
        candidate = stage / "candidate.apk"
        # Validate the staged copy before it becomes downloadable.
        with apk.open("rb") as source, candidate.open("wb") as target:
            remaining = MAX_APK + 1
            while remaining and (block := source.read(min(1024 * 1024, remaining))):
                target.write(block)
                remaining -= len(block)
        if fingerprint(candidate) != wanted:
            raise ValueError("APK checksum or size differs from release metadata")
        candidate.chmod(0o644)
        if versioned.exists():
            if fingerprint(versioned) != wanted:
                raise ValueError("This versionCode already has a different APK")
        else:
            candidate.replace(versioned)

        manifest = stage / "latest.json"
        manifest.write_text(json.dumps(release, separators=(",", ":")) + "\n", encoding="utf-8")
        manifest.chmod(0o644)
        if stable.exists():
            os.link(stable, stage / "previous.apk")
        os.link(versioned, stage / "stable.apk")
        (stage / "stable.apk").replace(stable)
        try:
            # Clients only discover the new version after all APK links are ready.
            manifest.replace(latest)
        except OSError:
            if (stage / "previous.apk").exists():
                (stage / "previous.apk").replace(stable)
            else:
                stable.unlink()
            raise


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("apk", type=Path)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--root", type=Path, default=Path("/var/www/lampa"))
    args = cli.parse_args()
    release = release_info(args.manifest)
    with LOCK.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        publish(args.root, args.apk, release)
    print(f"Published HomeCinema {release['versionName']} ({release['versionCode']})")
