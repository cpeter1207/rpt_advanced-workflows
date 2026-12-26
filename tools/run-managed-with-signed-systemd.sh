#!/bin/bash
# Only the isolated sibling receives the selected controller's inside script.
set -euo pipefail
umask 022
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
echo MANAGED_STAGE_BOOT
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd && $(ls -A /sys/class/net) == lo ]]
mapfile -t config </fixture/managed-config
[[ ${#config[@]} == 4 ]]
arch=${config[0]}
mode=${config[1]}
workspace=${config[2]}
export RPTADV_TEST_PARENT_NETNS=${config[3]}
[[ $arch == "$(dpkg --print-architecture)" ]]
case "$arch:$mode" in arm64:native|amd64:native|amd64:coverage) ;; *) exit 2 ;; esac
[[ $(readlink /proc/self/ns/net) != "$RPTADV_TEST_PARENT_NETNS" ]]
[[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]]
[[ ! -e /dev/kvm && ! -e /dev/snd && ! -e /dev/vda && ! -e /usr/bin/rpt-advanced ]]
[[ -z ${LD_LIBRARY_PATH:-} && -z ${LD_PRELOAD:-} ]]
cd /
sha256sum --strict --quiet -c /fixture/compiled.sha256
echo MANAGED_STAGE_PREREQUISITES
# The private IAX exchange uses only the quality image's loopback PBX.
multiarch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
test -x /usr/sbin/asterisk
for module in chan_iax2 pbx_config codec_ulaw app_echo res_clioriginate app_senddtmf app_playback format_pcm; do
    test -s "/usr/lib/$multiarch/asterisk/modules/$module.so"
done
for header in rptadv_portaudio_alsa_adapter rptadv_gpio_adapter; do
    test -r "/fixture/sdk/usr/include/$header/$header.h" ||
        test -r "/fixture/sdk/usr/include/$multiarch/$header/$header.h"
done
for cohort in managed-signed managed-media managed-sdk-compat; do
    (cd "/fixture/$cohort" && sha256sum --strict --quiet -c SHA256SUMS)
done
systemctl start dbus.service
test -S /run/dbus/system_bus_socket
systemctl is-active --quiet dbus.service
# Align stale development package pins in the disposable sibling, without
# changing the original controller's mandatory 34-archive transaction.
echo MANAGED_STAGE_SDK_COMPAT
compat=(/fixture/managed-sdk-compat/*.deb)
archives=(/fixture/managed-signed/*.deb /fixture/managed-media/*.deb)
[[ ${#compat[@]} == 2 && ${#archives[@]} == 34 ]]
codec=$(dpkg-deb -f /fixture/managed-sdk-compat/librptadv-codec-dev_*.deb Version)
iax=$(dpkg-deb -f /fixture/managed-sdk-compat/librptadv-iax2-client-dev_*.deb Version)
if [[ $(dpkg-query -W -f='${db:Status-Abbrev} ${Version}' librptadv-codec-dev 2>/dev/null || :) != "ii  $codec" ||
      $(dpkg-query -W -f='${db:Status-Abbrev} ${Version}' librptadv-iax2-client-dev 2>/dev/null || :) != "ii  $iax" ]]; then
    dpkg -i "${archives[@]}" "${compat[@]}"
    [[ -z $(dpkg --audit) ]]
    apt-get check
fi
cd "$workspace"
echo MANAGED_STAGE_REVIEW
exec /bin/bash tests/run_signed_managed_fixture_inside.sh "$arch" "$mode" "$workspace" \
    /fixture/reviewer /fixture/rpt-advanced-cli /fixture/managed-signed /fixture/profiles
