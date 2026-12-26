#!/bin/sh
# Populate only the offline fixture's Debian systemd prerequisites.
set -eu
directory=${1:?directory for exact signed Debian packages}
shift
mkdir -p "$directory/partial"
# Keep D-Bus and the broader FFmpeg closure private to the ordinary sibling.
if [ "${directory##*/}" = phone-systemd ] && [ -f "$directory/../managed-media/SHA256SUMS" ]; then
    sh "$0" "$directory/../managed-systemd" "$@" \
        dbus dbus-bin dbus-daemon dbus-session-bus-common dbus-system-bus-common libdbus-1-3 \
        libopus0 ffmpeg libavcodec61 libavutil59 libavfilter10 libswresample5
fi
# The shared invocation already includes libgsm1. EchoLink also needs Speex
# for its codec and SpeexDSP for the signed jitter adapter.
if [ -f "$directory/../echo-fixture/SHA256SUMS" ]; then
    set -- "$@" libspeex1 libspeexdsp1
fi
# Only the managed AMD64 fixture needs the additional native supervisor.
if [ "${directory##*/}" = managed-systemd ] && [ "$(dpkg --print-architecture)" = amd64 ]; then
    set -- "$@" systemd-sysv systemd-container libfdisk1
fi
# The quality image's apt configuration uses Debian's signed archive keyring.
# Fail on unsigned input, and never start any services in the CI job container.
# Stage iproute2's RPC runtime pair even if installed in the job; the clean
# sibling may not have either package.
apt-get -o "Dir::Cache::archives=$directory" -o APT::Get::AllowUnauthenticated=false \
    --download-only --reinstall -y --no-install-recommends install \
    systemd libsystemd-shared libapparmor1 adduser iproute2 libtirpc3t64 libtirpc-common "$@"
cd "$directory"
sha256sum ./*.deb >SHA256SUMS
