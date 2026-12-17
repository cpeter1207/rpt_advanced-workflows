#!/usr/bin/env python3
"""Exercise the release build step's package handoff to artifact upload."""

import os
import re
import subprocess
import tempfile
import textwrap
from pathlib import Path

from stage_test_image_packages import ASTERISK_PACKAGES, PACKAGES


def main():
    """Verify release uploads and installed-image package staging."""
    installed_image = Path("containers/test.Dockerfile").read_text()
    assert "app-rpt-advanced" not in PACKAGES and "app-rpt-advanced" in ASTERISK_PACKAGES, (
        "only the exact dual-host historic source can stage the Asterisk adapter"
    )
    assert "librptadv-control-standalone-adapter1" in PACKAGES, (
        "installed image must stage the standalone control adapter dependency"
    )
    assert "librptadv-resolver-adapter1" in PACKAGES, (
        "installed image must stage the standalone resolver dependency"
    )
    assert (
        "COPY --from=runtime-packages /test-packages/ /tmp/packages/" in installed_image
    )
    workflow = Path(".github/workflows/release.yml").read_text()
    package_job = workflow.split("  packages:\n", 1)[1].split("  publish:\n", 1)[0]
    steps = re.split(r"(?m)^      - ", package_job)[1:]
    assert steps[0].startswith("uses: actions/checkout@"), "checkout must run first"
    dependency_step = steps[1]
    assert re.search(
        r"(?m)^\s+uses: cpeter1207/rpt_advanced-workflows/"
        r"\.github/actions/install-shared-dependencies@main$",
        dependency_step,
    ), "release must prepare selected dependencies immediately after checkout"
    assert re.search(r"(?m)^\s+install: ['\"]?true['\"]?\s*$", dependency_step), (
        "release must install dependencies over the base image's packages"
    )
    assert "/.github/actions/package-release-sofia@main" in package_job, (
        "release must install the pinned Debian Sofia packages before building"
    )
    build = workflow.split("      - name: Build Debian packages\n", 1)[1]
    run = build.split("      - uses:", 1)[0].split("run:", 1)[1].strip()
    if run.startswith("|\n"):
        run = textwrap.dedent(run[2:])
    upload = workflow.split("uses: actions/upload-artifact@", 1)[1]
    pattern = re.search(r"^\s+path: (.+)$", upload, re.MULTILINE).group(1)
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        workspace = root / "workspace"
        workspace.mkdir()
        sofia = workspace / "sofia-packages"
        sofia.mkdir()
        (sofia / "libsofia-sip-ua0_test_amd64.deb").write_text("sofia")
        builder = root / "dpkg-buildpackage"
        builder.write_text(
            "#!/bin/sh\nprintf package > ../rpt-advanced_test_amd64.deb\n"
        )
        builder.chmod(0o755)
        subprocess.run(
            ["sh", "-ec", run],
            cwd=workspace,
            env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}"},
            check=True,
        )
        assert not ({".", ".."} & set(pattern.split("/"))), "unsafe upload path"
        packages = list(workspace.glob(pattern))
        assert {package.read_text() for package in packages} == {"package", "sofia"}
    print("Release artifact path regression passed")


if __name__ == "__main__":
    main()
