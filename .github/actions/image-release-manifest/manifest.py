"""Describe the released ARM packages and corresponding source from staged assets."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

MANIFEST = "release-manifest.json"
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
TAG = re.compile(r"v[0-9][A-Za-z0-9.+_-]*")
ASSET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")


def digest(path):
    """Read the exact bytes published by the release workflow."""
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def describe(directory, repository, tag, source_archive=None):
    """Read package metadata, preserving Debian version epoch and prerelease."""
    if not REPOSITORY.fullmatch(repository) or not TAG.fullmatch(tag):
        raise ValueError("invalid release identity")
    if source_archive is None:
        sources = sorted(directory.glob("*.tar.gz")) + sorted(directory.glob("*.tar.xz"))
        if len(sources) != 1:
            raise ValueError("specify the corresponding source archive")
        source = sources[0]
    else:
        if not ASSET.fullmatch(source_archive):
            raise ValueError("invalid source archive filename")
        source = directory / source_archive
    if not source.is_file() or not source.name.endswith((".tar.gz", ".tar.xz")):
        raise ValueError("corresponding source archive is missing")
    release_url = f"https://github.com/{repository}/releases/download/{quote(tag, safe='')}"

    def asset(path):
        if not ASSET.fullmatch(path.name):
            raise ValueError("unnormalized release asset filename")
        return {"url": f"{release_url}/{quote(path.name, safe='')}", "sha256": digest(path)}

    packages = {}
    for path in sorted(directory.glob("*.deb")):
        metadata = subprocess.run(
            ["dpkg-deb", "--field", str(path), "Package", "Version", "Architecture"],
            check=True,
            capture_output=True,
            text=True,
        )
        fields = dict(line.split(": ", 1) for line in metadata.stdout.splitlines())
        name = fields["Package"]
        architecture = fields["Architecture"]
        if architecture not in {"arm64", "all"}:
            continue
        key = (name, architecture)
        if key in packages:
            raise ValueError("duplicate package architecture in release")
        packages[key] = {
            "package": name,
            "version": fields["Version"],
            "architecture": architecture,
            **asset(path),
            "source": repository,
        }
    if not packages:
        raise ValueError("release contains no ARM64 or architecture-independent packages")
    return {
        "repository": repository,
        "tag": tag,
        "packages": list(packages.values()),
        "sources": {repository: asset(source)},
    }


def main():
    """Write one portable manifest to the release artifact directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("repository")
    parser.add_argument("tag")
    parser.add_argument("--source-archive")
    args = parser.parse_args()
    try:
        result = describe(args.directory, args.repository, args.tag, args.source_archive)
        (args.directory / MANIFEST).write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"release-manifest: {error}\n")


if __name__ == "__main__":
    main()
