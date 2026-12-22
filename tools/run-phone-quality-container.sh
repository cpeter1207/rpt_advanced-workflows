#!/bin/sh
# Boot one disposable native Debian 13 sibling solely for the two signed phone tests.
set -eu
[ "$#" -eq 2 ]
elf=$1
mode=$2
case "$mode" in native|coverage) ;; *) exit 2 ;; esac
arch=${RPTADV_PHONE_EXPECTED_ARCH:?}
workspace=${RPTADV_PHONE_COMPILED_WORKSPACE:?}
cases=${RPTADV_PHONE_FIXTURE_CASES:?}
[ "$arch" = "$(dpkg --print-architecture)" ]
case "$arch" in
    arm64) [ "${RUNNER_ARCH:-}" = ARM64 ]; [ "$mode" = native ] ;;
    amd64) [ "${RUNNER_ARCH:-}" = X64 ] ;;
    *) exit 2 ;;
esac
[ "${GITHUB_ACTIONS:-}" = true ]
[ -x "$elf" ]
[ "${workspace#/}" != "$workspace" ]
case "$workspace" in *[!a-zA-Z0-9._/+-]*) exit 2 ;; esac
cd "$workspace"
# shellcheck source=tools/loopback-quality-container.sh
. "$(dirname "$0")/loopback-quality-container.sh"
prepare_loopback_container managed-signed-phone
input="$work/input"
install -d "$input/fixture/debian" "$input/fixture/project"
install -Dm755 "$elf" "$input/fixture/phone-test"
install -Dm755 tests/run_signed_phone_fixture_inside.sh "$input/fixture/phone-fixture-inside.sh"
install -Dm644 tests/sip_digest_fixture.py "$input$workspace/tests/sip_digest_fixture.py"
install -d "$input$workspace/rust/standalone"
printf '%s\n' "$cases" > "$input/fixture/project/phone-cases"
ln -s ../phone-test "$input/fixture/project/phone-test"
# These archives were fetched only by APT from the authenticated project InRelease.
# Recheck the immutable intake manifest before sending any bytes to the sibling.
project=dependencies/packages/phone-fixture
(cd "$project" && sha256sum --strict -c SHA256SUMS)
i=0
for package in rpt-advanced-phone-gateway librptadv-sip-adapter2 librptadv-gateway-pcm1 \
    librptadv-jitter-adapter1 librptadv-iax2-client2 librptadv-codec-gsm1 \
    librptadv-codec-pcm1 librptadv-codec-spandsp1 librptadv-codec-ilbc1 \
    librptadv-codec-g7111 librptadv-ilbc2-2 libsofia-sip-ua0
do
    set -- "$project/${package}_"*_"$arch".deb
    [ "$#" -eq 1 ]
    [ -f "$1" ]
    [ "$(dpkg-deb -f "$1" Package)" = "$package" ]
    grep -F "./${1##*/}" "$project/SHA256SUMS" >/dev/null
    i=$((i + 1))
    cp "$1" "$input/fixture/project/phone-deb-$i.deb"
done
(
    cd "$input/fixture/project"
    sha256sum phone-test phone-cases phone-deb-*.deb >phone-inputs.sha256
)
digest=$(sha256sum "$input$workspace/tests/sip_digest_fixture.py")
printf '%s  %s\n' "${digest%% *}" "$workspace/tests/sip_digest_fixture.py" >> "$input/fixture/project/phone-inputs.sha256"
# Debian systemd and its bootstrap prerequisites come from the job's signed
# Debian mirrors; nothing installs or accesses the network inside the sibling.
debian=dependencies/packages/phone-systemd
stage_loopback_systemd "$input" "$debian"
printf '%s\n' "$arch" "$mode" "$workspace" > "$input/fixture/config"
cat > "$input/fixture/run" <<'EOF'
#!/bin/bash
set -euo pipefail
mapfile -t args </fixture/config
[[ ${#args[@]} == 3 ]]
exec /bin/bash /fixture/phone-fixture-inside.sh "${args[0]}" /fixture/phone-test "${args[1]}" /fixture/project "${args[2]}" /run/phone-coverage
EOF
create_loopback_systemd_container standard
docker container cp "$input/." "$container:/"
status=0
timeout 240 docker container start --attach "$container" > "$work/guest.log" 2>&1 || status=$?
cat "$work/guest.log"
[ "$status" = 0 ]
grep -Fq PHONE_EXACT_SYSTEMD_BOTH_PASS "$work/guest.log"
printf '%s\n' "$cases" | while IFS= read -r case_name; do
    # Reject a zero-test libtest filter, even if it exited successfully.
    [ "$(grep -Fc "test $case_name ... ok" "$work/guest.log")" -eq 1 ]
done
if [ "$mode" = coverage ]; then
    docker container cp "$container:/fixture/project" "$work/result"
    set -- "$work/result/"phone-managed-*.profraw
    [ "$#" -eq 2 ]
    for profile do
        [ -s "$profile" ]
        cp "$profile" "${RPTADV_PHONE_PROFILE_DIRECTORY:?}/${work##*/}-${profile##*/}"
    done
fi
