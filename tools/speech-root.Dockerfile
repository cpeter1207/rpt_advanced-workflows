# BuildKit receives only this file and the trusted guest script and unit.
FROM ghcr.io/cpeter1207/rpt-advanced-quality-debian13@sha256:c3800ed0094d0d01284b70481d3189a76044042b2900594115db2e2a41f2d0fa AS certs

FROM debian:13.8-slim@sha256:110eb7328fd5fe79e6ffe98b9049db1d444f645f6978f5b3575aefdf998d4dea AS os
COPY --from=certs /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
# Frozen Debian 13.8 package tables from the 2026-12-15 15:10 UTC cohort.
# The dated security snapshot expires. Require both Debian signatures
# and the recorded content digests before permitting any package installation.
RUN <<'INDEX'
#!/bin/bash
set -euo pipefail
rm -f /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources
key=/usr/share/keyrings/debian-archive-keyring.gpg
archive=https://snapshot.debian.org/archive
cat > /etc/apt/sources.list <<EOF
deb [signed-by=$key] $archive/debian/20261215T151000Z/ trixie main
deb [signed-by=$key check-valid-until=no] $archive/debian-security/20261215T151000Z/ trixie-security main
EOF
# The slim stage does not install the openssl package's default CA links.
cat >/etc/apt/apt.conf.d/99guest <<'CONF'
Acquire::Retries "3";
Acquire::https::CAInfo "/etc/ssl/certs/ca-certificates.crt";
CONF
apt-get -o Acquire::GzipIndexes=false update --error-on=any
cd /var/lib/apt/lists
sha256sum *_dists_trixie_main_binary-amd64_Packages | cut -d' ' -f1 |
    grep -Fx 2efd6103f013081f8118f4c9f228739bc97bff2e4e1de496f80458c7e72a24ac
sha256sum *_dists_trixie-security_main_binary-amd64_Packages | cut -d' ' -f1 |
    grep -Fx 35776ad4ffb9e37cce8412e00d4aad5ccdd2d42669c9042932e7e5c55dad4404
INDEX

FROM os AS providers
RUN apt-get install -y --no-install-recommends --no-remove gpg curl ca-certificates
RUN <<'APT'
#!/bin/bash
set -euo pipefail
[[ $(dpkg --print-architecture) == amd64 ]]
mkdir -p /signed/lists
cd /signed
repo=https://cpeter1207.github.io/USBRadioPlus
curl -fsSL --retry 3 "$repo/usbradioplus-archive-keyring.gpg" -o key.gpg
identity=$(gpg --batch --show-keys --with-colons key.gpg |
    awk -F: '$1=="pub" {p=1} $1=="fpr" && p {print $10; p=0}')
[[ $identity == A0D5A79E0F5C45E9E63679950951502BAC795E55 ]]
echo "deb [signed-by=/signed/key.gpg] $repo trixie main" > packages.list
opts=(-o Dir::Etc::sourcelist=/signed/packages.list -o Dir::Etc::sourceparts=-
      -o Dir::State::lists=/signed/lists -o Acquire::Retries=3)
