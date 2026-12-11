#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -Eeuo pipefail

# This script must never run on a real controller. The dedicated image smoke
# runner writes the one-time /run marker after connecting to its loopback VM.
[[ $EUID == 0 && ${1:-} == --disposable-qemu && $# == 2 ]]
[[ $(systemd-detect-virt --vm) == qemu && $(hostname -s) == rpt-image-smoke ]]
[[ $(cat /run/rpt-defaults-acceptance) == "disposable-defaults-qa" ]]
repo=$(realpath -- "$2")
[[ "$repo" == /var/tmp/rpt-defaults-qa.* ]]
[[ ! -e /usr/share/rpt-advanced/factory-defaults-v1.json ]]
if dpkg-query -W -f='${db:Status-Status}' rpt-advanced-defaults 2>/dev/null | grep -qx installed; then
    echo 'Expected the old bundled controller in the disposable VM.' >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
chmod 0755 "$work"
command -v jq >/dev/null
store='/var/lib/rpt-advanced/configuration'
test -f "$store/state.json"
# Do not create test stations on a configured appliance clone.
if [[ -d "$store/working/ports" ]] && find "$store/working/ports" -type f -print -quit | grep -q .; then
    echo 'Expected a fresh source image with no port configuration.' >&2
    exit 1
fi

wait_ready() {
    for _ in {1..40}; do
        if systemctl is-active --quiet rpt-advanced.service &&
            rpt-advanced-cli get rpt:health >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    systemctl show rpt-advanced.service -p ActiveState -p SubState -p Result >&2
    return 1
}

wait_revision() {
    local expected=$1
    for _ in {1..35}; do
        if jq -e --arg revision "$expected"             '.desired.revision == $revision and .activation.state == "confirmed"'             "$store/state.json" >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    return 1
}

snapshot() {
    (
        cd "$1"
        find . -type f -print0 | LC_ALL=C sort -z | xargs -0r sha256sum
    )
}

package_version() {
    dpkg-query -W -f='${Version}' "$1"
}

switch_repo() {
    local selected=$repo/$1
    [[ -r "$selected/key.gpg" && -r "$selected/InRelease" ]]
    printf 'deb [signed-by=%s/key.gpg] file:%s ./\n' "$selected" "$selected" > "$work/source.list"
    local lists="$work/lists-$1"
    mkdir "$lists"
    apt_opts=(-o "Dir::Etc::sourcelist=$work/source.list" -o Dir::Etc::sourceparts=-
              -o "Dir::State::lists=$lists" -o APT::Get::AllowUnauthenticated=false)
    apt-get "${apt_opts[@]}" update
}

get_configuration() {
    rpt-advanced-cli get "$1" > "$work/representation.json" 2> "$work/headers"
    etag=$(sed -n 's/^ETag: //p' "$work/headers")
    [[ "$etag" == \"*\" ]]
}

snapshot_rx_audio() {
    local label=$1
    rpt-advanced-cli get "$rx_audio" | jq -eS '.configuration' > "$work/$label-rx-config.json"
    rpt-advanced-cli get "$rx_effective" | jq -eS '.effective' > "$work/$label-rx-effective.json"
}

radio=/api/v1/configuration/site/radio/
rx_audio=/api/v1/configuration/site/rx/audio/
rx_effective=/api/v1/effective/site/rx/audio/
old_controller=$(package_version rpt-advanced)
new_controller=$(cat "$repo/controller-version")
dpkg --compare-versions "$new_controller" gt "$old_controller"
wait_ready
get_configuration "$radio"
jq -e '.configuration.duplex_mode == "half"' "$work/representation.json" >/dev/null
printf '%s\n' '[{"op":"add","path":"/configuration/parrot/enabled","value":true}]' |
    rpt-advanced-cli patch "$radio" --if-match "$etag" - > "$work/edit-response.json"
revision=$(jq -er .desired_revision "$work/edit-response.json")
wait_revision "$revision"
get_configuration "$radio"
jq -e '.configuration.parrot.enabled == true' "$work/representation.json" >/dev/null
get_configuration "$rx_audio"
printf '%s\n' '[{"op":"add","path":"/configuration/input_gain_db","value":3}]' |
    rpt-advanced-cli patch "$rx_audio" --if-match "$etag" - > "$work/rx-edit.json"
revision=$(jq -er .desired_revision "$work/rx-edit.json")
wait_revision "$revision"
snapshot_rx_audio old
jq -e '.input_gain_db == 3' "$work/old-rx-config.json" >/dev/null
snapshot "$store/working" > "$work/old-working"

switch_repo transition
apt-get "${apt_opts[@]}" install -y --no-install-recommends "rpt-advanced=$new_controller"
wait_ready
wait_revision "$revision"
[[ $(package_version rpt-advanced) == "$new_controller" ]]
[[ $(package_version rpt-advanced-defaults) == 1.0.0-1 ]]
dpkg-query -S /usr/share/rpt-advanced/factory-defaults-v1.json | grep -q '^rpt-advanced-defaults:'
snapshot "$store/working" > "$work/migrated-working"
cmp "$work/old-working" "$work/migrated-working"
get_configuration "$radio"
jq -e '.configuration.parrot.enabled == true' "$work/representation.json" >/dev/null
snapshot_rx_audio migrated
cmp "$work/old-rx-config.json" "$work/migrated-rx-config.json"
cmp "$work/old-rx-effective.json" "$work/migrated-rx-effective.json"
echo 'PASS: old bundled controller migrated through signed APT; working settings and both RX Audio views unchanged.'

service_args=(-p InvocationID -p ExecMainStartTimestampMonotonic -p ActiveEnterTimestampMonotonic -p MainPID)
systemctl show rpt-advanced.service "${service_args[@]}" > "$work/service-before"
test -s "$work/service-before"
snapshot "$store" > "$work/store-before"
sha256sum /etc/rpt_advanced/rpt_advanced.service.json > "$work/service-config-before"
switch_repo defaults-update
apt-get "${apt_opts[@]}" install -y --only-upgrade 'rpt-advanced-defaults=1.0.1-1'
[[ $(package_version rpt-advanced-defaults) == 1.0.1-1 ]]
[[ $(package_version rpt-advanced) == "$new_controller" ]]
wait_ready
systemctl show rpt-advanced.service "${service_args[@]}" > "$work/service-after"
cmp "$work/service-before" "$work/service-after"
snapshot "$store" > "$work/store-after"
cmp "$work/store-before" "$work/store-after"
sha256sum -c "$work/service-config-before"
snapshot_rx_audio updated
cmp "$work/migrated-rx-config.json" "$work/updated-rx-config.json"
cmp "$work/migrated-rx-effective.json" "$work/updated-rx-effective.json"
echo 'PASS: defaults upgraded independently; controller version, PID, systemd invocation, active config and both RX Audio views unchanged.'

switch_repo incompatible
# Hold the controller version explicitly: no removal or downgrade is acceptable.
if apt-get "${apt_opts[@]}" --simulate --no-remove install "rpt-advanced=$new_controller" \
    'rpt-advanced-defaults=2.0.0-1' >"$work/incompatible.log" 2>&1; then
    echo 'Incompatible defaults v2 unexpectedly admissible.' >&2
    exit 1
fi
grep -Fq 'rpt-advanced-defaults (< 2~)' "$work/incompatible.log"
[[ $(package_version rpt-advanced-defaults) == 1.0.1-1 ]]
echo 'PASS: Debian dependency solver refuses an incompatible defaults major.'

# Only an explicit reset may change the existing resource. The new preset
# should also take effect immediately when creating a port, without restart.
get_configuration "$radio"
profile=$(jq -er '._links.profile.href' "$work/representation.json")
schema=$(rpt-advanced-cli get "$profile" | jq -er '._links.describedby.href')
rpt-advanced-cli get "$schema" |
    jq -ec '.properties.configuration["x-factory-defaults"] |
      select(.duplex_mode == "full" and .parrot.enabled == false) |
      [{op:"replace",path:"/configuration",value:.}]' |
    rpt-advanced-cli patch "$radio" --if-match "$etag" - > "$work/reset-response.json"
wait_revision "$(jq -er .desired_revision "$work/reset-response.json")"
get_configuration "$radio"
jq -e '.configuration.duplex_mode == "full" and .configuration.parrot.enabled == false' \
    "$work/representation.json" >/dev/null

ports=/api/v1/configuration/ports/
get_configuration "$ports"
printf '%s\n' '{"key":"defaults-qa","configuration":{"name":"Defaults QA","inherit_from":"site","factory_profile":"usb-simplex","callsign":"N0TEST","enabled":false}}' |
    rpt-advanced-cli post "$ports" --if-match "$etag" - > "$work/port.json"
wait_revision "$(jq -er .desired_revision "$work/port.json")"
port=$(jq -er '._links.self.href' "$work/port.json")
[[ "$port" == "$ports"* ]]
rpt-advanced-cli get "${port%/}/tx/signaling/" |
    jq -e '.configuration.ptt.source == "none" and .configuration.ptt.timing.settle_ms == 321' >/dev/null
rpt-advanced-cli get "${port%/}/rx/signaling/" |
    jq -e '.configuration | .squelch.source == "radio_interface_gpio" and
      .squelch.inverted and (.vad.enabled | not) and (.ctcss.enabled | not)' >/dev/null
station=$(rpt-advanced-cli get "${port%/}/telemetry/identifiers/" |
    jq -er '._links.item | select(length == 1) | .[0].href')
rpt-advanced-cli get "$station" |
    jq -e '.key == "station-id" and
      .configuration.content == "{ factory-station-callsign-morse }{ $node-callsign }" and
      .configuration.timing.interval_ms == 300000' >/dev/null
# RX audio is not reset by the APT update or by the separate Radio reset.
get_configuration "$rx_audio"
profile=$(jq -er '._links.profile.href' "$work/representation.json")
schema=$(rpt-advanced-cli get "$profile" | jq -er '._links.describedby.href')
rpt-advanced-cli get "$schema" |
    jq -ec '.properties.configuration["x-factory-defaults"] |
      select(.input_gain_db == 0 and .processing.compressor.defaults.makeup_gain_db == 5) |
      [{op:"replace",path:"/configuration",value:.}]' |
    rpt-advanced-cli patch "$rx_audio" --if-match "$etag" - > "$work/rx-reset.json"
wait_revision "$(jq -er .desired_revision "$work/rx-reset.json")"
snapshot_rx_audio reset
jq -e '.input_gain_db == 0 and (.processing |
      .peak_limiter.enabled and .peak_limiter.ceiling_dbfs == -10.5 and
      .ctcss_filter.mode == "notch" and .compressor.low.threshold_dbfs == -24 and
      .compressor.low.makeup_gain_db == 5)' "$work/reset-rx-effective.json" >/dev/null
echo 'PASS: only explicit site RX Audio reset adopted the new processing values through HAL.'
echo 'PASS: explicit reset and newly authored port use the updated catalog; no transmitter assigned.'
