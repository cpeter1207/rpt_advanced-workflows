"""Materialize the exact pinned composite strips for a Docker-only diagnostic."""
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

root, stage = map(Path, sys.argv[1:3])
snapshot = sys.argv[3]
if not re.fullmatch(r"[0-9a-f]{40}", snapshot):
    raise ValueError("expected immutable signed APT archive revision")
codec_old = "f8cb12dfb25595ab1e4c0a26dd548f5d833c7e01"
codec_new = "3985be09b4a0fd2251cc48172846b64e75090703"
pins = json.loads((root / "controller/.github/dependencies.json").read_text())
codec, = (item for item in pins if item["repository"] == "rptadv-codec-adapters")
if codec["sha"] != codec_old:
    raise ValueError("unexpected controller candidate cohort")
codec["sha"] = codec_new
(stage / "manifest.json").write_text(json.dumps(pins, indent=2) + "\n")
composite = root / "workflows/.github/actions/install-shared-dependencies/action.yml"
steps = yaml.safe_load(composite.read_text())["runs"]["steps"]
prepare, signed, install = (item["run"] for item in steps if "run" in item)
nested, = (item for item in steps if "uses" in item)
if nested["uses"] != "cpeter1207/rptadv-shared-library-workflows/actions/install-candidate-dependencies@main":
    raise ValueError("unexpected nested action")
apt_url = "https://raw.githubusercontent.com/cpeter1207/USBRadioPlus/" + snapshot
living = "https://cpeter1207.github.io/USBRadioPlus"
if signed.count(living) != 1 or "signed-by=" not in signed:
    raise ValueError("unexpected signed APT step")
(stage / "tools.sh").write_text(prepare)
(stage / "signed.sh").write_text(signed.replace(living, apt_url))
verification = next(line for line in install.splitlines() if "sha256sum -c" in line)
install = install.replace(
    verification,
    verification + "\n" + r"""  printf '%s	%s	%s	%s
' "$(basename "$file")" "$repository" "$tag" "$(sha256sum < "$file" | cut -d' ' -f1)" >> "$GITHUB_WORKSPACE/evidence/verified-release-assets.tsv" """.rstrip(),
)
(stage / "install.sh").write_text(install)
action = root / "shared-library/actions/install-candidate-dependencies"
for arch in ("amd64", "arm64"):
    for version in ("1.87.0", "1.93.0"):
        checksum = action / f"rust-{version}-{arch}.sha256"
        if not checksum.is_file():
            raise ValueError(f"missing mandatory pinned action sibling: {checksum.name}")
materialized = stage / "candidate-action"
shutil.copytree(action, materialized)
bootstrap = materialized / "bootstrap-radio.sh"
data = bootstrap.read_text()
command = "archive=$(git ls-remote --exit-code https://github.com/cpeter1207/USBRadioPlus.git refs/heads/apt-repository)"
if data.count(command) != 1 or "signed-by=" not in data:
    raise ValueError("unexpected bootstrap APT step")
bootstrap.write_text(
    data.replace(command, "archive=$(printf '%s\\trefs/heads/apt-repository' '" + snapshot + "')")
)
