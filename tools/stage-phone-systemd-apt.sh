#!/bin/sh
# Populate only the offline fixture's Debian systemd prerequisites.
set -eu
directory=${1:?directory for exact signed Debian packages}
shift
mkdir -p "$directory/partial"
# The shared invocation already includes libgsm1. EchoLink also needs Speex
# for its codec and SpeexDSP for the signed jitter adapter.
if [ -f "$directory/../echo-fixture/SHA256SUMS" ]; then
    set -- "$@" libspeex1 libspeexdsp1
fi
# The quality image's apt configuration uses Debian's signed archive keyring.
# Fail on unsigned input, and never start any services in the CI job container.
apt-get -o "Dir::Cache::archives=$directory" -o APT::Get::AllowUnauthenticated=false \
    --download-only --reinstall -y --no-install-recommends install \
    systemd libsystemd-shared libapparmor1 adduser iproute2 "$@"
cd "$directory"
sha256sum ./*.deb >SHA256SUMS
