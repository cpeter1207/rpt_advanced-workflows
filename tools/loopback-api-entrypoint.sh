#!/bin/sh
## @file
## @brief Provision fixture-only identities and verify the staged API's actual linkage.
set -eu

if [ -f /fixture/rpt-advanced-api.sysusers ]; then
	# Match the station postinst and the signed API's shipped sysusers entry.
	grep -Fxq 'u rpt-advanced-api - "RPT Advanced controller API" /nonexistent /usr/sbin/nologin' \
		/fixture/rpt-advanced-api.sysusers
	if ! getent passwd rpt-advanced >/dev/null; then
		useradd --system --user-group --no-create-home --home-dir /var/lib/rpt-advanced \
			--shell /usr/sbin/nologin rpt-advanced
	fi
	if ! getent passwd rpt-advanced-api >/dev/null; then
		useradd --system --user-group --no-create-home --home-dir /nonexistent \
			--shell /usr/sbin/nologin --comment 'RPT Advanced controller API' rpt-advanced-api
	fi
	getent group rpt-advanced rpt-advanced-api >/dev/null
	linkage=$(ldd /usr/bin/rpt-advanced-api)
	printf '%s\n' "$linkage"
	if printf '%s\n' "$linkage" | grep -q 'not found'; then
		printf 'The signed coverage API has an unresolved library dependency\n' >&2
		exit 1
	fi
	printf '%s\n' "$linkage" | grep -Eq \
		'librptadvcontrollerapi\.so\.1 => /fixture/sdk/usr/lib/[^/]+/librptadvcontrollerapi\.so\.1 '
fi
exec "$@"
