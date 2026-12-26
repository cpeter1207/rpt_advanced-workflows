#!/bin/sh
## @file
## @brief Replay the exact instrumented TURN test in a loopback-only sibling.
set -eu

if [ "$#" -ne 2 ] && [ "$#" -ne 3 ]; then
	printf '%s\n' "usage: $0 TURN_FIXTURE_PY WEBRTC_RELAY_TEST [PRODUCT_REVIEWER]" >&2
	exit 2
fi
fixture=$1
relay_test=$2
reviewer=${3-}
profile_dir=$(dirname "${LLVM_PROFILE_FILE:?expected the canonical coverage environment}")
# shellcheck source=tools/loopback-quality-container.sh
. "$(dirname "$0")/loopback-quality-container.sh"
prepare_loopback_container webrtc-relay

input="$work/input"
multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
runtime_lib="/fixture/runtime/usr/lib/$multiarch:/fixture/runtime/lib/$multiarch"
runtime_path='/fixture/runtime/usr/sbin:/fixture/runtime/usr/bin:/usr/sbin:/usr/bin:/sbin:/bin'
set -- /fixture/run-webrtc-turn.py --inside /fixture/runtime/usr/bin/turnserver /fixture/webrtc_relay
systemd_worker=false
if [ -n "$reviewer" ]; then
	workspace=$(pwd -P)
	test -f debian/control
	source="$input$workspace"
	sdk="$input/fixture/sdk"
	mkdir -p "$source/rust/product" "$source/build" "$sdk"
	# Match precisely the source and library paths embedded in the native build.
	cp --parents tests/managed_station_fixture/run_reviews.py tests/managed_station_fixture/audio.c \
		tests/managed_station_fixture/gpio.c \
		rust/peer-support/tests/https-pki.sh "$source"
	stage_loopback_sip_fixture "$source"
	cp build/rpt-advanced build/librptadv_*.so.* "$source/build/"
	cp "$reviewer" "$input/fixture/product-reviewer"
	for package in dependencies/packages/*.deb; do
		dpkg-deb -x "$package" "$sdk"
	done
	stage_loopback_defaults "$sdk" "$input"
	stage_loopback_api "$input"
	runtime_lib="$workspace/build:/fixture/sdk/usr/lib/$multiarch:$runtime_lib"
	if grep -q '^[[:space:]]*rpt-advanced-webrtc-gateway (' debian/control; then
		# Dependency and genuine PID 1 are mandatory for the external-worker cutover.
		systemd_worker=true
		project=dependencies/packages/webrtc-fixture
		(cd "$project" && sha256sum --strict -c SHA256SUMS)
		install -d "$input/fixture/webrtc-signed"
		cp "$project/"*.deb "$input/fixture/webrtc-signed/"
		stage_loopback_systemd "$input" dependencies/packages/phone-systemd
		install -Dm644 "$(dirname "$0")/run-turn-with-signed-systemd.py" "$input/fixture/turn-systemd.py"
		printf '%s\n' "$workspace" "$runtime_lib" "$runtime_path" "$multiarch" >"$input/fixture/turn-config"
		cat >"$input/fixture/run" <<'RUN'
#!/bin/bash
set -euo pipefail
test "$(cat /proc/1/comm)" = systemd
test "$(ls /sys/class/net)" = lo
dpkg -i /fixture/webrtc-signed/*.deb
for package in rpt-advanced-webrtc-gateway librptadv-gateway-pcm1 librptadv-jitter-adapter1 librptadv-codec-opus1; do
    test "$(dpkg-query -W -f='${db:Status-Abbrev}' "$package")" = 'ii '
    test -z "$(dpkg --verify "$package")"
done
mapfile -t config </fixture/turn-config
test "${#config[@]}" = 4
workspace=${config[0]}
# Only the test parent gets the fixture SDK paths: boot/PID1 and the signed
# socket worker retain the normal Debian library search paths.
export LD_LIBRARY_PATH="${config[1]}" PATH="${config[2]}"
export CC="cc -I/fixture/sdk/usr/include -I/fixture/sdk/usr/include/${config[3]}"
export RPT_ADVANCED_LIBDIR="$workspace/build"
export RUST_TEST_THREADS=1
export LLVM_PROFILE_FILE=/fixture/profiles/webrtc-relay-%p.profraw
export RPTADV_TURN_COVERAGE_DIRECTORY=/fixture/profiles
cd "$workspace"
/fixture/api-entrypoint /usr/bin/python3 -B /fixture/turn-systemd.py /fixture/run-webrtc-turn.py \
    /fixture/runtime/usr/bin/turnserver /fixture/webrtc_relay /fixture/product-reviewer \
    "$workspace/build/rpt-advanced" "$workspace/tests/managed_station_fixture/run_reviews.py"
RUN
	else
		set -- "$@" /fixture/product-reviewer "$workspace/build/rpt-advanced" \
			"$workspace/tests/managed_station_fixture/run_reviews.py"
		set -- --env "RPT_ADVANCED_LIBDIR=$workspace/build" \
			--env "CC=cc -I/fixture/sdk/usr/include -I/fixture/sdk/usr/include/$multiarch" \
			--entrypoint /fixture/api-entrypoint "$image" /usr/bin/python3 "$@"
	fi
else
	set -- --entrypoint /usr/bin/python3 "$image" "$@"
fi
if [ "$systemd_worker" = true ]; then
	create_loopback_systemd_container signed-turn
else
	create_loopback_container \
		--env RUST_TEST_THREADS=1 --env 'LLVM_PROFILE_FILE=/fixture/profiles/webrtc-relay-%p.profraw' \
		--env RPTADV_TURN_COVERAGE_DIRECTORY=/fixture/profiles \
		--env "LD_LIBRARY_PATH=$runtime_lib" --env "PATH=$runtime_path" \
		"$@"
fi

# Resolve signed Debian packages against the untouched sibling image and extract
# their files without installing coturn or running package services.
mkdir -p "$work/debs" "$work/input/fixture/runtime" "$work/input/fixture/profiles"
chmod 0711 "$work"
docker container cp "$container:/var/lib/dpkg/status" "$work/status"
apt-get -y --download-only --no-install-recommends --reinstall \
	-o APT::Get::AllowUnauthenticated=false \
	-o "Dir::State::status=$work/status" -o "Dir::Cache::archives=$work/debs" \
	install coturn iproute2
for package in "$work/debs/"*.deb; do
	dpkg-deb -x "$package" "$work/input/fixture/runtime"
done
cp "$fixture" "$work/input/fixture/run-webrtc-turn.py"
cp "$relay_test" "$work/input/fixture/webrtc_relay"
sha256sum "$fixture" "$relay_test"
printf 'Running TURN coverage in %s\n' "$image"
docker container cp "$work/input/." "$container:/"
if [ "$systemd_worker" = true ]; then
	run_loopback_systemd_container 300 "$work/guest.log" || status=$?
else
	timeout 300 docker container start --attach "$container" > "$work/guest.log" 2>&1 || status=$?
fi
cat "$work/guest.log"
[ "${status:-0}" -eq 0 ]
if [ "$systemd_worker" = true ]; then
	grep -Fq PRODUCT_REAL_SIGNED_WEBRTC_COTURN_PASS "$work/guest.log"
fi
docker container cp "$container:/fixture/profiles" "$work/profiles"
udp_profile="$work/profiles/webrtc-relay-udp.profraw"
tcp_profile="$work/profiles/webrtc-relay-tcp.profraw"
if [ -e "$udp_profile" ] || [ -e "$tcp_profile" ]; then
	test -s "$udp_profile"
	test -s "$tcp_profile"
fi
set -- "$work/profiles/webrtc-relay-"*.profraw
for profile do
	test -s "$profile"
done
cp "$@" "$profile_dir/"
if [ -n "$reviewer" ]; then
	set -- "$work/profiles/product/standalone-managed-webrtc-receive-only-product-turn-"*.profraw
	for profile do
		test -s "$profile"
	done
	# Require the coverage object from the attached foreground, not just reviewer profiles.
	product_id=$(readelf -n "$workspace/build/librptadv_product.so.3" | awk '/Build ID:/ {print $3; exit}')
	test -n "$product_id"
	llvm_profdata=$(rustc --print target-libdir)/../bin/llvm-profdata
	"$llvm_profdata" merge -sparse "$@" -o "$work/product-turn.profdata"
	"$llvm_profdata" show --binary-ids "$work/product-turn.profdata" | grep -Fxq "$product_id"
	cp "$@" "$profile_dir/"
fi
