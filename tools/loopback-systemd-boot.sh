#!/bin/sh
# Only for disposable loopback-only CI siblings staged from signed Debian APT.
set -eu
test "$(ls /sys/class/net)" = lo
test -f /fixture/run
prepare_only=no
if [ "$#" -eq 1 ] && [ "$1" = prepare-only ]; then
    prepare_only=yes
else
    test -w /sys/fs/cgroup/cgroup.procs
fi

prepare_turn_mount()
{
    # PID 1 publishes its child namespace's credentials into this tmpfs only.
    test "$(findmnt -n -o FSTYPE -T /run)" = tmpfs
    test "$(findmnt -n -o TARGET -T /run)" = /run
    test "$(findmnt -n -o PROPAGATION -T /run)" = private
    mount --make-shared /run
    test "$(findmnt -n -o PROPAGATION -T /run)" = shared
}

if [ "$#" -ne 0 ] && [ "$prepare_only" = no ]; then
    test "$#" -eq 1
    test "$1" = signed-turn
    test "$$" = 1
    test -f /fixture/turn-systemd.py
    test -f /fixture/turn-config
    prepare_turn_mount
fi

printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
chmod 0755 /usr/sbin/policy-rc.d
(cd /fixture/debian && sha256sum --strict -c SHA256SUMS)
dpkg -i /fixture/debian/libapparmor1_*.deb /fixture/debian/libsystemd-shared_*.deb
if [ "$prepare_only" = yes ]; then
    set --
    for archive in /fixture/debian/*.deb; do
        case "$archive" in
            /fixture/debian/systemd-sysv_*.deb|/fixture/debian/systemd-container_*.deb|/fixture/debian/libfdisk1_*.deb) ;;
            *) set -- "$@" "$archive" ;;
        esac
    done
    dpkg -i "$@"
    dpkg -i /fixture/debian/systemd-sysv_*.deb
    test -z "$(dpkg --audit)"
    test -x /sbin/init
else
    dpkg -i /fixture/debian/*.deb
fi
# Match the signed controller postinst without installing an incumbent controller.
if ! getent passwd rpt-advanced >/dev/null; then
    adduser --system --group --home /var/lib/rpt-advanced \
        --no-create-home --shell /usr/sbin/nologin rpt-advanced
fi
ln -s /fixture/managed-fixture.service /etc/systemd/system/managed-fixture.service
mkdir -p /etc/systemd/system/multi-user.target.wants
ln -s /fixture/managed-fixture.service /etc/systemd/system/multi-user.target.wants/managed-fixture.service
if [ "$prepare_only" = yes ]; then
    # The exact compiled reviewer, CLI and controller are transferred in;
    # only C fixtures compile here. Do not export the redundant Rust toolchain.
    if [ -d /opt/rustup/toolchains ]; then
        test ! -L /opt/rustup/toolchains
        rm -rf -- /opt/rustup/toolchains
    fi
    exit 0
fi
exec /usr/lib/systemd/systemd --unit=multi-user.target
