#!/bin/bash
# Source-owned dependency image for one native media job. No checkout
# credentials, .git directory or untracked files are sent to the builder.
set -euo pipefail
[[ $# == 1 && $GITHUB_REPOSITORY == cpeter1207/rpt-advanced-media ]]
uid=$(id -u)
gid=$(id -g)
[[ $uid != 0 && $gid != 0 ]]
# Only real Cargo manifests, target discovery files and the two checked locks.
# No test DSO, station configuration or application cache enters the image.
git -C "$1" archive --format=tar HEAD -- \
    containers/quality.Dockerfile containers/media-packages.tsv \
    Cargo.toml Cargo.lock src/lib.rs build.rs \
    worker/Cargo.toml worker/Cargo.lock worker/src/lib.rs worker/src/main.rs \
    worker/src/bin/rpt-advanced-speech.rs worker/build.rs worker/rust-toolchain.toml \
    worker/rust/media-ipc/Cargo.toml worker/rust/media-ipc/src/lib.rs \
    worker/rust/media-storage/Cargo.toml worker/rust/media-storage/src/lib.rs \
    worker/rust/media-storage/build.rs |
    docker build --pull --build-arg "MEDIA_UID=$uid" --build-arg "MEDIA_GID=$gid" \
        -f containers/quality.Dockerfile -t shared-quality:local -
