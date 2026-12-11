#!/usr/bin/env bash
# Run in one disposable native Debian 13 quality container after installing
# the normal trusted build deps. Args: exact pinned checkout, evidence dir.
set -euo pipefail
. /etc/os-release
[[ "$ID" == debian && "$VERSION_ID" == 13 ]]
pin=f8cb12dfb25595ab1e4c0a26dd548f5d833c7e01
src=$(realpath "$1")
[[ $(git -C "$src" rev-parse HEAD) == "$pin" ]]
mkdir -p "$2"
evidence=$(realpath "$2")
[[ -z ${CARGO_ENCODED_RUSTFLAGS:-} && -z ${RUSTC_WRAPPER:-} && -z ${RUSTC_WORKSPACE_WRAPPER:-} && -z ${CARGO_TARGET_DIR:-} ]]
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export DEB_BUILD_OPTIONS="nocheck parallel=2" CARGO_BUILD_JOBS=2 CMAKE_BUILD_PARALLEL_LEVEL=2
inventory() { dpkg-query -W -f='${Package}\t${Architecture}\t${Version}\n' | LC_ALL=C sort; }
inventory > "$evidence/installed.tsv"
script_dir=$(cd "$(dirname "$0")" && pwd)
[[ $(dpkg --print-architecture) == arm64 ]]
[[ $(git hash-object "$src/packaging/external/build.py") == cc0dd429048cb9693d8b6ec32768ad2e35d3e823 ]]
build_pair() {
phase=$1
for name in "$phase-a" "$phase-second-path"; do
  parent="$scratch/$name"
  checkout="$parent/rptadv-codec-adapters"
  mkdir -p "$checkout"
  git -C "$checkout" init -q
  git -C "$checkout" fetch -q --depth=1 "$src" "$pin"
  git -C "$checkout" checkout -q --detach FETCH_HEAD
  [[ $(git -C "$checkout" rev-parse HEAD) == "$pin" ]]
  git -C "$checkout" apply "$script_dir/codec-native-prefix-map.patch"
  (
    cd "$checkout"
    epoch=$(dpkg-parsechangelog -S Timestamp)
    [[ $epoch =~ ^[0-9]+$ ]]
    export SOURCE_DATE_EPOCH=$epoch
    if [[ "$phase" == remap ]]; then export RUSTFLAGS="${RUSTFLAGS:+$RUSTFLAGS }--remap-path-prefix=$PWD=/usr/src/rptadv-codec-adapters"; fi
    printf 'revision=%s\nepoch=%s\nflags=%s\n' "$pin" "$epoch" "${RUSTFLAGS:-}"
    dpkg --print-architecture
    rustc -vV
    cargo -V
    cc --version
    dpkg-buildpackage -us -uc -b
  ) > "$evidence/$name.log" 2>&1 || { tail -80 "$evidence/$name.log" >&2; exit 1; }
  # Exercise the pinned packaging recipe's ABI checks on these exact archives.
  # Its normal prerequisite would rebuild them, so mark only that prerequisite old.
  (
    cd "$checkout"
    for archive in "$parent"/*.deb; do ln -s -- "$archive" build/; done
    make -j1 --assume-old=package-check package-artifact-check
  ) > "$evidence/$name.abi.log" 2>&1 || { tail -80 "$evidence/$name.abi.log" >&2; exit 1; }
  python3 "$script_dir/codec-package-inventory.py" "$checkout/build" "$parent" > "$evidence/$name.inventory.jsonl"
  (
    cd "$parent"
    archives=(*.deb)
    [[ "${#archives[@]}" == 27 ]]
    for archive in "${archives[@]}"; do [[ $(dpkg-deb -f "$archive" Architecture) == arm64 ]]; done
    dpkg-deb -f librptadv-codec-pcm1_*.deb Package | grep -Fx librptadv-codec-pcm1
    sha256sum -- *.deb | LC_ALL=C sort -k2
    for archive in *.deb; do
      printf '%s\t%s\t%s\n' "$archive" "$(dpkg-deb --ctrl-tarfile "$archive" | sha256sum | cut -d " " -f1)" "$(dpkg-deb --fsys-tarfile "$archive" | sha256sum | cut -d " " -f1)"
    done > "$evidence/$name.tarhash"
  ) > "$evidence/$name.sha256"
  cat "$evidence/$name.sha256"
done
inventory | cmp "$evidence/installed.tsv" -
}
build_pair remap
diff -u "$evidence/remap-a.sha256" "$evidence/remap-second-path.sha256" | tee "$evidence/remap.diff"
