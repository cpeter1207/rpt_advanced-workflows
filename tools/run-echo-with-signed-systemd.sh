#!/bin/bash
## @file
## @brief Run one paired EchoLink review with the packaged socket in the isolated sibling.
set -euo pipefail
test "$EUID" = 0
test "$(cat /proc/1/comm)" = systemd
test "$(ls -A /sys/class/net)" = lo
test "$(dpkg --print-architecture)" = amd64
mapfile -t config </fixture/echo-config
test "${#config[@]}" = 3
workspace=${config[0]}
multiarch=${config[1]}
parent_netns=${config[2]}
test "$multiarch" = "$(dpkg-architecture -qDEB_HOST_MULTIARCH)"
test "$(readlink /proc/self/ns/net)" != "$parent_netns"
test "$(readlink /proc/self/ns/net)" = "$(readlink /proc/1/ns/net)"

# Authenticate the expected worker independently of the installed filesystem.
cd /fixture/echo-signed
sha256sum --strict -c SHA256SUMS
unit=rpt-advanced-echolink-gateway
worker=/usr/libexec/$unit
units=/usr/lib/systemd/system
dpkg-deb -x "${unit}_"*.deb /fixture/echo-expected
expected=$(sha256sum "/fixture/echo-expected$worker")
dpkg -i ./*.deb
for archive in ./*.deb; do
	package=$(dpkg-deb -f "$archive" Package)
	test "$(dpkg-query -W -f='${db:Status-Abbrev}' "$package")" = 'ii '
	test "$(dpkg-query -W -f='${Version}' "$package")" = "$(dpkg-deb -f "$archive" Version)"
	verified=$(dpkg --verify "$package")
	test -z "$verified"
done
for file in "$worker" "$units/$unit.socket" "$units/$unit@.service"; do
	test -f "$file"
	test ! -L "$file"
	cmp "/fixture/echo-expected$file" "$file"
done
lib=/usr/lib/$multiarch
grep -Fxq "ExecStart=$worker rpt-advanced $lib/rpt_advanced" "$units/$unit@.service"
cmp "$lib/librptadv_gateway_pcm.so.1" "/fixture/sdk$lib/librptadv_gateway_pcm.so.1"
systemctl daemon-reload
systemctl start "$unit.socket"
trap 'systemctl stop "$unit.socket"' EXIT
systemctl is-active --quiet "$unit.socket"

# PID 1 starts the gateway using its installed libraries. Only the reviewer
# and its foreground descendants receive the caller's SDK and coverage paths.
cd "$workspace"
RUST_TEST_THREADS=1 LLVM_PROFILE_FILE='/fixture/profiles/echo-%p-%m.profraw' \
	RPTADV_TEST_PARENT_NETNS="$parent_netns" RPTADV_TEST_ECHO_WORKER_SHA256="${expected%% *}" \
	RPTADV_TEST_ECHO_PROVIDER="$lib/librptadv_echolink.so.1" \
	RPT_ADVANCED_LIBDIR="$workspace/build" LD_LIBRARY_PATH="$workspace/build:/fixture/sdk$lib" \
	CC="cc -I/fixture/sdk/usr/include -I/fixture/sdk/usr/include/$multiarch" \
	/fixture/api-entrypoint /usr/bin/python3 -B tests/managed_station_fixture/run_reviews.py \
	"$workspace/build/rpt-advanced" --reviewer-binary /fixture/reviewer --isolated-echo
systemctl stop "$unit.socket"
trap - EXIT
echo PRODUCT_REAL_SIGNED_ECHOLINK_PASS
