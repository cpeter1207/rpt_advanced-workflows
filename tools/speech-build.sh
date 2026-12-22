#!/bin/sh
# Fixed entrypoint, mounted read-only alongside a separate host-written inbox.
set -eu
test "$(dpkg --print-architecture)" = amd64
test "$(id -u)" -gt 0
test "$(id -g)" -gt 0
test "$(ls -A /sys/class/net)" = lo
test ! -S /run/docker.sock
test ! -S /run/dbus/system_bus_socket
echo "c59f9015342de9c2dcb2decccb3d83218849fe3e4388c723a6528254fd7606f0  /usr/lib/x86_64-linux-gnu/libsystemd.so.0" | sha256sum --strict --quiet -c -
test "$(ls -A /usr/share/rpt-advanced/voices)" = amy-low
export RPTADV_TEST_OFFLINE_PUBLIC_AMY_ONLY=approved
in=/run/speech-inbox
if [ ! -e "$in/return" ]; then
    test -z "$(ls -A "$in")"
    exec make checked-speech-pair
fi
# No cleanup or second build of the checked pair between starts.
out=build/checked-speech/return
test ! -e "$out"
test ! -L "$out"
cp -R "$in/return" "$out"
RPTADV_SPEECH_REQUEST_SHA256=$(cat "$in/request.sha256")
RPTADV_SPEECH_RETURN_SHA256=$(cat "$in/return.sha256")
export RPTADV_SPEECH_REQUEST_SHA256 RPTADV_SPEECH_RETURN_SHA256
make platform-verify QUALITY_IMAGE="$RPTADV_QUALITY_IMAGE"
exec make coverage
