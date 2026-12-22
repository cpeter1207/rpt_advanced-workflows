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
systemd_worker=false
floor=$(python3 -B "$(dirname "$0")/../.github/actions/install-shared-dependencies/api-fixture-floor.py" debian/control --echo)
if [ -n "$floor" ]; then
	systemd_worker=true
	test "$(dpkg --print-architecture)" = amd64
	reviewer=${RPTADV_COVERAGE_REVIEWER:?expected the pinned coverage reviewer}
	test -x "$reviewer"
else
	reviewer=$(python3 -B - "$1" <<'PY'
import sys

sys.path.insert(0, 'tests/managed_station_fixture')
from run_reviews import cargo_reviewer

print(cargo_reviewer(sys.argv[1], release=True))
PY
	)
fi
input="$work/input"
source="$input$workspace"
sdk="$input/fixture/sdk"
mkdir -p "$source/rust/product" "$source/build" "$sdk" "$input/fixture/profiles"
# Preserve compile-time source and adapter paths without copying the checkout.
cp --parents tests/managed_station_fixture/run_reviews.py tests/managed_station_fixture/audio.c \
	tests/managed_station_fixture/gpio.c tests/managed_direct_echo.py tests/echolink_fixture.py \
	rust/peer-support/tests/https-pki.sh "$source"
stage_loopback_sip_fixture "$source"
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
if [ "$systemd_worker" = true ]; then
	cp --parents tests/echo_worker_witness.py rust/product/src/management/factory_defaults.fixture.json "$source"
	# Install only the signed gateway closure, separate from the reviewer's SDK.
	project=dependencies/packages/echo-fixture
	(cd "$project" && sha256sum --strict -c SHA256SUMS)
	install -d "$input/fixture/echo-signed"
	for package in rpt-advanced-echolink-gateway librptadvecholink1 librptadv-gateway-pcm1 \
		librptadv-codec-gsm1 librptadv-codec-speex1 librptadv-jitter-adapter1 \
		librptadv-control-standalone-adapter1
	do
		set -- "$project/${package}_"*_amd64.deb
		test "$#" = 1
		test -f "$1"
		test ! -L "$1"
		test "$(dpkg-deb -f "$1" Package)" = "$package"
		test "$(dpkg-deb -f "$1" Architecture)" = amd64
		cp "$1" "$input/fixture/echo-signed/"
	done
	cp "$project/SHA256SUMS" "$input/fixture/echo-signed/"
	(cd "$input/fixture/echo-signed" && sha256sum ./*.deb | cmp - SHA256SUMS)
	stage_loopback_systemd "$input" dependencies/packages/phone-systemd
	install -Dm644 "$(dirname "$0")/run-echo-with-signed-systemd.sh" "$input/fixture/run"
	printf '%s\n' "$workspace" "$multiarch" "$parent_netns" >"$input/fixture/echo-config"
	create_loopback_systemd_container standard
else
	create_loopback_container \
		--env RUST_TEST_THREADS=1 --env 'LLVM_PROFILE_FILE=/fixture/profiles/%p-%m.profraw' \
		--env "RPTADV_TEST_PARENT_NETNS=$parent_netns" --env "RPTADV_TEST_ECHO_PROVIDER=$provider" \
		--env "RPT_ADVANCED_LIBDIR=$workspace/build" \
		--env "LD_LIBRARY_PATH=$workspace/build:$libdir" \
		--env "CC=cc -I/fixture/sdk/usr/include -I/fixture/sdk/usr/include/$multiarch" \
		--entrypoint /fixture/api-entrypoint "$image" /usr/bin/python3 \
		-B "$workspace/tests/managed_station_fixture/run_reviews.py" "$workspace/build/rpt-advanced" \
		--reviewer-binary /fixture/reviewer --isolated-echo
fi

sha256sum "$reviewer" build/rpt-advanced build/librptadv_product.so.3 "$input$provider"
printf 'Running managed direct EchoLink coverage in %s\n' "$image"
docker container cp "$input/." "$container:/"
status=0
if [ "$systemd_worker" = true ]; then
	timeout 300 docker container start --attach "$container" >"$work/guest.log" 2>&1 || status=$?
	cat "$work/guest.log"
	test "$status" = 0
	# systemd powers down after either a failed or a successful oneshot.
	grep -Fq PRODUCT_REAL_SIGNED_ECHOLINK_PASS "$work/guest.log"
	docker container cp "$container:/fixture/profiles" "$work/profiles"
	set -- "$work/profiles/standalone-managed-direct-echo-echo-"*.profraw
	for profile do
		test -s "$profile"
		test ! -L "$profile"
	done
	# The inventory run alone can produce profiles. Require the actual foreground.
	product_id=$(readelf -n "$workspace/build/librptadv_product.so.3" | awk '/Build ID:/ {print $3; exit}')
	test -n "$product_id"
	llvm_profdata=$(rustc --print target-libdir)/../bin/llvm-profdata
	"$llvm_profdata" merge -sparse "$@" -o "$work/product-echo.profdata"
	"$llvm_profdata" show --binary-ids "$work/product-echo.profdata" | grep -Fxq "$product_id"
	cp "$@" "$profile_dir/"
	exit 0
fi
docker container start --attach "$container" || status=$?
docker container cp "$container:/fixture/profiles" "$work/profiles"
set -- "$work/profiles/"*.profraw
if [ ! -s "$1" ]; then
	printf '%s\n' 'managed EchoLink review produced no coverage profiles' >&2
	exit 1
fi
cp "$@" "$profile_dir/"
exit "$status"
