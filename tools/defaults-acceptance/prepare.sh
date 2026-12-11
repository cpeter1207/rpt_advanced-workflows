#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -Eeuo pipefail
[[ $# == 3 ]] || { echo 'Usage: prepare.sh NEW_OUTPUT CANDIDATE_CONTROLLER_DEBS DEFAULTS_REPO_CHECKOUT' >&2; exit 2; }

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
candidate=$(realpath -- "$2")
defaults=$(realpath -- "$3")
if [[ $(git -C "$defaults" rev-parse HEAD) != 37abb32422c8e2d8d01c831d20606574c0a1cd5e ||
      $(git -C "$defaults" rev-parse 'HEAD^{tree}') != 65f7692d2b2a3b22ec9da80951dc73c5fdd1a700 ]]; then
    echo 'Expected the exact merged expanded defaults source and verified tree.' >&2
    exit 1
fi
mkdir -- "$1"
out=$(realpath -- "$1")
chmod 0755 "$out"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

controllers=("$candidate"/rpt-advanced_*.deb)
products=("$candidate"/librptadv-product3_*.deb)
[[ ${#controllers[@]} == 1 && -f "${controllers[0]}" && ${#products[@]} == 1 && -f "${products[0]}" ]]
[[ $(dpkg-deb -f "${controllers[0]}" Architecture) == arm64 ]]
[[ $(dpkg-deb -f "${products[0]}" Architecture) == arm64 ]]
controller_version=$(dpkg-deb -f "${controllers[0]}" Version)
[[ $(dpkg-deb -f "${products[0]}" Version) == "$controller_version" ]]
depends=$(dpkg-deb -f "${products[0]}" Depends)
[[ "$depends" == *'rpt-advanced-defaults (>= 1.0.0-1)'* && "$depends" == *'rpt-advanced-defaults (<< 2~)'* ]]

git -C "$defaults" archive HEAD | tar -x -C "$work"
mkdir "$work"/{base,next,incompatible}
bash "$work/build-package.sh" 1.0.0-1 "$work/base"
test_data="$work/defaults/factory-defaults-v1.json"
python3 - "$test_data" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
doc = json.loads(path.read_text())
doc["site"]["radio"]["duplex_mode"] = "full"
doc["port"]["usb-simplex"]["tx-signaling"]["ptt"]["timing"]["settle_ms"] = 321
path.write_text(json.dumps(doc), encoding="utf-8")
PY
bash "$work/build-package.sh" 1.0.1-1 "$work/next"
bash "$work/build-package.sh" 2.0.0-1 "$work/incompatible"
# A wrong data format must fail before a package can be built, regardless of version.
printf '%s\n' '{"format":2,"profiles":[]}' > "$test_data"
if bash "$work/build-package.sh" 1.0.2-1 "$work/incompatible"; then
    echo 'Incompatible catalog format unexpectedly packaged.' >&2
    exit 1
fi
test ! -e "$work/incompatible/rpt-advanced-defaults_1.0.2-1_all.deb"

bash "$script_dir/signed-repo.sh" "$out/transition" "$candidate" "$work/base"
bash "$script_dir/signed-repo.sh" "$out/defaults-update" "$work/next"
bash "$script_dir/signed-repo.sh" "$out/incompatible" "$work/incompatible"
printf '%s\n' "$controller_version" > "$out/controller-version"
install -m 0644 "$script_dir/check-in-guest.sh" "$out/check-in-guest.sh"
