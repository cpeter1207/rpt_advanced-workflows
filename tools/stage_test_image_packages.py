"""Stage the exact runtime package set used by the installed test image."""

import re
import shutil
import sys
from pathlib import Path

PACKAGES = (
    "rpt-advanced",
    "rpt-advanced-cli",
    "librptadv-file-adapter2",
    "librptadv-speech-adapter2",
    "librptadv-control-standalone-adapter1",
    "librptadv-resolver-adapter1",
    "librptadv-jitter-adapter1",
)
ASTERISK_PACKAGES = ("app-rpt-advanced", "librptadv-control-asterisk-adapter1")


def legacy_asterisk(control):
    """Use only the package stanza from the exact requested source revision."""
    return re.search(r"(?m)^Package: app-rpt-advanced[ \t]*$", control) is not None


def package_artifacts(artifacts, package):
    return [
        path
        for path in artifacts
        if re.fullmatch(package + r"_[^_]+_[^_]+\.deb", path.name)
    ]


def select_packages(directory, *, asterisk=False):
    """Require one artifact per runtime package, including one product SONAME."""
    artifacts = list(directory.glob("*.deb"))
    selected = []
    names = PACKAGES + (ASTERISK_PACKAGES if asterisk else ())
    patterns = [(name, re.escape(name)) for name in names]
    patterns.append(("Product SONAME", r"librptadv-product[0-9]+"))
    if not asterisk:
        for package in ASTERISK_PACKAGES:
            if package_artifacts(artifacts, re.escape(package)):
                raise ValueError(f"Retired package unexpectedly built: {package}")
    for package, pattern in patterns:
        matches = package_artifacts(artifacts, pattern)
        if len(matches) != 1:
            raise ValueError(
                f"Expected exactly one {package} package, got {len(matches)}"
            )
        selected.extend(matches)
    return selected


def stage_packages(source, destination, *, asterisk=False):
    """Validate the complete set before copying into a new staging directory."""
    selected = select_packages(source, asterisk=asterisk)
    destination.mkdir()
    for package in selected:
        shutil.copy2(package, destination / package.name)


if __name__ == "__main__":
    source, destination, control = map(Path, sys.argv[1:])
    stage_packages(source, destination, asterisk=legacy_asterisk(control.read_text()))
