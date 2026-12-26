#!/bin/sh
# Only the trusted supervisor runs with the existing disposable sibling privilege.
# The actual native managed fixture runs inside its own mapped user namespace.
cleanup_managed_nspawn()
{
    for temporary in "${prepared-}" "${supervisor_prep-}"; do
        if [ -n "$temporary" ]; then
            docker container rm --force --volumes "$temporary" >/dev/null || true
        fi
    done
    cleanup_loopback_container
    if [ -n "${supervisor_image-}" ]; then
        docker image rm "$supervisor_image" >/dev/null || true
    fi
}

stage_managed_loopback_hosts()
{
    # Docker export omits the source container's mounted /etc/hosts.
    # The offline guest needs only loopback name resolution (no host DNS).
    printf '127.0.0.1 localhost\n::1 localhost ip6-localhost ip6-loopback\n' >"$work/guest-hosts"
    docker container cp "$work/guest-hosts" "$container:/fixture-root/etc/hosts"
}

create_managed_nspawn_container()
{
    test "$#" -eq 1
    input_root=$1
    prepared=
    supervisor_prep=
    supervisor_image=
    trap cleanup_managed_nspawn EXIT

    # Stage the verified guest root without starting tests or enabling devices.
    create_loopback_container --entrypoint /bin/sh "$image" /fixture/boot prepare-only
    prepared=$container
    container=
    docker container cp "$input_root/." "$prepared:/"
    docker container start --attach "$prepared"

    # Install only the native signed supervisor prerequisites offline.
    create_loopback_container --entrypoint /bin/sh "$image" -ec '
        cd /supervisor-debs
        sha256sum --strict -c SHA256SUMS
        printf "#!/bin/sh\\nexit 101\\n" >/usr/sbin/policy-rc.d
        chmod 0755 /usr/sbin/policy-rc.d
        dpkg -i ./libapparmor1_*.deb ./libsystemd-shared_*.deb
        dpkg -i ./systemd_*.deb ./libdbus-1-3_*.deb ./dbus-bin_*.deb \
            ./dbus-daemon_*.deb ./dbus-session-bus-common_*.deb ./dbus-system-bus-common_*.deb \
            ./dbus_*.deb ./libfdisk1_*.deb ./systemd-container_*.deb
        test -z "$(dpkg --audit)"
        test -x /usr/bin/systemd-nspawn
        mkdir /fixture-root
        rm -rf -- /supervisor-debs
    '
    supervisor_prep=$container
    container=
    docker container cp "$input_root/fixture/debian" "$supervisor_prep:/supervisor-debs"
    docker container start --attach "$supervisor_prep"
    supervisor_image=$(docker container commit "$supervisor_prep")
    docker container rm --volumes "$supervisor_prep" >/dev/null
    supervisor_prep=

    cat >"$work/supervisor.service" <<'UNIT'
[Unit]
Description=Trusted disposable managed fixture supervisor
Requires=dbus.service
After=dbus.service
SuccessAction=exit
FailureAction=exit
[Service]
Type=oneshot
Delegate=yes
TimeoutStartSec=630
StandardOutput=journal+console
StandardError=journal+console
ExecStartPre=/usr/bin/truncate -s0 /fixture-root/etc/machine-id
ExecStartPre=/usr/bin/test ! -S /var/run/docker.sock
ExecStart=/usr/bin/systemd-nspawn --boot --keep-unit --directory=/fixture-root --machine=rptadv-managed-confined --settings=no --register=no --private-network --private-users=pick --private-users-ownership=auto --link-journal=no --resolv-conf=off --console=read-only -- --unit=managed-fixture.service
UNIT
    create_loopback_container --privileged --cgroupns private --tmpfs /run --tmpfs /run/lock \
        --stop-signal SIGRTMIN+3 --tty --entrypoint /usr/lib/systemd/systemd "$supervisor_image" --unit=supervisor.service
    docker container cp "$work/supervisor.service" "$container:/etc/systemd/system/supervisor.service"

    # Use a bounded stream, not a second tar file. Only the exact disposable
    # prepared root is transferred; no host mounts, sockets or networks.
    # The shell uses a pipeline; require success from both commands.
    bash -o pipefail -c 'docker container export "$1" | docker container cp - "$2:/fixture-root"' \
        _ "$prepared" "$container"
    stage_managed_loopback_hosts
    docker container rm --volumes "$prepared" >/dev/null
    prepared=
}
