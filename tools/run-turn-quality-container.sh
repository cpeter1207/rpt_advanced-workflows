#!/bin/sh
## @file
## @brief Replay the exact instrumented TURN test in a loopback-only sibling.
set -eu

if [ "$#" -ne 2 ]; then
	printf '%s\n' "usage: $0 TURN_FIXTURE_PY WEBRTC_RELAY_TEST" >&2
	exit 2
fi
profile_dir=$(dirname "${LLVM_PROFILE_FILE:?expected the canonical coverage environment}")
job=${RPTADV_TURN_JOB_CONTAINER:?expected the coverage job container}
image=$(docker container inspect --format '{{.Image}}' "$job")
scope="org.rptadvanced.test.scope=webrtc-relay-$job"
work=$(mktemp -d)
container=
cleanup()
{
	if [ -n "$container" ]; then
		docker container rm --force --volumes "$container" >/dev/null || true
	fi
	rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

stale=$(docker container ls --all --quiet --filter 'label=rpt_advanced.test=true' \
	--filter 'label=org.rptadvanced.test.project=rpt_advanced' --filter "label=$scope" \
	--filter 'status=exited' --filter 'status=dead')
if [ -n "$stale" ]; then
	while IFS= read -r previous; do
		[ -n "$previous" ] || continue
		docker container rm --volumes "$previous" >/dev/null 2>&1 || true
	done <<EOF
$stale
EOF
fi

multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
container=$(docker container create --pull never --network none \
	--label rpt_advanced.test=true --label org.rptadvanced.test.project=rpt_advanced \
	--label "$scope" \
	--env RUST_TEST_THREADS=1 --env LLVM_PROFILE_FILE=/fixture/webrtc-relay.profraw \
	--env "LD_LIBRARY_PATH=/fixture/runtime/usr/lib/$multiarch:/fixture/runtime/lib/$multiarch" \
	--env 'PATH=/fixture/runtime/usr/sbin:/fixture/runtime/usr/bin:/usr/sbin:/usr/bin:/sbin:/bin' \
	--entrypoint /usr/bin/python3 "$image" \
	/fixture/run-webrtc-turn.py --inside /fixture/runtime/usr/bin/turnserver /fixture/webrtc_relay)

# Resolve signed Debian packages against the untouched sibling image and extract
# their files without installing coturn or running package services.
mkdir -p "$work/debs" "$work/input/runtime"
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
docker container cp "$container:/fixture/webrtc-relay.profraw" "$profile_dir/webrtc-relay.profraw"
test -s "$profile_dir/webrtc-relay.profraw"
