#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -Eeuo pipefail

[[ $# == 5 && $(uname -m) == aarch64 ]] || {
    echo 'Usage (native ARM64): run-image-review.sh IMAGE_REPO CANDIDATE_ARM64_DEBS DEFAULTS_REPO EXPECTED_CONTROLLER_COMMIT LOG_DIR' >&2
    exit 2
}
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
image_repo=$(realpath -- "$1")
candidate=$(realpath -- "$2")
defaults=$(realpath -- "$3")
expected=$4
[[ "$expected" =~ ^[0-9a-f]{40}$ ]]
[[ $(cat "$candidate/source-commit.txt") == "$expected" ]]
(
    cd "$candidate"
    awk 'NF != 2 || ($2 != "source-commit.txt" && $2 !~ /^\.\/[a-zA-Z0-9._+~-]+\.deb$/) { exit 1 }' SHA256SUMS
    sha256sum --check --strict SHA256SUMS
    version=0.1.0~alpha26+defaultsqa2-1
    for name in rpt-advanced rpt-advanced-cli librptadv-product3 librptadv-file-adapter2         librptadv-speech-adapter2 librptadv-control-standalone-adapter1         librptadv-resolver-adapter1 librptadv-jitter-adapter1 libsofia-sip-ua0; do
        matches=("./${name}_"*_arm64.deb)
        [[ ${#matches[@]} == 1 && -f "${matches[0]}" ]]
        [[ $(dpkg-deb -f "${matches[0]}" Package) == "$name" ]]
        [[ $(dpkg-deb -f "${matches[0]}" Architecture) == arm64 ]]
        if [[ "$name" != libsofia-sip-ua0 ]]; then
            [[ $(dpkg-deb -f "${matches[0]}" Version) == "$version" ]]
        fi
        grep -Fq "  ${matches[0]}" SHA256SUMS
    done
    all=(./*.deb)
    [[ ${#all[@]} == 9 && $(wc -l < SHA256SUMS) == 10 ]]
)
mkdir -p -- "$5"
logs=$(realpath -- "$5")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

tag=image-4-1
baseline_commit=168d9f4582443aafe829a05e9c71ab83fd37ac23
[[ $(git -C "$image_repo" rev-parse "$tag^{commit}") == "$baseline_commit" ]]
image_name=rpt-advanced-pi-arm64.img.xz
url="https://github.com/cpeter1207/rpt-advanced-sd-image/releases/download/$tag/$image_name"
curl --fail --silent --show-error --location --retry 3 --proto '=https' --proto-redir '=https' \
    "$url" --output "$work/$image_name"
(
    cd "$work"
    printf '%s  %s\n' 99c8072933ed60629f2504ef7a7a928d261b854a0fd12cee63dc8a28877e4106 "$image_name" |
        sha256sum --check --strict
)
xz -dc "$work/$image_name" | dd of="$work/baseline.img" bs=4M conv=sparse status=none
rm -- "$work/$image_name"
bash "$here/prepare.sh" "$work/repositories" "$candidate" "$defaults"

# Keep the released image's emulator, network isolation, trust, and login checks.
# The only test overlay is a hook into its final, already verified disposable VM.
git -C "$image_repo" archive "$tag" scripts/smoke-image.sh scripts/smoke-login.py |
    tar -x -C "$work"
python3 - "$work/scripts/smoke-image.sh" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
source = path.read_text()
end = "printf '%s\\n' 'PASS: ARM64 guest boot"
assert source.count(end) == 1
source = source.replace(
    end,
    'stage="verify defaults package acceptance in disposable VM"\n'
    'bash "$RPT_DEFAULTS_HOST_HOOK" "$RPT_DEFAULTS_REPOSITORIES" "$logs" "${remote[@]}"\n' + end,
)
path.write_text(source)
PY

RPT_DEFAULTS_HOST_HOOK="$here/guest-hook.sh" RPT_DEFAULTS_REPOSITORIES="$work/repositories" \
    bash "$work/scripts/smoke-image.sh" "$work/baseline.img" "$logs"
