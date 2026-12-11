#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -Eeuo pipefail
repos=${1:?}
logs=${2:?}
shift 2
remote=("$@")
guest=$("${remote[@]}" 'mktemp -d /var/tmp/rpt-defaults-qa.XXXXXXXX')
[[ "$guest" =~ ^/var/tmp/rpt-defaults-qa\.[a-zA-Z0-9]+$ ]]
tar -C "$repos" -cf - . | "${remote[@]}" "tar -xf - -C '$guest'; chmod 0755 '$guest'"
"${remote[@]}" 'sudo sh -s' <<'SH'
set -eu
test "$(systemd-detect-virt --vm)" = qemu
test "$(hostname -s)" = rpt-image-smoke
# jq is a harness-only dependency; install before taking any migration baseline.
if ! command -v jq >/dev/null; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends jq
fi
printf 'disposable-defaults-qa\n' > /run/rpt-defaults-acceptance
SH
"${remote[@]}" "sudo bash '$guest/check-in-guest.sh' --disposable-qemu '$guest'" |
    tee "$logs/defaults-migration.txt"
