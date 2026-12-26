#!/usr/bin/env python3
"""Verify dependency downloads without external network or installation."""

import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import tempfile
import textwrap
import threading
import unittest
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINGERPRINT = "A0D5A79E0F5C45E9E63679950951502BAC795E55"


class RadioProductDependencies(unittest.TestCase):
    def test_verified_install_accepts_older_explicit_archives(self):
        source = (
            ROOT / ".github/actions/install-shared-dependencies/action.yml"
        ).read_text()
        condition = 'if [[ "$INSTALL_PACKAGES" == true ]]; then'
        install = (
            condition
            + source.split(condition, 1)[1].split(
                "        printf 'package_directory=", 1
            )[0]
        )
        apt = """
apt-get() {
    if [[ "$1" == update ]]; then return; fi
    if [[ " $* " != *" --allow-downgrades "* ]]; then
        printf '%s\\n' 'A newer image package is already installed' >&2
        return 100
    fi
    printf '%s\\n' "$@" > "$APT_LOG"
}
ldconfig() { :; }
"""
        cases = (
            ("", "", ()),
            (".", "Source: candidate\nBuild-Depends: cargo, libssl-dev, pkg-config\n", ("libssl-dev",)),
            ("production", "Source: candidate\nBuild-Depends: cargo,\n libssl-dev (>= 3.5), pkg-config\n", ("libssl-dev",)),
            (".", "Source: candidate\nBuild-Depends: cargo, libsystemd-dev, pkg-config\n", ("libsystemd-dev",)),
            ("production", "Source: candidate\nBuild-Depends: cargo,\n libssl-dev, libsystemd-dev, pkg-config\n", ("libssl-dev", "libsystemd-dev")),
            ("production", "Source: candidate\nBuild-Depends: libssl-dev-tools, libsystemd-dev-tools\n\n"
             "Package: candidate\nDepends: libssl-dev, libsystemd-dev\n", ()),
        )
        for layout, control, sdks in cases:
            with self.subTest(layout=layout, control=control), tempfile.TemporaryDirectory() as work:
                archive = Path(work) / "librptadvdtmf1_0.1.0~alpha3-1_amd64.deb"
                archive.touch()
                log = Path(work) / "apt.log"
                if layout:
                    checkout = Path(work) / layout
                    (checkout / ".github").mkdir(parents=True)
                    (checkout / ".github/dependencies.json").write_text("[]\n")
                    (checkout / "debian").mkdir()
                    (checkout / "debian/control").write_text(control)
                result = subprocess.run(
                    ["bash", "-euo", "pipefail", "-c", apt + install],
                    env=dict(
                        os.environ,
                        directory=work,
                        INSTALL_PACKAGES="true",
                        APT_LOG=str(log),
                        GITHUB_WORKSPACE=work,
                        MANIFEST_PATH=f"{layout}/.github/dependencies.json" if layout else "",
                    ),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                expected = ["install", "--reinstall", "--allow-downgrades", "-y", str(archive)]
                expected.extend(sdks)
                self.assertEqual(log.read_text().splitlines(), expected)

    def defaults_fixture(self, root, package="rpt-advanced-defaults",
                         path="/usr/share/rpt-advanced/factory-defaults-v1.json",
                         architecture="all", extra=()):
        source = root / "payload"
        (source / "DEBIAN").mkdir(parents=True)
        (source / "DEBIAN/control").write_text(
            f"Package: {package}\nVersion: 1.0.0-1\nArchitecture: {architecture}\n"
            "Maintainer: Fixture <fixture@example.invalid>\nDescription: Test catalog\n"
        )
        data = source / path.lstrip("/")
        data.parent.mkdir(parents=True)
        if package == "librptadvmedia1":
            payload = data.with_name(data.name + ".0.1.0~alpha2")
            data.symlink_to(payload.name)
        data.write_bytes(b'{"fixture":true}\n')
        for name in extra:
            payload = source / name.lstrip("/")
            payload.parent.mkdir(parents=True, exist_ok=True)
            payload.write_bytes(data.read_bytes())
        archive = root / "fixture.deb"
        subprocess.run(
            ["dpkg-deb", "--root-owner-group", "--build", source, archive],
            check=True,
            capture_output=True,
        )
        return archive, data

    def test_split_defaults_download_uses_the_manifest_checkout_and_signed_apt(self):
        source = (ROOT / ".github/actions/install-shared-dependencies/action.yml").read_text()
        start = '        control="$(dirname -- "$MANIFEST_PATH")/../debian/control"'
        code = start + source.split(start, 1)[1].split(
            '        apt-get "${options[@]}" download "${released_usb[@]}"', 1
        )[0]
        apt = r"""
options=(-o 'Dir::Etc::sourcelist=signed-fixture')
apt-get() {
    [[ $# == 6 && $1 == "-o" && $2 == 'Dir::Etc::sourcelist=signed-fixture' &&
       $3 == "-o" && $4 == 'APT::Get::AllowUnauthenticated=false' &&
       $5 == "download" && $6 == 'rpt-advanced-defaults=1.*' ]]
    printf '%s\n' "$@" > "$APT_LOG"
    [[ "$PUBLISHED" == 1 ]] || return 100
    cp "$FIXTURE" rpt-advanced-defaults_1.0.0-1_all.deb
}
"""
        for layout in (".", "production"):
            for split, published in ((False, False), (True, False), (True, True)):
                with self.subTest(layout=layout, split=split, published=published), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    deb, _ = self.defaults_fixture(root)
                    checkout = root / layout
                    (checkout / ".github").mkdir(parents=True)
                    (checkout / ".github/dependencies.json").write_text("[]\n")
                    (checkout / "debian").mkdir()
                    (checkout / "debian/control").write_text(
                        "Package: librptadv-product3\nDepends: libc6,\n"
                        + (
                            " rpt-advanced-defaults (>= 1.0.0-1), rpt-advanced-defaults (<< 2~),\n"
                            if split else " libssl3,\n"
                        )
                    )
                    output = root / "packages"
                    output.mkdir()
                    log = root / "apt.log"
                    result = subprocess.run(
                        ["bash", "-ec", apt + code],
                        cwd=root,
                        env=dict(
                            os.environ,
                            GITHUB_WORKSPACE=directory,
                            MANIFEST_PATH=f"{layout}/.github/dependencies.json",
                            directory=str(output),
                            APT_LOG=str(log),
                            FIXTURE=str(deb),
                            PUBLISHED=str(int(published)),
                        ),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 100 if split and not published else 0)
                    self.assertEqual(log.exists(), split)
                    selected = list(output.glob("*.deb"))
                    if split and published:
                        self.assertEqual(len(selected), 1)
                        self.assertEqual(selected[0].read_bytes(), deb.read_bytes())
                    else:
                        self.assertEqual(selected, [])

    def test_installed_image_checks_the_exact_package_payload_as_service_user(self):
        for package, path, subdir, arch in (
            ("rpt-advanced-defaults", "/usr/share/rpt-advanced/factory-defaults-v1.json", "", "all"),
            ("rpt-advanced-lang-en-us", "/usr/share/rpt-advanced/messages/v1/en-US.ftl", "", "all"),
            ("rpt-advanced-api", "/usr/bin/rpt-advanced-api", "api", "amd64"),
            ("librptadvmedia1", "/usr/lib/x86_64-linux-gnu/librptadvmedia.so.1", "", "amd64"),
            *((f"rpt-advanced-{worker}-gateway", f"/usr/libexec/rpt-advanced-{worker}-gateway",
               "gateways", "amd64") for worker in ("asl", "echolink", "phone", "webrtc")),
        ):
            with self.subTest(package=package):
                self.check_installed_package(package, path, subdir, arch)

    def test_installed_image_checks_inline_gateway_dependency(self):
        package = "rpt-advanced-asl-gateway"
        self.check_installed_package(package, f"/usr/libexec/{package}", "gateways", "amd64", inline=True)

    def test_installed_media_verifies_both_executables_and_units(self):
        self.check_installed_package(
            "rpt-advanced-media", "/usr/libexec/rpt-advanced-media", "media-runtime", "amd64",
            extra=("/usr/libexec/rpt-advanced-speech",
                   "/usr/lib/systemd/system/rpt-advanced-media.service",
                   "/usr/lib/systemd/system/rpt-advanced-speech.service",
                   "/usr/lib/sysusers.d/rpt-advanced-media.conf"),
        )

    def check_installed_package(self, package, path, subdir, arch, *, inline=False, extra=()):
        file = ROOT / ".github/workflows/test-images.yml"
        start = "          verify_signed_file() {"
        end = '          if [[ "$CLEAN_KIND" == standalone ]]; then'
        s = file.read_text()
        check = textwrap.dedent(start + s.split(start, 1)[1].split(end, 1)[0])
        docker = r"""
docker() {
    local selected="$EXPECTED_PACKAGE" installed="$INSTALLED_CATALOG"
    if [[ "$selected" == rpt-advanced-media && "$*" == *"PACKAGE=librptadvmedia1 "* ]]; then
        selected=librptadvmedia1
        installed="$INSTALLED_FACADE"
    fi
    [[ "$*" == *'--network none '* && "$*" == *'--user rpt-advanced '* &&
       "$*" == *"PACKAGE=$selected "* && "$*" == *'EXPECTED_VERSION=1.0.0-1 '* &&
       "$*" == *'installed-image sh -ec '* && "$*" == *'sha256sum -c --strict -'* ]]
    read -r expected name
    printf '%s\n' "$name" >> "$RUN_LOG"
    printf '%s  %s\n' "$expected" "$installed" | sha256sum -c --strict -
}
"""
        worker = package == "rpt-advanced-media"
        soname = "/usr/lib/x86_64-linux-gnu/librptadvmedia.so.1"
        cases = [(False, False, True, True), (True, False, True, True),
                 (True, True, True, True), (True, True, False, True)]
        if worker:
            cases.append((True, True, True, False))
        for split, archive, matching, facade_ok in cases:
            with self.subTest(case=(split, archive, matching, facade_ok)), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                deb, data = self.defaults_fixture(root, package, path, arch, extra)
                (root / "production/debian").mkdir(parents=True)
                host = "rpt-advanced" if subdir else "librptadv-product3"
                separator = ", " if inline else ",\n "
                dependency = f"{package} (>= 1.0.0-1)" if split else "libssl3"
                (root / "production/debian/control").write_text(
                    f"Package: {host}\nDepends: libc6{separator}{dependency}\n"
                )
                if archive:
                    packages = root / "dependencies/packages" / subdir
                    packages.mkdir(parents=True)
                    (packages / f"{package}_1.0.0-1_{arch}.deb").write_bytes(deb.read_bytes())
                expected_paths = [path, *extra]
                facade = root / "installed-facade"
                if worker and archive:
                    # Only Standalone declares the worker. Product need not
                    # import the facade, but its installed bytes still matter.
                    signed, payload = self.defaults_fixture(root / "facade", "librptadvmedia1", soname, arch)
                    (packages.parent / f"librptadvmedia1_1.0.0-1_{arch}.deb").write_bytes(signed.read_bytes())
                    facade.write_bytes(payload.read_bytes() if facade_ok else b"changed")
                    expected_paths.append(soname)
                installed = root / "installed.json"
                installed.write_bytes(data.read_bytes() if matching else b'{"changed":true}\n')
                run = root / "docker.log"
                result = subprocess.run(
                    ["bash", "-euo", "pipefail", "-c", docker + check],
                    cwd=root,
                    env=dict(
                        os.environ,
                        INSTALLED="installed-image",
                        INSTALLED_CATALOG=str(installed),
                        INSTALLED_FACADE=str(facade),
                        EXPECTED_PACKAGE=package,
                        EXPECTED_ARCH="amd64",
                        RUN_LOG=str(run),
                    ),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, int(split and not (archive and matching and facade_ok)), result.stderr)
                self.assertEqual(run.exists(), split and archive)
                if split and archive:
                    self.assertIn(run.read_text().splitlines()[0], expected_paths)
                if split and archive and matching and facade_ok:
                    self.assertCountEqual(run.read_text().splitlines(), expected_paths)

    def test_apt_revalidates_metadata_without_disabling_index_hashes(self):
        source = (
            ROOT / ".github/actions/install-shared-dependencies/action.yml"
        ).read_text()
        options = (
            "options=("
            + re.search(r"(?m)^        options=\((.*?)\)\n", source, re.DOTALL).group(1)
            + ")"
        )
        stale = b"Package: cache-fixture\nVersion: 1\nArchitecture: all\nDescription: old\n\n"
        current = stale.replace(b"Version: 1", b"Version: 22")

        class CachedRepository(BaseHTTPRequestHandler):
            def do_GET(self):
                control = self.headers.get("Cache-Control", "")
                self.server.requests.append((self.path, control))
                if self.path == "/dists/stable/Release":
                    advertised = current if "no-cache" in control else stale
                    body = (
                        "Origin: cache-fixture\nSuite: stable\nCodename: stable\n"
                        f"Date: {formatdate(usegmt=True)}\n"
                        "Architectures: amd64\nComponents: main\nSHA256:\n"
                        f" {hashlib.sha256(advertised).hexdigest()} {len(advertised)} "
                        "main/binary-amd64/Packages\n"
                    ).encode()
                elif self.path == "/dists/stable/main/binary-amd64/Packages":
                    body = current
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format, *args):
                pass

        unconfigured = re.sub(r"-o Acquire::https?::No-Cache=true", "", options)
        for label, configuration, accepted in (
            ("configured", options, True),
            ("without-revalidation", unconfigured, False),
        ):
            with (
                self.subTest(configuration=label),
                tempfile.TemporaryDirectory() as work,
                HTTPServer(("127.0.0.1", 0), CachedRepository) as server,
            ):
                server.requests = []
                Path(work).chmod(0o755)
                Path(work, "lists").mkdir()
                # Trust only this local transport fixture; production keeps its pinned key.
                Path(work, "sources.list").write_text(
                    f"deb [trusted=yes] http://127.0.0.1:{server.server_port} stable main\n"
                )
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    result = subprocess.run(
                        [
                            "bash",
                            "-c",
                            "set -euo pipefail\n"
                            + configuration
                            + "\napt-get -o Acquire::http::No-Cache=false "
                            '-o Acquire::https::No-Cache=false "${options[@]}" '
                            "-o APT::Architecture=amd64 "
                            "-o Acquire::Languages=none update",
                        ],
                        env=dict(os.environ, temporary=work),
                        text=True,
                        capture_output=True,
                        timeout=30,
                        check=False,
                    )
                finally:
                    server.shutdown()
                    thread.join()
                self.assertEqual(
                    result.returncode == 0,
                    accepted,
                    f"{result.stderr}\nrequests={server.requests!r}",
                )
                if accepted:
                    release_requests = [
                        control
                        for path, control in server.requests
                        if path.endswith("/Release")
                    ]
                    self.assertEqual(len(release_requests), 1)
                    self.assertIn("no-cache", release_requests[0])
                else:
                    self.assertRegex(result.stderr, "unexpected size|Hash Sum mismatch")

    def test_dependency_downloads_retry_connection_resets_with_bounded_attempts(self):
        source = (
            ROOT / ".github/actions/install-shared-dependencies/action.yml"
        ).read_text()
        commands = re.findall(r"(?m)^ *curl [^\n]*\\\n[^\n]+", source)
        self.assertEqual(len(commands), 2)

        class ResetThenServe(BaseHTTPRequestHandler):
            def do_GET(self):
                self.server.attempts += 1
                if self.server.attempts <= self.server.failures:
                    self.connection.setsockopt(
                        socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
                    )
                    self.close_connection = True
                    self.connection.close()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"verified dependency fixture")

            def log_message(self, _format, *args):
                pass

        for index, command in enumerate(commands):
            for failures, accepted, attempts in ((1, True, 2), (10, False, 4)):
                with (
                    self.subTest(download=index, failures=failures),
                    tempfile.TemporaryDirectory() as work,
                    HTTPServer(("127.0.0.1", 0), ResetThenServe) as server,
                ):
                    server.attempts = 0
                    server.failures = failures
                    thread = threading.Thread(target=server.serve_forever)
                    thread.start()
                    url = f"http://127.0.0.1:{server.server_port}"
                    try:
                        result = subprocess.run(
                            ["bash", "-c", command],
                            env=dict(
                                os.environ,
                                repository=url,
                                temporary=work,
                                file=str(Path(work) / "package.deb"),
                                asset='{"browser_download_url":"' + url + '/package"}',
                            ),
                            text=True,
                            capture_output=True,
                            check=False,
                        )
                    finally:
                        server.shutdown()
                        thread.join()
                    self.assertEqual(result.returncode == 0, accepted, result.stderr)
                    self.assertEqual(server.attempts, attempts)
                    if accepted:
                        payloads = list(Path(work).iterdir())
                        self.assertEqual(len(payloads), 1)
                        self.assertEqual(
                            payloads[0].read_bytes(), b"verified dependency fixture"
                        )

    def test_signed_download_is_scoped_and_rejects_wrong_key(self):
        source = (
            ROOT / ".github/actions/install-shared-dependencies/action.yml"
        ).read_text()
        step = source.split("    - name: Download signed radio product packages\n", 1)[
            1
        ]
        script = textwrap.dedent(
            re.search(r"(?m)^      run: \|\n((?:        .*\n|\n)+)", step).group(1)
        )
        verify = source.split("        for package in libusbradioplus-product1", 1)[1]
        verify = (
            "for package in libusbradioplus-product1"
            + verify.split("        done", 1)[0]
            + "done"
        )
        mocks = """
curl() { touch "${@: -1}"; }
gpg() { printf '%s\\n' "$TEST_KEY_LIST"; }
apt-get() {
    printf '%s\\n' "$*" >> "$APT_LOG"
    local downloading=false package
    for package in "$@"; do
        if [[ "$downloading" == true ]]; then
            printf fixture > "${package}_test_amd64.deb"
        elif [[ "$package" == download ]]; then
            downloading=true
        fi
    done
}
dpkg-deb() { printf '%s\\n' "$TEST_USB_VERSION"; }
"""
        for fingerprints, version, accepted, echolink, usb_pin in (
            ((FINGERPRINT,), "0.1.0~alpha26-1.deb13", False, False, None),
            ((FINGERPRINT,), "0.1.0~alpha31-1.deb13", False, False, None),
            ((FINGERPRINT,), "0.1.0~alpha32-1.deb13", False, False, None),
            ((FINGERPRINT,), "0.1.0~alpha33-1.deb13", False, False, None),
            ((FINGERPRINT,), "0.1.0~alpha34-1.deb13", False, False, None),
            ((FINGERPRINT,), "0.1.0~alpha35-1.deb13", True, False, None),
            ((FINGERPRINT,), "0.1.0~alpha36-1.deb13", True, False, None),
            ((FINGERPRINT,), "0.1.0~alpha25-1.deb13", False, False, None),
            (("WRONG",), "0.1.0~alpha35-1.deb13", False, False, None),
            ((FINGERPRINT, "WRONG"), "0.1.0~alpha35-1.deb13", False, False, None),
            ((FINGERPRINT,), "0.1.0~alpha35-1.deb13", True, True, None),
            ((FINGERPRINT,), "0.1.0~alpha36-1", True, True, "a" * 40),
            ((FINGERPRINT,), "0.1.0~alpha34-1", False, True, "a" * 40),
            ((FINGERPRINT,), "0.1.0~alpha35-1.deb13", True, False, "main"),
        ):
            with (
                self.subTest(fingerprints=fingerprints),
                tempfile.TemporaryDirectory() as work,
            ):
                log = Path(work) / "apt.log"
                manifest = Path(work) / "dependencies.json"
                entries = [{"repository": "librptadvecholink"}] if echolink else []
                usb_packages = [
                    "libusbradioplus-product1",
                    "libusbradioplus-product-dev",
                ]
                pinned = usb_pin == "a" * 40
                if usb_pin:
                    entries.append(
                        {
                            "repository": "USBRadioPlus",
                            "sha": usb_pin,
                            "packages": usb_packages,
                        }
                    )
                manifest.write_text(json.dumps(entries))
                # Stand in for the candidate build between the signed download and
                # final version gate. A simultaneous released archive must fail it.
                stage = ""
                if pinned:
                    stage = 'touch "$directory"/{libusbradioplus-product1,libusbradioplus-product-dev}_candidate_amd64.deb'
                result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        mocks
                        + script
                        + "\n"
                        + stage
                        + "\narchitecture=amd64\n"
                        + verify,
                    ],
                    env=dict(
                        os.environ,
                        GITHUB_WORKSPACE=work,
                        APT_LOG=str(log),
                        MANIFEST_PATH=str(manifest),
                        TEST_USB_VERSION=version,
                        TEST_KEY_LIST="\n".join(
                            f"pub::::::::::\nfpr:::::::::{fingerprint}:"
                            for fingerprint in fingerprints
                        ),
                    ),
                    text=True,
                    capture_output=True,
                    check=False,
                )
                if not accepted:
                    self.assertNotEqual(result.returncode, 0)
                    if fingerprints != (FINGERPRINT,):
                        self.assertFalse(log.exists())
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = log.read_text().splitlines()
                self.assertEqual(len(calls), 2 + echolink + pinned)
                self.assertIn("Dir::Etc::sourceparts=-", calls[0])
                self.assertIn("Dir::State::lists=", calls[0])
                self.assertTrue(calls[0].endswith(" update"))
                self.assertEqual(
                    calls[1 + echolink].split(" download ", 1)[1].split(),
                    [
                        *([] if pinned else usb_packages),
                        "librptadvremote1",
                        "librptadv-hamlib-adapter1",
                        "librptadv-rnnoise-adapter1",
                        "librptadv-rnnoise-adapter-dev",
                        "librnnoise0",
                    ],
                )
                packages = Path(work) / "dependencies/packages"
                for package in (
                    "librptadv-rnnoise-adapter1",
                    "librptadv-rnnoise-adapter-dev",
                    "librnnoise0",
                ):
                    filename = f"{package}_test_amd64.deb"
                    self.assertEqual(
                        (packages / "bootstrap" / filename).read_bytes(), b"fixture"
                    )
                if pinned:
                    self.assertTrue(
                        calls[-1].endswith(
                            " download librptadvremote-dev librptadv-hamlib-adapter-dev"
                        )
                    )
                    for name in (
                        "librptadvremote-dev",
                        "librptadvremote1",
                        "librptadv-hamlib-adapter-dev",
                        "librptadv-hamlib-adapter1",
                    ):
                        self.assertTrue(
                            (
                                packages / "bootstrap" / f"{name}_test_amd64.deb"
                            ).is_file()
                        )
                if echolink:
                    packages = Path(work) / "dependencies/packages"
                    runtime = "librptadv-jitter-adapter1_test_amd64.deb"
                    self.assertTrue(
                        calls[1].endswith(" download librptadv-jitter-adapter1")
                    )
                    self.assertEqual(
                        (packages / "bootstrap" / runtime).read_bytes(), b"fixture"
                    )
                    self.assertEqual((packages / runtime).read_bytes(), b"fixture")

    def test_action_shell_programs(self):
        source = (
            ROOT / ".github/actions/install-shared-dependencies/action.yml"
        ).read_text()
        scripts = re.findall(r"(?m)^      run: \|\n((?:        .*\n|\n)+)", source)
        self.assertEqual(len(scripts), 4)
        for script in scripts:
            subprocess.run(
                ["shellcheck", "--shell=bash", "-"],
                input=textwrap.dedent(script),
                text=True,
                check=True,
            )

    def test_image_checks_product_abi_header_and_soname(self):
        source = (ROOT / ".github/workflows/images.yml").read_text()
        self.assertIn(
            'pkg-config --variable=abi_version usbradioplus_product)" = 1', source
        )
        self.assertIn("/usr/include/usbradioplus_product.h", source)
        self.assertIn("/libusbradioplus_product.so.1", source)
        self.assertIn("/tmp/check-native-product-sdk &&", source)
        self.assertIn("check_native_product_sdk.c", source)
        dockerfile = (ROOT / "containers/quality.Dockerfile").read_text()
        self.assertIn("COPY tools/check_native_product_sdk.c", dockerfile)

    def test_native_sdk_probe_rejects_mixed_headers_and_runtime_tables(self):
        callbacks = (
            "native_create",
            "native_start",
            "native_stop",
            "native_destroy",
            "link_destroy",
            "native_processing_validate",
            "native_link_prepare",
            "link_process_f32",
            "native_configuration_resolve",
            "native_configuration_visit",
            "native_configuration_destroy",
            "native_get_status",
            "native_command",
            "native_set_transmit",
            "native_clear_manual",
            "native_prepare_update",
            "native_begin_update",
            "native_accept_update",
            "native_finish_update",
            "native_destroy_update",
            "native_status_text",
            "native_processing_status_text",
            "link_observer_create",
            "link_observer_read",
            "link_observer_destroy",
            "native_service",
            "native_remote_submit",
            "channel_remote_submit",
            "remote_source",
            "remote_take",
            "remote_destroy",
            "native_quiesce",
            "channel_quiesce",
            "native_configuration_remote_options",
            "native_activation_status",
            "channel_activation_status",
        )
        header = """
#include <stdint.h>
#define URP_NATIVE_CONFIG_ABI_VERSION 4
#define URP_AST_DIRECT_CALLBACKS_ABI_VERSION 6
typedef struct {
    const void *processing_configuration;
    double receive_deemphasis_corner_hz;
} UrpNativeStationConfig;
typedef struct {
    uint32_t struct_size, abi_version;
    const char *capability_name;
CALLBACK_FIELDS
} UrpAstDescriptor;
""".replace(
            "CALLBACK_FIELDS",
            "\n".join(f"    void (*{name})(void);" for name in callbacks),
        )
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            include = directory / "usbradioplus_product.h"
            executable = directory / "probe"
            include.write_text(header.replace("VERSION 4", "VERSION 3"))
            command = [
                "cc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{directory}",
                str(ROOT / "tools/check_native_product_sdk.c"),
                "-ldl",
                "-o",
                str(executable),
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(result.returncode, 0, "ABI 3 headers must be rejected")
            self.assertIn("native radio configuration ABI 4 required", result.stderr)
            include.write_text(
                header.replace("CALLBACKS_ABI_VERSION 6", "CALLBACKS_ABI_VERSION 5")
            )
            result = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(
                result.returncode, 0, "callback ABI 5 headers must be rejected"
            )
            self.assertIn("native direct callback ABI 6 required", result.stderr)
            include.write_text(
                header[: header.index("    void (*native_configuration_resolve)")]
                + "} UrpAstDescriptor;\n"
            )
            result = subprocess.run(
                command, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(
                result.returncode,
                0,
                "headers without the remote readiness descriptor tail must be rejected",
            )
            self.assertIn("channel_activation_status", result.stderr)
            include.write_text(header)
            subprocess.run(command, capture_output=True, text=True, check=True)
            for changed, accepted in (
                ({}, True),
                ({"abi_version": "2"}, False),
                ({"struct_size": "8"}, False),
                ({"capability_name": '"wrong"'}, False),
                ({"capability_name": "NULL"}, False),
                *(({name: "NULL"}, False) for name in callbacks),
                ({"export": "missing_descriptor"}, False),
                ({"result": "NULL"}, False),
                *(
                    ({"truncated": end}, False)
                    for end in (
                        "8",
                        "offsetof(UrpAstDescriptor, native_configuration_resolve)",
                        "offsetof(UrpAstDescriptor, link_observer_destroy)",
                        "offsetof(UrpAstDescriptor, channel_activation_status)",
                    )
                ),
            ):
                with self.subTest(changed=changed):
                    values = {
                        "struct_size": "sizeof(UrpAstDescriptor)",
                        "abi_version": "1",
                        "capability_name": '"usbradioplus.product1"',
                        **{name: "stub" for name in callbacks},
                    }
                    values.update(
                        {key: value for key, value in changed.items() if key in values}
                    )
                    fixture = directory / "fixture.c"
                    fixture.write_text(
                        "#define _GNU_SOURCE\n#include <stddef.h>\n#include <string.h>\n"
                        '#include <sys/mman.h>\n#include <unistd.h>\n#include "usbradioplus_product.h"\n'
                        "static void stub(void) {}\n"
                        "const UrpAstDescriptor table = {\n"
                        + ",\n".join(
                            f".{key} = {value}" for key, value in values.items()
                        )
                        + "\n};\nconst UrpAstDescriptor *"
                        + changed.get("export", "usbradioplus_product_descriptor_v1")
                        + "(void) { "
                        + (
                            "const size_t size = " + changed["truncated"] + ";\n"
                            "const size_t page = (size_t)sysconf(_SC_PAGESIZE);\n"
                            "char *memory = mmap(NULL, 2 * page, PROT_READ | PROT_WRITE,\n"
                            "MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);\n"
                            "if (memory == MAP_FAILED || mprotect(memory + page, page, PROT_NONE)) _exit(90);\n"
                            "UrpAstDescriptor *short_table = (void *)(memory + page - size);\n"
                            "memcpy(short_table, &table, size);\n"
                            "short_table->struct_size = (uint32_t)size;\nreturn short_table;"
                            if "truncated" in changed
                            else "return " + changed.get("result", "&table") + ";"
                        )
                        + " }\n"
                    )
                    subprocess.run(
                        [
                            "cc",
                            "-std=c11",
                            "-shared",
                            "-fPIC",
                            str(fixture),
                            "-o",
                            str(directory / "libusbradioplus_product.so.1"),
                        ],
                        capture_output=True,
                        text=True,
                        check=True,
                    )
                    result = subprocess.run(
                        [str(executable)],
                        env=dict(os.environ, LD_LIBRARY_PATH=work),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode, 0 if accepted else 1, result.stderr
                    )

    def test_quality_image_supplies_product_speech_peer_linker(self):
        dockerfile = (ROOT / "containers/quality.Dockerfile").read_text()
        verification = (ROOT / ".github/workflows/images.yml").read_text()
        self.assertIn("libsystemd-dev", dockerfile.split())
        self.assertIn("dpkg-query -W libsystemd-dev", verification)
        self.assertIn("pkg-config --variable=libdir libsystemd", verification)
        # Run the actual image shell fragment on both matching and distinct files.
        probe = verification.split(
            "systemd_libdir=$(pkg-config --variable=libdir libsystemd) &&", 1
        )[1].split("dpkg-query -W libsensors5", 1)[0] + " true"
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp) / "libsystemd.so.0"
            link = Path(temp) / "libsystemd.so"
            runtime.touch()
            for state in ("missing", "unrelated", "matched"):
                with self.subTest(state=state):
                    if state == "unrelated":
                        link.touch()
                    elif state == "matched":
                        link.unlink()
                        link.symlink_to(runtime.name)
                    result = subprocess.run(
                        ["sh", "-c", probe],
                        env={"PATH": os.environ["PATH"], "systemd_libdir": temp},
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode == 0, state == "matched", result.stderr)

    def test_image_supplies_site_adapter_dependencies(self):
        dockerfile = (ROOT / "containers/quality.Dockerfile").read_text()
        verification = (ROOT / ".github/workflows/images.yml").read_text()
        for package in ("libsensors-dev", "libsensors5", "libgpiod-dev", "libgpiod3"):
            self.assertIn(package, dockerfile)
            self.assertIn(package, verification)
        for header in ("/usr/include/sensors/sensors.h", "/usr/include/gpiod.h"):
            self.assertIn(header, verification)
        self.assertIn("0.1.0~alpha35-1.deb13", verification)

    def test_image_rejects_pre_alpha35_runtime_and_development_packages(self):
        source = (ROOT / ".github/workflows/images.yml").read_text()
        checks = re.findall(
            r"(?m)^ *dpkg --compare-versions .*libusbradioplus-product[^\n]+", source
        )
        self.assertEqual(len(checks), 2)
        script = """
dpkg-query() {
    case "${@: -1}" in
        libusbradioplus-product1) printf '%s' "$TEST_RUNTIME";;
        libusbradioplus-product-dev) printf '%s' "$TEST_DEVELOPMENT";;
        *) return 1;;
    esac
}
""" + "\n".join(checks).rstrip().removesuffix("&&")
        for runtime, development, accepted in (
            (33, 35, False),
            (35, 33, False),
            (34, 35, False),
            (35, 34, False),
            (34, 34, False),
            (35, 35, True),
            (36, 36, True),
        ):
            with self.subTest(runtime=runtime, development=development):
                result = subprocess.run(
                    ["bash", "-ec", script],
                    env=dict(
                        os.environ,
                        TEST_RUNTIME=f"0.1.0~alpha{runtime}-1.deb13",
                        TEST_DEVELOPMENT=f"0.1.0~alpha{development}-1.deb13",
                    ),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, accepted, result.stderr)

    def test_image_verification_shell(self):
        source = (ROOT / ".github/workflows/images.yml").read_text()
        script = source.split('"$IMAGE" sh -c \'\n', 1)[1].split("\n          '\n", 1)[
            0
        ]
        subprocess.run(
            ["shellcheck", "--shell=sh", "-"],
            input=textwrap.dedent(script),
            text=True,
            check=True,
        )

    def test_image_iax_probe_requires_the_installed_abi2_library(self):
        source = (ROOT / ".github/workflows/images.yml").read_text()
        probe = source.split("            pkg-config --exists rptadv_iax2 &&\n", 1)[
            1
        ].split("            jq --version &&\n", 1)[0]
        tools = """
pkg-config() {
    case "$1" in
        --variable=abi_version) printf '%s\\n' "$TEST_ABI" ;;
        --variable=libdir) printf '%s\\n' "$TEST_LIBDIR" ;;
        *) return 1 ;;
    esac
}
"""
        for abi, available, accepted in (
            (2, True, True),
            (1, True, False),
            (2, False, False),
        ):
            with (
                self.subTest(abi=abi, available=available),
                tempfile.TemporaryDirectory() as work,
            ):
                root = Path(work)
                header = root / "rptadv_iax2_client.h"
                header.touch()
                if available:
                    (root / "librptadviax2.so.2").touch()
                script = (
                    probe.replace(
                        "/usr/include/rptadv_iax2/rptadv_iax2_client.h", str(header)
                    )
                    .rstrip()
                    .removesuffix("&&")
                )
                result = subprocess.run(
                    ["bash", "-ec", tools + script],
                    env=dict(os.environ, TEST_ABI=str(abi), TEST_LIBDIR=work),
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode == 0, accepted, result.stderr)

    def test_controller_download_route_selects_released_owners_and_providers(self):
        source = (
            ROOT / ".github/actions/install-shared-dependencies/action.yml"
        ).read_text()
        route = source.split("        download rate_adjusting_pcm_ring", 1)[1].split(
            '        if [[ "$INSTALL_PACKAGES" == true ]]; then', 1
        )[0]
        script = (
            "set -euo pipefail\n"
            'download() { printf "%s\\n" "$*" >> "$DOWNLOAD_LOG"; }\n'
            "download rate_adjusting_pcm_ring " + textwrap.dedent(route)
        )
        with tempfile.TemporaryDirectory() as work:
            log = Path(work) / "downloads.log"
            result = subprocess.run(
                ["bash", "-c", script],
                env=dict(os.environ, DOWNLOAD_LOG=str(log)),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = {
                "rate_adjusting_pcm_ring v3.0.0-alpha2 librate-adjusting-pcm-ring3",
                "rate_adjusting_pcm_ring v3.0.0-alpha2 librate-adjusting-pcm-ring3-dev",
                "rptadv-samplerate-adapter v0.2.0-alpha1 librptadv-samplerate-adapter2",
                "rptadv-samplerate-adapter v0.2.0-alpha1 librptadv-samplerate-adapter-dev",
                "librptadviax2 v0.1.0-alpha5 librptadv-iax2-client1",
                "librptadviax2 v0.1.0-alpha5 librptadv-iax2-client-dev",
            }
            for repository, tag, runtime, development in (
                (
                    "librptadvradio",
                    "v0.1.0-alpha.10",
                    "librptadvradio5",
                    "librptadvradio-dev",
                ),
                (
                    "rptadv-gpio-adapter",
                    "v0.1.0-alpha.4",
                    "librptadv-gpio-adapter1",
                    "librptadv-gpio-adapter-dev",
                ),
                (
                    "librptadvsquelch",
                    "v0.1.0-alpha.3",
                    "librptadvsquelch2",
                    "librptadvsquelch-dev",
                ),
                (
                    "librptadvctcss",
                    "v0.1.0-alpha.3",
                    "librptadvctcss2",
                    "librptadvctcss-dev",
                ),
                (
                    "librptadvdtmf",
                    "v0.1.0-alpha.5",
                    "librptadvdtmf1",
                    "librptadvdtmf-dev",
                ),
                *(
                    (
                        f"librptadv{name}",
                        "v0.1.0-alpha.2",
                        f"librptadv{name}1",
                        f"librptadv{name}-dev",
                    )
                    for name in (
                        "dcs",
                        "signaling",
                        "tone",
                        "morse",
                        "template",
                    )
                ),
                (
                    "librptadvschedule",
                    "v0.1.0-alpha.1",
                    "librptadvschedule1",
                    "librptadvschedule-dev",
                ),
            ):
                expected.add(f"{repository} {tag} {runtime}")
                expected.add(f"{repository} {tag} {development}")
            actual = log.read_text().splitlines()
            self.assertEqual(len(actual), len(expected))
            self.assertEqual(set(actual), expected)

    def test_image_checks_new_owner_and_provider_sonames(self):
        source = (ROOT / ".github/workflows/images.yml").read_text()
        for package, pc_name, soname in (
            ("librptadvradio5", "rptadvradio", "librptadvradio.so.5"),
            (
                "librptadv-gpio-adapter1",
                "rptadv_gpio_adapter",
                "librptadv_gpio_adapter.so.1",
            ),
        ):
            with self.subTest(package=package):
                self.assertIn(package, source)
                self.assertIn(f"pkg-config --exists {pc_name}", source)
                self.assertIn(soname, source)
        self.assertIn('pkg-config --variable=abi_version rptadvradio)" = 5', source)

        components = (
            "squelch",
            "ctcss",
            "dcs",
            "signaling",
            "tone",
            "morse",
            "dtmf",
            "template",
            "schedule",
        )
        match = re.search(
            r"for component in ([^;]+); do\n(.*?)\n            done &&",
            source,
            re.DOTALL,
        )
        self.assertIsNotNone(match, "provider image-verification loop missing")
        self.assertEqual(match.group(1).split(), list(components))
        script = (
            "set -eu\n"
            'dpkg-query() { printf "%s\\n" "$@" >> "$PACKAGE_LOG"; }\n'
            'pkg-config() { case "$1" in --exists) return 0;; '
            '--variable=abi_version) case "$2" in '
            'rptadvsquelch|rptadvctcss) printf "%s" "${ABI2:-2}";; '
            "*) printf 1;; esac;; "
            '--variable=libdir) printf "%s" "$LIBDIR";; esac; }\n'
            + textwrap.dedent(match.group(0)).removesuffix(" &&")
        )
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            for name in components:
                abi = 2 if name in ("squelch", "ctcss") else 1
                (directory / f"librptadv{name}.so.{abi}").touch()
            log = directory / "packages.log"
            environment = dict(os.environ, LIBDIR=str(directory), PACKAGE_LOG=str(log))
            result = subprocess.run(
                ["bash", "-c", script],
                env=environment,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                set(log.read_text().splitlines()) - {"-W"},
                {
                    package
                    for name in components
                    for package in (
                        f"librptadv{name}{2 if name in ('squelch', 'ctcss') else 1}",
                        f"librptadv{name}-dev",
                    )
                },
            )
            result = subprocess.run(
                ["bash", "-c", script],
                env=dict(environment, ABI2="1"),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(
                result.returncode, 0, "ABI 1 must fail for ABI 2 providers"
            )
            (directory / "librptadvmorse.so.1").unlink()
            result = subprocess.run(
                ["bash", "-c", script],
                env=environment,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
