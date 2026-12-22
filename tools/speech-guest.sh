#!/bin/bash
# Guest only. The trusted launcher supplies a fixed, read-only input USTAR
# and a fresh raw return disk. No guest filesystem is mounted on the host.
set -euo pipefail
export LC_ALL=C
unset LD_LIBRARY_PATH LD_PRELOAD RPTADV_SHERPA_WORKER
umask 022
ulimit -c 0
stage=boot
units=(rpt-advanced.service rpt-advanced-speech.service)
installed=0
finish() {
    local result=$? cleanup=0 unit
    trap - EXIT
    set +e
    if ((installed)); then
        systemctl stop "${units[@]}" || cleanup=1
        for unit in "${units[@]}"; do
            [[ $(systemctl show -p MainPID --value "$unit") == 0 ]] || cleanup=1
        done
        [[ ! -e /run/rpt-speech-matched-client && ! -e /run/rpt-advanced-speech ]] || cleanup=1
    fi
    sync || cleanup=1
    ((result != 0)) || result=$cleanup
    printf 'SP_FINISH stage=%s rc=%d cleanup=%d\n' "$stage" "$result" "$cleanup"
    exit "$result"
}
trap finish EXIT

[[ $EUID == 0 && $PPID == 1 && $(cat /proc/1/comm) == systemd ]]
[[ $(dpkg --print-architecture) == amd64 && $(uname -m) == x86_64 ]]
[[ $(uname -r) == 6.12.117+deb13-amd64 && $(cat /etc/debian_version) == 13.* ]]
[[ $(dpkg-query -W systemd | awk '{print $2}') == 257.13-1~deb13u1 ]]
[[ -S /run/dbus/system_bus_socket && ! -L /run/dbus/system_bus_socket ]]
interfaces=(/sys/class/net/*)
[[ ${#interfaces[@]} == 1 && ${interfaces[0]} == /sys/class/net/lo && ! -e /dev/kvm ]]
kernel_log=$(dmesg)
[[ $kernel_log == *"Hypervisor detected: KVM"* ]] ||
    grep -qw kvm-clock /sys/devices/system/clocksource/clocksource0/available_clocksource
unset kernel_log
read -r -a args < /proc/cmdline
pin=
root=
for arg in "${args[@]}"; do
    case "$arg" in
        root=*) [[ -z $root && $arg == root=/dev/vda ]]; root=$arg ;;
        speech_payload=*) [[ -z $pin && $arg =~ ^speech_payload=([0-9a-f]{64})$ ]]; pin=${BASH_REMATCH[1]} ;;
    esac
done
[[ -n $pin && -n $root && -b /dev/vdb && -b /dev/vdc ]]
[[ $(cat /sys/block/vdb/ro) == 1 && $(cat /sys/block/vdc/ro) == 0 ]]
[[ $(cat /sys/block/vdc/size) == 253908 ]]
cmp -s -n 130000896 /dev/zero /dev/vdc
# A quiet boot can leave terminal control bytes on an unfinished line.
printf '\nSP_KVM_ONLY_OK\n'

stage=payload
base=/opt/trial/rpt-speech-matched
mkdir -m0755 "$base"
tar -xf /dev/vdb -C "$base" --no-same-owner --same-permissions
cd "$base"
printf '%s  payload.sha256\n' "$pin" | sha256sum --strict --quiet -c -
trial=$(sed -n 's/^readonly profile_case=//p' supervisor.sh)
inputs=(supervisor.sh profiles.sh "${units[@]}" nonce client.gz companion.gz file.gz
        objects.tsv providers.sha256 file.sha256)
case "$trial" in
    amy) passed=MATCHED_FIXED_SPEECH_PID1_LIFECYCLE_PASS ;;
    absent) passed=SPEECH_POSITIVE_CACHE_ONLY_PID1_PASS ;;
    memory)
        passed=SPEECH_MEMORY_INTERRUPT_RECOVERY_PASS
        inputs+=(deps.list dep-04.deb)
        printf 'dep-04.deb\n' | cmp -s - deps.list
        ;;
    *) exit 1 ;;
esac
shopt -s dotglob
files=(*)
((${#files[@]} == ${#inputs[@]} + 1))
for file in "${inputs[@]}" payload.sha256; do
    [[ -f $file && ! -L $file && -s $file && $(stat -c %u:%g:%h "$file") == 0:0:1 ]]
    [[ $(stat -c %a "$file") == 444 ]]
done
sha256sum "${inputs[@]}" | sort | cmp -s - <(sort payload.sha256)
nonce=$(cat nonce)
[[ $nonce =~ ^[0-9a-f]{32}$ && $nonce != 00000000000000000000000000000000 ]]
printf '%s\n' "$nonce" | cmp -s - nonce
printf 'PAIRED_NONCE_BEGIN %s\n' "$nonce"

stage=providers
native=/usr/lib/x86_64-linux-gnu
lib=$native/rpt_advanced
# The launcher matches the fourth line (worker lock) to the checked checkout.
sha256sum "$native/librptadvmedia.so.1" "$lib/librptadv_speech_adapter.so.2" \
    "$native/libsystemd.so.0" | cmp -s - <(head -n3 providers.sha256)
[[ ! -e $lib/librptadvmedia.so.1 && ! -L $lib/librptadvmedia.so.1 ]]
for role in client companion file; do
    target=$role
    if [[ $role == file ]]; then target=file.so; fi
    gzip -cd "$role.gz" | head -c 536870913 > "$target"
    [[ -s $target && $(stat -c %s "$target") -le 536870912 ]]
    if [[ $role == file ]]; then
        sha256sum file.so | cmp -s - file.sha256
        install -m0644 file.so "$lib/librptadv_file_adapter.so.2"
        cmp -s file.so "$lib/librptadv_file_adapter.so.2"
    else
        awk -F '\t' -v who="$role" '$1==who {n++; print $3"  "who} END {exit n!=1}' objects.tsv |
            sha256sum --strict --quiet -c -
        chmod 0555 "$role"
    fi
done
for role in client companion; do
    resolved=$(/lib64/ld-linux-x86-64.so.2 --list "$base/$role")
    [[ $resolved != *'not found'* ]]
    chosen=$(awk '$1=="libsystemd.so.0" && $2=="=>" {print $3}' <<< "$resolved")
    [[ $chosen -ef $native/libsystemd.so.0 && $chosen -ef $native/libsystemd.so.0.40.0 ]]
done
for soname in librptadvmedia.so.1 librptadv_file_adapter.so.2 librptadv_speech_adapter.so.2; do
    chosen=$(awk -v name="$soname" '$1==name && $2=="=>" {print $3}' <<< "$resolved")
    expected=$lib/$soname
    if [[ $soname == librptadvmedia.so.1 ]]; then expected=$native/$soname; fi
    [[ -n $chosen && $chosen -ef $expected ]]
    printf 'SP_RESOLVED %s\n' "$soname"
done

stage=units
for unit in "${units[@]}"; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]]
    install -m0444 "$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
for unit in "${units[@]}"; do
    [[ $(systemctl show -p FragmentPath --value "$unit") == "/etc/systemd/system/$unit" ]]
    [[ -z $(systemctl show -p DropInPaths --value "$unit") ]]
done
installed=1

stage=paired
log=/run/speech-supervisor.log
install -m0600 /dev/null "$log"
/bin/bash "$base/supervisor.sh" > "$log"
archive=/speech-profiles.tar
[[ -f $archive && ! -L $archive && $(stat -c %u:%g:%a:%h "$archive") == 0:0:600:1 ]]
size=$(stat -c %s "$archive")
((size > 0 && size < 130000000))
digest=$(sha256sum "$archive" | cut -d' ' -f1)
# Forward the supervisor's actual milestones in order. The collector also
# checks each PID, invocation, outcome and receipt against the returned USTAR.
receipt="SP_PROFILE_ARCHIVE $trial $nonce $digest"
printf '%s\n' "$receipt" "$passed" | cmp -s - <(tail -n2 "$log")
row="SP_PROFILE_ROLE $trial (client|companion) [12] [1-9][0-9]{0,8} [0-9a-f]{32} (clean|killed) [0-9a-f]{64}"
grep -Ex "$row|$receipt|$passed" "$log"

stage="return"
printf '%s\n' "$size" | dd of=/dev/vdc bs=512 conv=sync,notrunc status=none
dd if="$archive" of=/dev/vdc bs=512 seek=1 conv=notrunc,fsync status=none
printf 'PAIRED_NONCE_TERMINAL %s\n' "$nonce"
stage=complete
