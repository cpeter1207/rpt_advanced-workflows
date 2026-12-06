#!/bin/sh
## @file
## @brief Replay the exact instrumented TURN test in a loopback-only sibling.
set -eu

if [ "$#" -ne 2 ]; then
	printf '%s\n' "usage: $0 TURN_FIXTURE_PY WEBRTC_RELAY_TEST" >&2
	exit 2
fi
profile_dir=$(dirname "${LLVM_PROFILE_FILE:?expected the canonical coverage environment}")
# shellcheck source=tools/loopback-quality-container.sh
. "$(dirname "$0")/loopback-quality-container.sh"
prepare_loopback_container webrtc-relay

multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
create_loopback_container \
	--env RUST_TEST_THREADS=1 --env 'LLVM_PROFILE_FILE=/fixture/profiles/webrtc-relay-%p.profraw' \
	--env RPTADV_TURN_COVERAGE_DIRECTORY=/fixture/profiles \
	--env "LD_LIBRARY_PATH=/fixture/runtime/usr/lib/$multiarch:/fixture/runtime/lib/$multiarch" \
	--env 'PATH=/fixture/runtime/usr/sbin:/fixture/runtime/usr/bin:/usr/sbin:/usr/bin:/sbin:/bin' \
	--entrypoint /usr/bin/python3 "$image" \
	/fixture/run-webrtc-turn.py --inside /fixture/runtime/usr/bin/turnserver /fixture/webrtc_relay

# Resolve signed Debian packages against the untouched sibling image and extract
# their files without installing coturn or running package services.
mkdir -p "$work/debs" "$work/input/runtime" "$work/input/profiles"
chmod 0711 "$work"
docker container cp "$container:/var/lib/dpkg/status" "$work/status"
apt-get -y --download-only --no-install-recommends --reinstall \
	-o APT::Get::AllowUnauthenticated=false \
	-o "Dir::State::status=$work/status" -o "Dir::Cache::archives=$work/debs" \
	install coturn iproute2
for package in "$work/debs/"*.deb; do
	dpkg-deb -x "$package" "$work/input/runtime"
done
cp "$1" "$work/input/run-webrtc-turn.py"
cp "$2" "$work/input/webrtc_relay"
sha256sum "$1" "$2"
printf 'Running TURN coverage in %s\n' "$image"
docker container cp "$work/input" "$container:/fixture"
docker container start --attach "$container"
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
