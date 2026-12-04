#!/usr/bin/env python3
"""Build native Debian 13 packages from the pinned, unmodified Sofia source."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from provision_private_sofia import VERSION, prepare_source


def main():
    """Stage the verified runtime, SDK and complete upstream source archive."""
    output = Path(sys.argv[1]).resolve()
    arch = subprocess.check_output(
        ["dpkg", "--print-architecture"], text=True
    ).strip()
    if arch not in {"amd64", "arm64"}:
        raise ValueError(f"unsupported release architecture {arch}")
    with tempfile.TemporaryDirectory(prefix="sofia-debian-") as temporary:
        work = Path(temporary)
        archive, source = prepare_source(work)
        subprocess.run(
            ["dpkg-buildpackage", "-us", "-uc", "-B"],
            cwd=source,
            check=True,
            timeout=900,
        )
        version = f"{VERSION}-0"
        packages = []
        for name in ("libsofia-sip-ua0", "libsofia-sip-ua-dev"):
            package = work / f"{name}_{version}_{arch}.deb"
            fields = subprocess.check_output(
                ["dpkg-deb", "-f", str(package), "Package", "Version", "Architecture"],
                text=True,
            ).splitlines()
            if fields != [f"Package: {name}", f"Version: {version}", f"Architecture: {arch}"]:
                raise ValueError(f"unexpected metadata in {package.name}")
            packages.append(package)
        output.mkdir(parents=True, exist_ok=True)
        for path in [*packages, archive]:
            shutil.copyfile(path, output / path.name)


if __name__ == "__main__":
    main()