apt-get "${opts[@]}" update --error-on=any
# Independently trusted AMD64 runtime subset of media-packages.tsv.
while read -r pkg version sha; do
    apt-get "${opts[@]}" download "$pkg:amd64=$version"
    files=("$pkg"_*_amd64.deb)
    [[ ${#files[@]} == 1 ]]
    printf '%s  %s\n' "$sha" "${files[0]}" | sha256sum -c -
    [[ $(dpkg-deb -f "${files[0]}" Package) == "$pkg" ]]
    [[ $(dpkg-deb -f "${files[0]}" Version) == "$version" ]]
    [[ $(dpkg-deb -f "${files[0]}" Architecture) == amd64 ]]
    mv "${files[0]}" "$pkg.deb"
done <<'PINS'
librate-adjusting-pcm-ring3 3.0.0~alpha7-1 ba278f80f3e37d04acb552cddd500920afba107a4105eddbc152b0983d9bb918
librptadv-file-adapter2 0.1.0~alpha36-1 e128c182ddec29745a18b365c19322fcd7dc3d08607ff8f6d154bf6bd8fc2a3e
librptadv-samplerate-adapter2 0.2.0~alpha4-1 9b6169c25bf400c7aee91a9f6bfab36a93702aa0acddc9469c0abdb4519b9f61
librptadv-speech-adapter2 0.1.0~alpha36-1 0b07727ee3ae4aa4a119cac2bec46cd68762378d095d8a0166e1e807f99af800
librptadvmedia1 0.1.0~alpha3-1 7f86a02114b1e35be7b25bd561cb74140b2078836d6d50824f867f19bc4cd7c1
PINS
APT

FROM os AS guest
RUN --mount=from=providers,source=/signed,target=/signed <<'ROOT'
#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
v=257.13-1~deb13u1
apt-get install -y --no-install-recommends --no-remove \
    systemd="$v" systemd-sysv="$v" libsystemd0="$v" udev="$v" kmod \
    dbus=1.16.6-0+deb13u1 procps util-linux passwd \
    ffmpeg=7:7.1.6-0+deb13u1 libopus0=1.5.2-2 libsamplerate0 libspeexdsp1 libgomp1 /signed/*.deb
apt-get check
test -z "$(dpkg --audit)"
useradd -r -U -M -d /nonexistent -s /usr/sbin/nologin rpt-advanced
test "$(id -u rpt-advanced)" -gt 0
test -x /sbin/init
test -x /usr/lib/systemd/systemd-udevd
test -x /usr/sbin/runuser
test -f /usr/lib/systemd/system/dbus.service
test -x /usr/lib/x86_64-linux-gnu/rpt_advanced/sherpa/sherpa-speech
cd /usr/share/rpt-advanced/voices/amy-low
sha256sum -c - <<'HASH'
c59f9015342de9c2dcb2decccb3d83218849fe3e4388c723a6528254fd7606f0  /usr/lib/x86_64-linux-gnu/libsystemd.so.0.40.0
8275b02c37c4ce6483b26a91704807e6de0c3f0bf8068e5d3b3598ab0da4253e  amy-low.sherpa.onnx
2250a9a605b8dc35a116717fadc5056695dd809e34a15d02f72a0f52d53d3ebb  amy-low.sherpa.onnx.json
42d1a69ed2b91a51928a711aa228ed9f3dc021c6d359a3e9c4f37eb1d20f80bd  tokens.txt
HASH
rm -rf /var/lib/apt/lists/* /var/lib/dbus/machine-id
rm -f /etc/apt/sources.list /usr/sbin/policy-rc.d
install -d -m0755 /dev /proc /run /sys
: > /etc/machine-id
install -d -m0755 /opt/trial
ROOT
COPY --chown=0:0 --chmod=0755 speech-guest.sh /opt/trial/
COPY --chown=0:0 --chmod=0644 speech-guest.service /etc/systemd/system/

FROM os AS disk
RUN <<'KERNEL'
#!/bin/bash
set -euo pipefail
apt-get install -y --no-install-recommends --no-remove kmod cpio xz-utils e2fsprogs
k=6.12.117+deb13-amd64
mkdir /boot-files /drivers /debs
cd /debs
apt-get download linux-image-$k=6.12.117-1 busybox-static=1:1.37.0-6+b9
printf '%s  %s\n' ca712d36790184f6ac125ce2b20ea4e2202ae6bb7817b7de268f1f0115ccda73 linux-image*.deb \
    598a3fd92bdafc34cd81196b2952ad36e910e47a4ecf162f8ce5e8e262598e53 busybox*.deb | sha256sum -c -
for deb in *.deb; do dpkg-deb -x "$deb" /drivers; done
cp "/drivers/boot/vmlinuz-$k" /boot-files/vmlinuz
echo '14159c607ad9762133db41e479dafecde1d6a5fe715a8d65d292a3262e4b6bed  /boot-files/vmlinuz' | sha256sum -c -
mkdir -p /initrd/{bin,dev,sys,proc,run,newroot,modules}
cd /initrd
install -m0755 /drivers/usr/bin/busybox bin/busybox
ln -s busybox bin/sh
# Exact boot dependencies of the pinned kernel in load order.
for mod in virtio_blk virtio-rng crc32c_generic jbd2 mbcache crc16 ext4; do
    mapfile -t paths < <(find "/drivers/usr/lib/modules/$k" -name "$mod.ko.xz")
    [[ ${#paths[@]} == 1 ]]
    xz -dc "${paths[0]}" > "modules/$mod.ko"
    echo "$mod.ko" >> modules/order
done
cat >init <<'INIT'
#!/bin/sh
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
/bin/busybox --install -s /bin
mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o mode=755,nosuid,nodev tmpfs /run
while read -r mod; do insmod "/modules/$mod"; done < /modules/order
ip link set lo up
for i in $(seq 1 100); do
    if [ -b /dev/vdc ]; then break; fi
    sleep 0.1
done
mount -t ext4 -o rw /dev/vda /newroot
for dir in run sys proc dev; do
    mkdir -p "/newroot/$dir"
    mount --move "/$dir" "/newroot/$dir"
done
exec /bin/busybox switch_root -c /dev/console /newroot /sbin/init
INIT
chmod 0755 init
find . -exec touch -h -d @0 {} +
find . -print0 | LC_ALL=C sort -z | cpio --reproducible --quiet -o -0 -H newc --owner=0:0 |
    gzip -1n > /boot-files/initrd
KERNEL
COPY --from=providers /signed/librptadv-speech-adapter2.deb /boot-files/speech.deb
RUN --network=none --mount=from=guest,target=/rootfs <<'DISK'
#!/bin/bash
set -euo pipefail
cd /boot-files
truncate -s 3072M root.raw
mkfs.ext4 -q -F -m0 -d /rootfs root.raw
e2fsck -fn root.raw
sha256sum root.raw vmlinuz initrd speech.deb >boot.sha256
DISK

FROM scratch
COPY --from=disk /boot-files/ /
