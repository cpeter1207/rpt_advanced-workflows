#!/bin/sh
## @file
## @brief Isolate coverage fixtures in a labeled sibling of the quality job.

cleanup_loopback_container()
{
	if [ -n "$container" ]; then
		docker container rm --force --volumes "$container" >/dev/null || true
	fi
	rm -rf "$work"
}

prepare_loopback_container()
{
	job=${RPTADV_COVERAGE_JOB_CONTAINER:?expected the coverage job container}
	image=$(docker container inspect --format '{{.Image}}' "$job")
	scope="org.rptadvanced.test.scope=$1-$job"
	work=$(mktemp -d)
	container=
	trap cleanup_loopback_container EXIT
	trap 'exit 129' HUP
	trap 'exit 130' INT
	trap 'exit 143' TERM

	candidates=$(docker container ls --all --format '{{.ID}} {{.State}}' --filter 'label=rpt_advanced.test=true' \
		--filter 'label=org.rptadvanced.test.project=rpt_advanced' --filter "label=$scope")
	stale=$(printf '%s\n' "$candidates" | awk '$2 == "exited" || $2 == "dead" { print $1 }')
	if [ -n "$stale" ]; then
		while IFS= read -r previous; do
			[ -n "$previous" ] || continue
			docker container rm --volumes "$previous" >/dev/null 2>&1 || true
		done <<EOF
$stale
EOF
	fi
}

create_loopback_container()
{
	container=$(docker container create --pull never --network none \
		--label rpt_advanced.test=true --label org.rptadvanced.test.project=rpt_advanced \
		--label "$scope" "$@")
}

# Private reviewers use the same signed data files as the installed service.
stage_loopback_defaults()
{
	[ -f debian/control ] || return 0
	for package in rpt-advanced-defaults rpt-advanced-lang-en-us; do
		grep -q "^[[:space:]]*$package (" debian/control || continue
		case "$package" in
			rpt-advanced-defaults) catalog=usr/share/rpt-advanced/factory-defaults-v1.json ;;
			rpt-advanced-lang-en-us) catalog=usr/share/rpt-advanced/messages/v1/en-US.ftl ;;
		esac
		test -s "$1/$catalog" || {
			printf 'Signed %s missing from coverage fixture SDK\n' "$package" >&2
			return 1
		}
		install -Dm644 "$1/$catalog" "$2/$catalog"
	done
}

# Stage the registrar expected by this controller's native reviewer.
stage_loopback_sip_fixture()
{
	test -r debian/control || return 1
	if grep -q '^[[:space:]]*rpt-advanced-phone-gateway (' debian/control; then
		sip_fixture=tests/sip_digest_fixture.py
	else
		sip_fixture=tests/test_sip_registration.py
	fi
	if [ ! -f "$sip_fixture" ] || [ -L "$sip_fixture" ] || [ ! -s "$sip_fixture" ]; then
		printf 'Missing regular SIP fixture: %s\n' "$sip_fixture" >&2
		return 1
	fi
	install -Dm644 "$sip_fixture" "$1/$sip_fixture"
}

# Reuse the installed signed API, not the parent's image or account database.
stage_loopback_api()
{
	install -Dm755 "$(dirname "$0")/loopback-api-entrypoint.sh" "$1/fixture/api-entrypoint"
	[ -f debian/control ] || return 0
	floor=$(python3 "$(dirname "$0")/../.github/actions/install-shared-dependencies/api-fixture-floor.py" debian/control)
	[ -n "$floor" ] || return 0
	binary=/usr/bin/rpt-advanced-api
	sysusers=/usr/lib/sysusers.d/rpt-advanced-api.conf
	test "$(dpkg-query -W -f='${db:Status-Abbrev}' rpt-advanced-api)" = 'ii '
	dpkg --compare-versions "$(dpkg-query -W -f='${Version}' rpt-advanced-api)" ge "$floor"
	test "$(dpkg-query -W -f='${Architecture}' rpt-advanced-api)" = "$(dpkg --print-architecture)"
	test "$(dpkg-query -S "$binary")" = "rpt-advanced-api: $binary"
	test "$(dpkg-query -S "$sysusers")" = "rpt-advanced-api: $sysusers"
	verified=$(dpkg --verify rpt-advanced-api)
	test -z "$verified"
	test -f "$binary"
	test ! -L "$binary"
	test -x "$binary"
	install -Dm755 "$binary" "$1$binary"
	install -Dm644 "$sysusers" "$1/fixture/rpt-advanced-api.sysusers"
	install -Dm644 tests/api_fixture.py "$1$(pwd -P)/tests/api_fixture.py"
	sha256sum "$binary"
}

# Both real-systemd fixtures use the same native Debian closure and station account.
stage_loopback_systemd()
{
	input_root=$1
	systemd_packages=$2
	case "${3-}" in
		'') start_seconds=250 ;;
		managed-batch) start_seconds=600 ;;
		*) return 2 ;;
	esac
	(cd "$systemd_packages" && sha256sum --strict -c SHA256SUMS)
	install -d "$input_root/fixture/debian"
	cp "$systemd_packages/"*.deb "$systemd_packages/SHA256SUMS" "$input_root/fixture/debian/"
	install -Dm755 "$(dirname "$0")/loopback-systemd-boot.sh" "$input_root/fixture/boot"
	cat >"$input_root/fixture/managed-fixture.service" <<UNIT
[Unit]
Description=Managed isolated controller integration fixtures
SuccessAction=exit
FailureAction=exit
[Service]
Type=oneshot
ExecStart=/bin/bash /fixture/run
TimeoutStartSec=$start_seconds
StandardOutput=journal+console
StandardError=journal+console
UNIT
}

create_loopback_systemd_container()
{
	test "$#" -eq 1 || return 2
	case "$1" in
		standard) shift ;;
		signed-turn) ;;
		*) return 2 ;;
	esac
	# No host mounts, no host PID/cgroup namespace, and no interface other than lo.
	# Only the disposable sibling needs privileges for packaged systemd hardening.
	create_loopback_container --privileged --cgroupns private --tmpfs /run --tmpfs /run/lock \
		--stop-signal SIGRTMIN+3 --tty --entrypoint /bin/sh "$image" /fixture/boot "$@"
}

# Run only the isolated systemd sibling, preserve its genuine exit status and
# capture the console even when a fixture fails or reaches its time limit.
run_loopback_systemd_container()
{
	docker container start "$container" >/dev/null || return "$?"
	wait_status=0
	guest_exit=$(timeout "$1" docker container wait "$container") || wait_status=$?
	docker container logs "$container" >"$2" 2>&1 || return "$?"
	[ "$wait_status" = 0 ] || return "$wait_status"
	case "$guest_exit" in
		''|*[!0-9]*) return 1 ;;
	esac
	[ "$guest_exit" -le 255 ] || return 1
	return "$guest_exit"
}

# A systemd console can prepend its timestamp and sender to journal output.
# Keep the raw log intact and require the entire marker, not a substring.
loopback_systemd_log_has_marker()
{
	case "$2" in
		''|*[!A-Z0-9_]*) return 1 ;;
	esac
	sed 's/\r$//' "$1" | grep -Eq "^(\\[[[:space:]]*[0-9]+\\.[0-9]+\\] )?(systemd-nspawn\\[[0-9]+\\]: )?([^[:space:]]+\\[[0-9]+\\]: )?${2}$"
}
