#!/bin/sh
## @file
## @brief Run one instrumented SA818 review against a newly allocated UART fixture.
set -eu

reviewer=${1:?expected the instrumented product reviewer}
test "$#" -eq 1
profile_dir=$(dirname "${LLVM_PROFILE_FILE:?expected the canonical coverage environment}")
# shellcheck source=tools/loopback-quality-container.sh
. "$(dirname "$0")/loopback-quality-container.sh"
prepare_loopback_container managed-sa818

peer=
trap '
	if [ -n "$peer" ]; then
		docker container rm --force --volumes "$peer" >/dev/null || true
	fi
	cleanup_loopback_container
' EXIT

workspace=$(pwd -P)
input="$work/input"
source="$input$workspace"
sdk="$input/fixture/sdk"
mkdir -p "$source/rust/product" "$source/build" "$sdk" "$input/fixture/profiles"
cp --parents tests/managed_station_fixture/run_reviews.py tests/managed_station_fixture/audio.c \
	tests/managed_station_fixture/gpio.c \
	rust/peer-support/tests/https-pki.sh "$source"
stage_loopback_sip_fixture "$source"
cp build/rpt-advanced build/librptadv_*.so.* "$source/build/"
cp "$reviewer" "$input/fixture/reviewer"
for package in dependencies/packages/*.deb; do
	dpkg-deb -x "$package" "$sdk"
done
stage_loopback_defaults "$sdk" "$input"
stage_loopback_api "$input"
multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
libdir="/fixture/sdk/usr/lib/$multiarch"

# The peer gets only PTMX and allocates a fresh host-instance slave. The
# controller gets only that slave and no access to the host's other terminals.
create_loopback_container \
	--mount type=bind,source=/dev/pts/ptmx,target=/fixture/ptmx \
	--entrypoint /usr/bin/python3 "$image" -B /sa818_peer.py
peer=$container
container=
docker container cp tests/managed_station_fixture/sa818_peer.py "$peer:/sa818_peer.py"
docker container start "$peer" >/dev/null
attempt=0
while :; do
	pty=$(docker container logs "$peer" | sed -n 's/^SA818_PTY \([0-9][0-9]*\)$/\1/p')
	if [ -n "$pty" ]; then break; fi
	attempt=$((attempt + 1))
	if [ "$attempt" -ge 100 ] || [ "$(docker container inspect --format '{{.State.Running}}' "$peer")" != true ]; then
		printf '%s\n' 'SA818 fixture did not allocate its terminal' >&2
		docker container logs "$peer" >&2
		exit 1
	fi
	sleep 0.1
done
case "$pty" in
	*[!0-9]*) printf '%s\n' 'Invalid SA818 fixture terminal identity' >&2; exit 1 ;;
esac

create_loopback_container \
	--mount "type=bind,source=/dev/pts/$pty,target=/dev/ttyUSB127" \
	--env RUST_TEST_THREADS=1 --env 'LLVM_PROFILE_FILE=/fixture/profiles/sa818-%p-%m.profraw' \
	--env "RPT_ADVANCED_LIBDIR=$workspace/build" --env "LD_LIBRARY_PATH=$workspace/build:$libdir" \
	--env "CC=cc -I/fixture/sdk/usr/include -I/fixture/sdk/usr/include/$multiarch" \
	--entrypoint /bin/sh "$image" -euc "
		test -c /dev/ttyUSB127
		stty -F /dev/ttyUSB127 raw -echo
		mkdir -p /dev/serial/by-id /dev/serial/by-path
		ln -s ../../ttyUSB127 /dev/serial/by-id/rptadv-test-sa818
		ln -s ../../ttyUSB127 /dev/serial/by-path/rptadv-test-sa818
		export RPTADV_TEST_SERIAL_DEVICE=/dev/serial/by-id/rptadv-test-sa818
		exec /fixture/api-entrypoint /usr/bin/python3 -B \"\$1\" \"\$2\" --reviewer-binary /fixture/reviewer --isolated-sa818
	" fixture "$workspace/tests/managed_station_fixture/run_reviews.py" "$workspace/build/rpt-advanced"

sha256sum "$reviewer" build/rpt-advanced build/librptadv_product.so.3
printf 'Running managed SA818 coverage in %s\n' "$image"
docker container cp "$input/." "$container:/"
status=0
docker container start --attach "$container" || status=$?
# Docker needs the peer's PTY bind source while archiving the stopped reviewer.
docker container cp "$container:/fixture/profiles" "$work/profiles" || status=$?
docker container stop --time 3 "$peer" >/dev/null || status=$?
docker container logs "$peer"
test "$(docker container wait "$peer")" -eq 0 || status=1

set -- "$work/profiles/standalone-managed-commissioning-serial-"*.profraw
for profile do
	test -s "$profile"
done
product_id=$(readelf -n build/librptadv_product.so.3 | awk '/Build ID:/ {print $3; exit}')
test -n "$product_id"
llvm_profdata=$(rustc --print target-libdir)/../bin/llvm-profdata
"$llvm_profdata" merge -sparse "$@" -o "$work/sa818.profdata"
"$llvm_profdata" show --binary-ids "$work/sa818.profdata" | grep -Fxq "$product_id"
cp "$@" "$profile_dir/"
exit "$status"
