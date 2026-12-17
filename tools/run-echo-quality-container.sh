#!/bin/sh
## @file
## @brief Replay the instrumented foreground EchoLink review on loopback.
set -eu

if [ "$#" -ne 1 ]; then
	printf '%s\n' "usage: $0 CARGO" >&2
	exit 2
fi
profile_dir=$(dirname "${LLVM_PROFILE_FILE:?expected the canonical coverage environment}")
# shellcheck source=tools/loopback-quality-container.sh
. "$(dirname "$0")/loopback-quality-container.sh"
prepare_loopback_container managed-direct-echo

workspace=$(pwd -P)
reviewer=$(python3 -B - "$1" <<'PY'
import sys

sys.path.insert(0, 'tests/managed_station_fixture')
from run_reviews import cargo_reviewer

print(cargo_reviewer(sys.argv[1], release=True))
PY
)
input="$work/input"
source="$input$workspace"
sdk="$input/fixture/sdk"
mkdir -p "$source/rust/product" "$source/build" "$sdk" "$input/fixture/profiles"
# Preserve compile-time source and adapter paths without copying the checkout.
cp --parents tests/managed_station_fixture/run_reviews.py tests/managed_station_fixture/audio.c \
	tests/managed_station_fixture/gpio.c tests/managed_direct_echo.py tests/echolink_fixture.py \
	tests/test_sip_registration.py rust/peer-support/tests/https-pki.sh "$source"
cp build/rpt-advanced build/librptadv_*.so.* "$source/build/"
cp "$reviewer" "$input/fixture/reviewer"

# Use only the ABI-matched archives already verified and installed by the job.
for package in dependencies/packages/*.deb; do
	dpkg-deb -x "$package" "$sdk"
done
stage_loopback_defaults "$sdk" "$work/input"
stage_loopback_api "$input"
multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
libdir="/fixture/sdk/usr/lib/$multiarch"
provider="$libdir/librptadv_echolink.so.1"
test -f "$input$provider"
parent_netns=$(readlink /proc/self/ns/net)
create_loopback_container \
	--env RUST_TEST_THREADS=1 --env 'LLVM_PROFILE_FILE=/fixture/profiles/%p-%m.profraw' \
	--env "RPTADV_TEST_PARENT_NETNS=$parent_netns" --env "RPTADV_TEST_ECHO_PROVIDER=$provider" \
	--env "RPT_ADVANCED_LIBDIR=$workspace/build" \
	--env "LD_LIBRARY_PATH=$workspace/build:$libdir" \
	--env "CC=cc -I/fixture/sdk/usr/include -I/fixture/sdk/usr/include/$multiarch" \
	--entrypoint /fixture/api-entrypoint "$image" /usr/bin/python3 \
	-B "$workspace/tests/managed_station_fixture/run_reviews.py" "$workspace/build/rpt-advanced" \
	--reviewer-binary /fixture/reviewer --isolated-echo

sha256sum "$reviewer" build/rpt-advanced build/librptadv_product.so.3 "$input$provider"
printf 'Running managed direct EchoLink coverage in %s\n' "$image"
docker container cp "$input/." "$container:/"
status=0
docker container start --attach "$container" || status=$?
docker container cp "$container:/fixture/profiles" "$work/profiles"
set -- "$work/profiles/"*.profraw
if [ ! -s "$1" ]; then
	printf '%s\n' 'managed EchoLink review produced no coverage profiles' >&2
	exit 1
fi
cp "$@" "$profile_dir/"
exit "$status"
