#!/bin/sh
# Populate only the offline fixture's Debian systemd prerequisites.
set -eu
directory=${1:?directory for exact signed Debian packages}
shift
mkdir -p "$directory/partial"
# The quality image's apt configuration uses Debian's signed archive keyring.
# Fail on unsigned input, and never start any services in the CI job container.
apt-get -o "Dir::Cache::archives=$directory" -o APT::Get::AllowUnauthenticated=false \
    --download-only --reinstall -y --no-install-recommends install \
    systemd libsystemd-shared libapparmor1 adduser iproute2 "$@"
cd "$directory"
sha256sum ./*.deb >SHA256SUMS
