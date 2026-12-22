#!/bin/sh
# Only for disposable loopback-only CI siblings staged from signed Debian APT.
set -eu
test "$(ls /sys/class/net)" = lo
test -w /sys/fs/cgroup/cgroup.procs
test -f /fixture/run

prepare_turn_mount()
{
    # PID 1 publishes its child namespace's credentials into this tmpfs only.
    test "$(findmnt -n -o FSTYPE -T /run)" = tmpfs
    test "$(findmnt -n -o TARGET -T /run)" = /run
    test "$(findmnt -n -o PROPAGATION -T /run)" = private
    mount --make-shared /run
    test "$(findmnt -n -o PROPAGATION -T /run)" = shared
}

if [ "$#" -ne 0 ]; then
    test "$#" -eq 1
    test "$1" = signed-turn
    test "$$" = 1
    test -f /fixture/turn-systemd.py
    test -f /fixture/turn-config
    prepare_turn_mount
fi

printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
chmod 0755 /usr/sbin/policy-rc.d
dpkg -i /fixture/debian/libapparmor1_*.deb /fixture/debian/libsystemd-shared_*.deb
dpkg -i /fixture/debian/*.deb
# Match the signed controller postinst without installing an incumbent controller.
if ! getent passwd rpt-advanced >/dev/null; then
    adduser --system --group --home /var/lib/rpt-advanced \
        --no-create-home --shell /usr/sbin/nologin rpt-advanced
fi
ln -s /fixture/managed-fixture.service /etc/systemd/system/managed-fixture.service
mkdir -p /etc/systemd/system/multi-user.target.wants
ln -s /fixture/managed-fixture.service /etc/systemd/system/multi-user.target.wants/managed-fixture.service
exec /usr/lib/systemd/systemd --unit=multi-user.target
