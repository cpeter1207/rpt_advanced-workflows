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

	stale=$(docker container ls --all --quiet --filter 'label=rpt_advanced.test=true' \
		--filter 'label=org.rptadvanced.test.project=rpt_advanced' --filter "label=$scope" \
		--filter 'status=exited' --filter 'status=dead')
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
