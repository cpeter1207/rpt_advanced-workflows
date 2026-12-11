#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -Eeuo pipefail

[[ $# == 1 ]] || { echo 'Usage: signed-apt-smoke.sh DEFAULTS_REPO_CHECKOUT' >&2; exit 2; }
defaults=$(realpath -- "$1")
scripts=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
chmod 0755 "$work"
mkdir "$work/candidate"
new=0.1.0~alpha27-1
old=0.1.0~alpha26-1

# These two synthetic control records test real APT policy; they are not a
# stand-in for running the actual ARM64 controller in the VM acceptance test.
for name in rpt-advanced librptadv-product3; do
    depends="librptadv-product3 (= $new)"
    if [[ "$name" == librptadv-product3 ]]; then
        depends='rpt-advanced-defaults (>= 1.0.0-1), rpt-advanced-defaults (<< 2~)'
    fi
    stage="$work/$name"
    mkdir -p "$stage/DEBIAN"
    cat > "$stage/DEBIAN/control" <<CONTROL
Package: $name
Version: $new
Architecture: arm64
Maintainer: QA <qa@example.invalid>
Depends: $depends
Description: APT acceptance metadata fixture, not an actual controller
CONTROL
    dpkg-deb --root-owner-group --build "$stage" "$work/candidate/${name}_${new}_arm64.deb"
done

bash "$scripts/prepare.sh" "$work/repositories" "$work/candidate" "$defaults"
status() {
    local version=$1 catalog_version=${2:-}
    cat > "$work/status" <<CONTROL
Package: rpt-advanced
Status: install ok installed
Priority: optional
Section: hamradio
Architecture: arm64
Version: $version
Depends: librptadv-product3 (= $version)
Description: QA controller state fixture

Package: librptadv-product3
Status: install ok installed
Priority: optional
Section: hamradio
Architecture: arm64
Version: $version
Description: QA product state fixture
CONTROL
    if [[ -n "$catalog_version" ]]; then
        sed -i '/^Description: QA product state fixture/i Depends: rpt-advanced-defaults (>= 1.0.0-1), rpt-advanced-defaults (<< 2~)' "$work/status"
        cat >> "$work/status" <<CONTROL

Package: rpt-advanced-defaults
Status: install ok installed
Priority: optional
Section: hamradio
Architecture: all
Version: $catalog_version
Description: QA defaults state fixture
CONTROL
    fi
}
select_repo() {
    local repo="$work/repositories/$1"
    printf 'deb [signed-by=%s/key.gpg] file:%s ./\n' "$repo" "$repo" > "$work/source.list"
    mkdir "$work/lists-$1"
    apt_opts=(-o "Dir::Etc::sourcelist=$work/source.list" -o Dir::Etc::sourceparts=-
              -o "Dir::State::lists=$work/lists-$1" -o "Dir::State::status=$work/status"
              -o APT::Get::AllowUnauthenticated=false -o APT::Architecture=arm64)
    apt-get "${apt_opts[@]}" update
}
status "$old"
select_repo transition
apt-get "${apt_opts[@]}" --simulate --no-remove install "rpt-advanced=$new" > "$work/transition.log"
grep -F "Inst rpt-advanced [$old] ($new" "$work/transition.log"
grep -F 'Inst rpt-advanced-defaults (1.0.0-1' "$work/transition.log"
status "$new" 1.0.0-1
select_repo defaults-update
(
    cd "$work"
    apt-get "${apt_opts[@]}" download rpt-advanced-defaults=1.0.1-1
    cmp rpt-advanced-defaults_1.0.1-1_all.deb \
        "$work/repositories/defaults-update/rpt-advanced-defaults_1.0.1-1_all.deb"
)
apt-get "${apt_opts[@]}" --simulate --no-remove install --only-upgrade rpt-advanced-defaults=1.0.1-1 > "$work/update.log"
[[ $(grep '^Inst ' "$work/update.log" | awk '{print $2}') == rpt-advanced-defaults ]]
status "$new" 1.0.1-1
select_repo incompatible
if apt-get "${apt_opts[@]}" --simulate --no-remove install "rpt-advanced=$new" rpt-advanced-defaults=2.0.0-1     > "$work/reject.log" 2>&1; then
    echo 'Expected APT to reject the incompatible package.' >&2
    exit 1
fi
grep -F 'rpt-advanced-defaults (< 2~)' "$work/reject.log"
# Tamper with only metadata after signing; exercise verification from a fresh list directory.
printf '\n' >> "$work/repositories/defaults-update/Packages"
printf 'deb [signed-by=%s/key.gpg] file:%s ./\n' "$work/repositories/defaults-update" "$work/repositories/defaults-update" > "$work/source.list"
mkdir "$work/lists-corrupt"
if apt-get "${apt_opts[@]}" -o "Dir::State::lists=$work/lists-corrupt" update > "$work/reject-hash.log" 2>&1; then
    echo 'Expected APT to reject altered signed repository metadata.' >&2
    exit 1
fi
grep -Eq '(Hash Sum mismatch|File has unexpected size)' "$work/reject-hash.log"
echo 'PASS: signed APT accepted transition and defaults-only update; rejected incompatible v2 and altered metadata.'
