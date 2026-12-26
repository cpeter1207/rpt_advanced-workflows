#!/bin/sh
# Transfer the selected ordinary reviewers once, in their actual build mode.
set -eu
umask 022
test "$#" = 4
mode=$1
reviewer=$2
cli=$3
controller=$4
workspace=$(pwd -P)
case "$workspace" in /|*[!a-zA-Z0-9._/+-]*) exit 2 ;; esac
test "${GITHUB_ACTIONS:-}" = true
arch=$(dpkg --print-architecture)
case "$arch:${RUNNER_ARCH:-}:$mode" in
    amd64:X64:coverage)
        test "$reviewer" = "${RPTADV_COVERAGE_REVIEWER:?}"
        profile_dir=$(dirname "${LLVM_PROFILE_FILE:?}")
        test -d "$profile_dir"
        ;;
    arm64:ARM64:native|amd64:X64:native)
        test -z "${RPTADV_COVERAGE_REVIEWER:-}${LLVM_PROFILE_FILE:-}" ;;
    *) exit 2 ;;
esac
test "$controller" = "$workspace/build/rpt-advanced"
test "$cli" = "${RPTADV_TEST_OPERATOR_CLI:?}"
target=$(realpath -e "${CARGO_TARGET_DIR:-target}")
case "$target" in "$workspace"/*) ;; *) exit 2 ;; esac
test "$cli" = "$target/release/rpt-advanced-cli"
case "$mode:$reviewer" in
    coverage:"$target"/release/deps/rptadv_product-*|native:"$target"/debug/deps/rptadv_product-*) ;;
    *) exit 2 ;;
esac
for binary in "$reviewer" "$cli" "$controller"; do
    test -f "$binary"
    test -x "$binary"
    test "$(realpath -e "$binary")" = "$binary"
done

# shellcheck source=tools/loopback-quality-container.sh
. "$(dirname "$0")/loopback-quality-container.sh"
prepare_loopback_container managed-ordinary
input=$work/input
source=$input$workspace
sdk=$input/fixture/sdk
mkdir -p "$source/build" "$sdk" "$input/fixture/profiles"
for file in debian/control tests/run_signed_managed_fixture_inside.sh \
    tests/managed_station_fixture/run_reviews.py tests/managed_station_fixture/audio.c \
    tests/managed_station_fixture/gpio.c tests/managed_station_fixture/terminal_speech_worker.py \
    tests/managed_station_fixture/terminal_station.py \
    rust/private-phone-host/tests/support/iax_pbx.py rust/peer-support/tests/https-pki.sh \
    rust/product/src/management/factory_defaults.fixture.json
do
    test -f "$file"
    test ! -L "$file"
    install -Dm644 "$file" "$source/$file"
done
stage_loopback_sip_fixture "$source"
stage_loopback_api "$input"
test -s "$input/fixture/rpt-advanced-api.sysusers"
install -m755 "$reviewer" "$input/fixture/reviewer"
extra=no
if [ "$mode" = coverage ] && [ -n "${RPTADV_COVERAGE_PEER_REVIEWER:-}${RPTADV_COVERAGE_STANDALONE_REVIEWER:-}" ]; then
    peer=${RPTADV_COVERAGE_PEER_REVIEWER:?}
    standalone=${RPTADV_COVERAGE_STANDALONE_REVIEWER:?}
    case "$peer" in "$target"/release/deps/rptadv_peer_support-*) ;; *) exit 2 ;; esac
    case "$standalone" in "$target"/release/deps/rpt_advanced_standalone-*) ;; *) exit 2 ;; esac
    for binary in "$peer" "$standalone"; do
        test -f "$binary" && test -x "$binary"
        test "$(realpath -e "$binary")" = "$binary"
    done
    install -m755 "$peer" "$input/fixture/peer-reviewer"
    install -m755 "$standalone" "$input/fixture/standalone-reviewer"
    for file in debian/rpt-advanced.service debian/service-stop examples/rpt_advanced.service.json; do
        test -f "$file" && test ! -L "$file"
        install -Dm644 "$file" "$source/$file"
    done
    extra=yes
fi
install -m755 "$cli" "$input/fixture/rpt-advanced-cli"
install -m755 "$controller" "$source/build/rpt-advanced"
for dso in librptadv_product.so.3 librptadv_file_adapter.so.2 librptadv_speech_adapter.so.2 \
    librptadv_control_standalone_adapter.so.1 librptadv_resolver_adapter.so.1 \
    librptadv_jitter_adapter.so.1 librptadv_gpiod_adapter.so.1 librptadv_hwmon_adapter.so.1
do
    test -s "build/$dso"
    test ! -L "build/$dso"
    install -m755 "build/$dso" "$source/build/$dso"
done
for package in dependencies/packages/*.deb; do
    dpkg-deb -x "$package" "$sdk"
done
stage_loopback_defaults "$sdk" "$input"
for cohort in managed-signed managed-media managed-sdk-compat; do
    dir=dependencies/packages/$cohort
    export LC_ALL=C
    test ! -L "$dir"
    test ! -L "$dir/SHA256SUMS"
    for package in "$dir"/*.deb; do
        test -f "$package"
        test ! -L "$package"
    done
    (cd "$dir" && sha256sum ./*.deb | cmp - SHA256SUMS)
    mkdir "$input/fixture/$cohort"
    cp "$dir"/SHA256SUMS "$dir"/*.deb "$input/fixture/$cohort/"
done
# Budget the 41 serial reviews together. Each retains its own 100 second limit.
stage_loopback_systemd "$input" dependencies/packages/managed-systemd managed-batch
printf '%s\n' "$arch" "$mode" "$workspace" "$(readlink /proc/self/ns/net)" >"$input/fixture/managed-config"
install -Dm644 "$(dirname "$0")/run-managed-with-signed-systemd.sh" "$input/fixture/run"
(cd "$input" && sha256sum fixture/reviewer fixture/rpt-advanced-cli \
    usr/bin/rpt-advanced-api ".$workspace"/build/* >fixture/compiled.sha256)
if [ "$extra" = yes ]; then
    (cd "$input" && sha256sum fixture/peer-reviewer fixture/standalone-reviewer \
        ".$workspace"/debian/rpt-advanced.service ".$workspace"/debian/service-stop \
        ".$workspace"/examples/rpt_advanced.service.json >>fixture/compiled.sha256)
fi
cat "$input/fixture/compiled.sha256"
guest_profiles=/fixture/profiles
if [ "$arch" = amd64 ]; then
    # shellcheck source=tools/loopback-nspawn-managed.sh
    . "$(dirname "$0")/loopback-nspawn-managed.sh"
    create_managed_nspawn_container "$input"
    guest_profiles=/fixture-root/fixture/profiles
else
    create_loopback_systemd_container standard
    docker container cp "$input/." "$container:/"
fi
status=0
run_loopback_systemd_container 650 "$work/guest.log" || status=$?
# A successful container exit is necessary but not sufficient.
if [ "$status" != 0 ] || ! loopback_systemd_log_has_marker "$work/guest.log" PRODUCT_REAL_SIGNED_MANAGED_PASS; then
    printf 'Managed %s %s fixture failed (container status %s)\n' "$arch" "$mode" "$status" >&2
    tail -n 150 "$work/guest.log" >&2
    grep -Eo 'MANAGED_STAGE_[A-Z_]+' "$work/guest.log" | tail -1 >&2 || :
    exit 1
fi
if [ "$extra" = yes ]; then
    loopback_systemd_log_has_marker "$work/guest.log" PRODUCT_REAL_SIGNED_EXTRA_COVERAGE_PASS
fi
if [ "$mode" = coverage ]; then
    docker container cp "$container:$guest_profiles" "$work/profiles"
    test -d "$work/profiles"
    test ! -L "$work/profiles"
    set -- "$work"/profiles/*.profraw
    for profile do
        test -f "$profile"
        test ! -L "$profile"
        test -s "$profile"
        test ! -e "$profile_dir/${profile##*/}"
        test ! -L "$profile_dir/${profile##*/}"
    done
    tool=$(rustc --print target-libdir)/../bin/llvm-profdata
    "$tool" merge -sparse "$@" -o "$work/managed.profdata"
    "$tool" show --binary-ids "$work/managed.profdata" >"$work/ids"
    for binary in "$reviewer" build/librptadv_product.so.3; do
        id=$(readelf -n "$binary" | awk '/Build ID:/ {print $3; exit}')
        test -n "$id"
        grep -Fxq "$id" "$work/ids"
    done
    if [ "$extra" = yes ]; then
        for binary in "$peer" "$standalone"; do
            id=$(readelf -n "$binary" | awk '/Build ID:/ {print $3; exit}')
            test -n "$id"
            grep -Fxq "$id" "$work/ids"
        done
    fi
    cp "$@" "$profile_dir/"
fi
printf 'Managed %s %s fixture passed\n' "$arch" "$mode"
