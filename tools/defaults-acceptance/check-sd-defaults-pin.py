#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Confirm the SD recipe, installed inventory and actual defaults asset agree."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("inventory", type=Path)
    cli.add_argument("defaults_deb", type=Path)
    cli.add_argument("expected_tag")
    args = cli.parse_args()

    name = "rpt-advanced-defaults"
    rows = json.loads(args.manifest.read_text(encoding="utf-8"))["packages"]
    entries = [row for row in rows if row["package"] == name]
    require(len(entries) == 1, "Expected exactly one defaults package in the SD manifest")
    entry = entries[0]
    require(re.fullmatch(r"v1\.\d+\.\d+", args.expected_tag), "Expected a v1 defaults release")
    url = f"https://github.com/cpeter1207/{name}/releases/download/{args.expected_tag}/"
    require(entry["url"] == url + args.defaults_deb.name, "wrong defaults release or asset")
    require(entry["architecture"] == "all", "wrong defaults architecture in manifest")
    with args.defaults_deb.open("rb") as bundle:
        digest = hashlib.file_digest(bundle, "sha256").hexdigest()
    require(entry["sha256"] == digest, "wrong defaults package bytes")
    for field, expected in (
        ("Package", name),
        ("Architecture", "all"),
        ("Version", entry["version"]),
    ):
        actual = subprocess.check_output(
            ["dpkg-deb", "-f", args.defaults_deb, field], text=True
        ).strip()
        require(actual == expected, f"wrong package control field: {field}")
    inventory = [
        line.split("\t")
        for line in args.inventory.read_text(encoding="utf-8").splitlines()
    ]
    versions = [row[1] for row in inventory if row[0].partition(":")[0] == name]
    require(versions == [entry["version"]], "installed defaults version does not match its exact SD pin")
    print(f"PASS: SD manifest, SHA-256, Debian metadata, and installed defaults {versions[0]} agree.")


if __name__ == "__main__":
    main()
