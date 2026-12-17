"""Focused verification and its containers preserve execution boundaries."""

import importlib.util
import json
import os
import subprocess
import runpy
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/focused-tests.yml"
LAUNCHER = Path(__file__).resolve().with_name("run-in-quality-container.sh")


class FocusedCoverage(unittest.TestCase):
    def test_integration_uses_make_sdk_scope_and_preserves_failure(self):
        source = WORKFLOW.read_text()
        scripts = []
        for name in ("Validate selection", "Run selected verification"):
            step = source.split(f"      - name: {name}\n", 1)[1]
            step = step.split("      - ", 1)[0]
            scripts.append(textwrap.dedent(step.split("        run: |\n", 1)[1]))
        for status in (0, 37):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                make = root / "make"
                make.write_text(
                    '#!/bin/sh\nprintf "%s\\n" "$*" >> "$MAKE_LOG"\n'
                    'printf "%s\\n" "${RPT_ADVANCED_LIBDIR-unset}" >> "$SDK_LOG"\n'
                    'exit "$MAKE_STATUS"\n'
                )
                make.chmod(0o755)
                cargo = root / "cargo"
                cargo.write_text("#!/bin/sh\nexit 99\n")
                cargo.chmod(0o755)
                result = subprocess.run(
                    ["bash", "-c", "\n".join(scripts)],
                    cwd=root,
                    env=dict(
                        os.environ,
                        PATH=f"{root}:{os.environ['PATH']}",
                        CODE_REF="a" * 40,
                        CHECK="integration",
                        PACKAGE="rpt-advanced-core",
                        TEST_FILTER="",
                        RPT_ADVANCED_LIBDIR="/installed/sdk",
                        MAKE_LOG=str(root / "make.log"),
                        SDK_LOG=str(root / "sdk.log"),
                        MAKE_STATUS=str(status),
                    ),
                    check=False,
                )
                self.assertEqual(result.returncode, status)
                self.assertEqual((root / "make.log").read_text().strip(), "integration")
                self.assertEqual((root / "sdk.log").read_text().strip(), "unset")

    def test_failed_selected_tests_still_report_and_remain_failed(self):
        source = WORKFLOW.read_text()
        self.assertIn("|| test_status=$?", source)
        self.assertLess(
            source.index("|| test_status=$?"),
            source.index("cargo llvm-cov report --release"),
        )
        self.assertLess(
            source.index("cargo llvm-cov report --release"),
            source.index('exit "$test_status"'),
        )

    def test_coverage_is_selectable_and_retains_its_report(self):
        source = WORKFLOW.read_text()
        for required in [
            "options: [tests, preflight, rustdoc, coverage, integration]",
            "if: always() && inputs.check == 'coverage'",
            "build/coverage/focused.json",
        ]:
            self.assertTrue(required in source, required)

    def test_changed_adapter_packages_can_be_measured_separately(self):
        source = WORKFLOW.read_text()
        for package in [
            "rptadv-jitter-adapter",
            "rptadv-file-adapter",
            "rptadv-speech-adapter",
        ]:
            self.assertEqual(source.count(package), 2)

    def test_coverage_uses_one_instrumented_generation_and_selected_tests(self):
        source = WORKFLOW.read_text()
        for required in [
            "export RUSTUP_TOOLCHAIN=nightly-2025-06-24",
            'export CARGO_LLVM_COV_TARGET_DIR="$CARGO_TARGET_DIR"',
            "llvm-cov show-env --branch --export-prefix",
            'cargo test --locked --release -p "$PACKAGE" "$TEST_FILTER"',
        ]:
            self.assertTrue(required in source, required)


class ContainerSocket(unittest.TestCase):
    def test_host_docker_socket_requires_explicit_boolean_opt_in(self):
        for value in (None, "0", "1", "yes"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                workspace = root / "workspace with spaces"
                workspace.mkdir()
                docker = root / "docker"
                docker.write_text(
                    '#!/bin/sh\nprintf "%s\\n" "$*" >> "$DOCKER_LOG"\n'
                    'case "$1 $2" in\n'
                    '  "container ls") exit 0 ;;\n'
                    '  "image inspect") printf "%s\\n" sha256:fixture ;;\n'
                    '  "run --rm") printf "%s\\n" "$@" > "$RUN_LOG" ;;\n'
                    "  *) exit 81 ;;\nesac\n"
                )
                docker.chmod(0o755)
                env = dict(
                    os.environ,
                    PATH=f"{root}{os.pathsep}{os.environ['PATH']}",
                    RPTADV_CONTAINER_PULL="0",
                    DOCKER_LOG=str(root / "docker.log"),
                    RUN_LOG=str(root / "run.log"),
                )
                env.pop("RPTADV_CONTAINER_DOCKER_SOCKET", None)
                if value is not None:
                    env["RPTADV_CONTAINER_DOCKER_SOCKET"] = value
                result = subprocess.run(
                    ["sh", str(LAUNCHER), "quality:test", str(workspace), "true"],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if value == "yes":
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("must be 0 or 1", result.stderr)
                    self.assertFalse((root / "docker.log").exists())
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                args = (root / "run.log").read_text().splitlines()
                socket = "/var/run/docker.sock:/var/run/docker.sock"
                self.assertEqual(args.count(socket), int(value == "1"))
                if value == "1":
                    self.assertEqual(args[args.index(socket) - 1], "--volume")
                self.assertIn(f"{workspace}:/workspace", args)
                self.assertEqual(args[-2:], ["quality:test", "true"])


class LoopbackApiCoverage(unittest.TestCase):
    def test_runner_wiring_keeps_the_exact_reviewers_networkless(self):
        tools = WORKFLOW.parents[2] / "tools"
        common = (tools / "loopback-quality-container.sh").read_text()
        self.assertIn("--pull never --network none", common)
        for name in ("turn", "echo", "sa818"):
            runner = (tools / f"run-{name}-quality-container.sh").read_text()
            self.assertEqual(runner.count("stage_loopback_api "), 1)
            if name == "turn":
                self.assertIn("/fixture/api-entrypoint /usr/bin/python3", runner)
                self.assertIn("--entrypoint /fixture/api-entrypoint", runner)
                self.assertIn("create_loopback_systemd_container", runner)
            else:
                self.assertEqual(runner.count("/fixture/api-entrypoint"), 1)
        turn = (tools / "run-turn-quality-container.sh").read_text()
        self.assertIn('else\n\tset -- --entrypoint /usr/bin/python3', turn)

    def test_entrypoint_provisions_only_staged_split_and_fails_closed_on_linkage(self):
        tools = WORKFLOW.parents[2] / "tools"
        entrypoint = (tools / "loopback-api-entrypoint.sh").read_text()
        for variant in ("legacy", "valid", "missing-library", "wrong-provider", "wrong-rule"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                staged = root / "rpt-advanced-api.sysusers"
                if variant != "legacy":
                    rule = 'u rpt-advanced-api - "RPT Advanced controller API" /nonexistent /usr/sbin/nologin'
                    staged.write_text((rule if variant != "wrong-rule" else "g unapproved -") + "\n")
                provider = "/fixture/sdk/usr/lib/x86_64-linux-gnu/librptadvcontrollerapi.so.1"
                if variant == "wrong-provider":
                    provider = "/usr/lib/librptadvcontrollerapi.so.1"
                elif variant == "missing-library":
                    provider = "not found"
                mocks = r"""
getent() { test "$1" = group; }
useradd() { printf '%s\n' "$*" >> "$MOCK_ROOT/accounts"; }
ldd() { printf 'librptadvcontrollerapi.so.1 => %s (0x0)\n' "$MOCK_PROVIDER"; }
"""
                program = entrypoint.replace("set -eu", "set -eu\n" + mocks, 1).replace(
                    "/fixture/rpt-advanced-api.sysusers", str(staged))
                result = subprocess.run(
                    ["sh", "-c", program, "entrypoint", "printf", "%s", "existing-reviewer"],
                    env=dict(os.environ, MOCK_ROOT=str(root), MOCK_PROVIDER=provider),
                    text=True, capture_output=True, check=False,
                )
                valid = variant in ("legacy", "valid")
                self.assertEqual(result.returncode == 0, valid, result.stderr)
                self.assertEqual("existing-reviewer" in result.stdout, valid)
                accounts = root / "accounts"
                if variant in ("legacy", "wrong-rule"):
                    self.assertFalse(accounts.exists())
                else:
                    self.assertEqual([line.split()[-1] for line in accounts.read_text().splitlines()],
                                     ["rpt-advanced", "rpt-advanced-api"])

    def test_split_stages_verified_binary_rule_and_readable_python_helper(self):
        tools = WORKFLOW.parents[2] / "tools"
        helper = tools / "loopback-quality-container.sh"
        runner = tools / "run-echo-quality-container.sh"
        program = r"""
set -eu
. "$STAGING_HELPER"
test() {
  case "${2-}" in
    /usr/bin/rpt-advanced-api) set -- "$1" "$WORK_ROOT/real-api";;
  esac
  command test "$@"
}
dpkg() {
  case "$1" in
    --verify) return "${VERIFY_STATUS:-0}" ;;
    --print-architecture) printf 'amd64\n';;
    *) command dpkg "$@";;
  esac
}
dpkg-query() {
  case "$2" in
    '-f=${db:Status-Abbrev}') printf 'ii ';;
    '-f=${Version}') printf '0.1.0~alpha3-1';;
    '-f=${Architecture}') printf 'amd64';;
    /*) printf 'rpt-advanced-api: %s' "$2";;
    *) exit 97;;
  esac
}
install() {
  case "$2" in
    /usr/bin/rpt-advanced-api) set -- "$1" "$WORK_ROOT/real-api" "$3";;
    /usr/lib/sysusers.d/rpt-advanced-api.conf) set -- "$1" "$WORK_ROOT/real-rule" "$3";;
  esac
  command install "$@"
}
sha256sum() { command sha256sum "$WORK_ROOT/real-api"; }
stage_loopback_api "$WORK_ROOT/out"
"""
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "debian").mkdir()
            (root / "tests").mkdir()
            (root / "tests/api_fixture.py").write_text("tracked fixture")
            binary = root / "real-api"
            binary.write_bytes(b"signed fixture")
            binary.chmod(0o755)
            (root / "real-rule").write_text("shipped rule")
            control = root / "debian/control"
            env = dict(os.environ, WORK_ROOT=work, STAGING_HELPER=str(helper))
            def run(extra=None):
                return subprocess.run(["bash", "-c", program, str(runner)], cwd=root,
                                      env=env | (extra or {}), text=True,
                                      capture_output=True, check=False)

            control.write_text("Package: rpt-advanced\nDepends: libc6\n")
            self.assertEqual(run().returncode, 0)
            self.assertFalse((root / "out/usr/bin/rpt-advanced-api").exists())
            floor = "Depends: rpt-advanced-api (>= 0.1.0~alpha3-1)\n"
            control.write_text(f"Package: rpt-advanced\n{floor}")
            self.assertNotEqual(run({"VERIFY_STATUS": "1"}).returncode, 0)
            self.assertFalse((root / "out/usr/bin/rpt-advanced-api").exists())
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "out/usr/bin/rpt-advanced-api").read_bytes(), binary.read_bytes())
            self.assertEqual((root / "out/fixture/rpt-advanced-api.sysusers").read_text(), "shipped rule")
            self.assertEqual((root / "out" / work.lstrip("/") / "tests/api_fixture.py").read_text(),
                             "tracked fixture")


class FullCoverage(unittest.TestCase):
    def test_amd64_only_opt_in_keeps_coverage_required(self):
        text = WORKFLOW.with_name("quality.yml").read_text()
        self.assertRegex(
            text,
            r"(?m)^      amd64_suite_in_coverage:\n"
            r"        description: [^\n]+\n"
            r"        type: boolean\n        required: false\n        default: false$",
        )
        platforms = text.split("\n  platforms:\n", 1)[1].split("\n  coverage:\n", 1)[0]
        self.assertIn("arch: [amd64, arm64]", platforms)
        step = platforms.split("      - name: Build, test, and stage installation", 1)[1]
        step = step.split("      # Check the source archive", 1)[0]
        command = " ".join(step.split("          command: >-\n", 1)[1].split())
        selector = (
            "${{ inputs.amd64_suite_in_coverage && matrix.arch == 'amd64' "
            "&& 'platform-release-verify' || 'platform-verify' }}"
        )
        self.assertEqual(command.count(selector), 1)
        for arch, optimized, target in (
            ("amd64", True, "platform-release-verify"),
            ("amd64", False, "platform-verify"),
            ("arm64", True, "platform-verify"),
            ("arm64", False, "platform-verify"),
        ):
            with self.subTest(arch=arch, optimized=optimized):
                result = subprocess.run(
                    [
                        "sh", "-ec",
                        "make() { printf '%s\\n' \"$*\"; }; " + command.replace(selector, target),
                    ],
                    env=os.environ | {"RPTADV_USE_MANAGED_PHONE_FIXTURES": "false"},
                    text=True, capture_output=True, check=True,
                )
                self.assertEqual(result.stdout.splitlines(), [f"--assume-old=distcheck {target}"])
        coverage, required = text.split("\n  coverage:\n", 1)[1].split("\n  required:\n", 1)
        self.assertIn("            make coverage\n", coverage)
        self.assertIn("needs: [independent, platforms, coverage]", required)
        self.assertIn("COVERAGE: ${{ needs.coverage.result }}", required)
        self.assertIn('test "$COVERAGE" = success', required)


class SignedTurnRunner(unittest.TestCase):
    """Mock only; success here does not prove hosted systemd or the signed worker."""

    @classmethod
    def setUpClass(cls):
        cls.path = WORKFLOW.parents[2] / "tools/run-turn-with-signed-systemd.py"
        spec = importlib.util.spec_from_file_location("signed_turn", cls.path)
        cls.driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.driver)

    def test_requires_real_pid1_root_and_only_loopback(self):
        for comm, interfaces, uid, expected in (
            ("bash", ["lo"], 0, "actual systemd PID 1"),
            ("systemd", ["lo", "eth0"], 0, "loopback-only guest"),
            ("systemd", ["lo"], 1000, "loopback-only guest"),
            ("systemd", ["lo"], 0, None),
        ):
            with (
                self.subTest(comm=comm, interfaces=interfaces, uid=uid),
                patch.object(Path, "read_text", return_value=comm + "\n"),
                patch.object(os, "listdir", return_value=interfaces),
                patch.object(os, "geteuid", return_value=uid),
            ):
                if expected:
                    with self.assertRaisesRegex(RuntimeError, expected):
                        self.driver.require_systemd()
                else:
                    self.driver.require_systemd()
        with (
            patch.object(Path, "read_text", return_value="bash"),
            self.assertRaisesRegex(RuntimeError, "actual systemd PID 1"),
        ):
            runpy.run_path(str(self.path), run_name="__main__")

    def test_dispatches_existing_relay_and_exact_product_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.py"
            calls = root / "calls"
            fixture.write_text(
                "def inside(*args):\n"
                f"    with open({str(calls)!r}, 'a') as log:\n"
                "        log.write(' '.join(args) + '\\n')\n"
            )
            argv = [str(fixture), "coturn", "relay", "reviewer", "standalone", "native"]
            with (
                patch.object(self.driver, "require_systemd"),
                patch.dict(os.environ, {"RPTADV_TURN_COVERAGE_DIRECTORY": directory}),
                patch.object(subprocess, "run") as run,
                patch.object(self.driver, "product") as product,
                redirect_stdout(StringIO()) as output,
            ):
                self.driver.main(argv)
                run.assert_called_once()
                command = run.call_args.args[0]
                self.assertEqual(command, [sys.executable, "-B", str(self.path), "--product", *argv])
                self.assertEqual(run.call_args.kwargs["timeout"], 90)
                self.assertTrue(run.call_args.kwargs["check"])
                self.assertEqual(
                    run.call_args.kwargs["env"]["LLVM_PROFILE_FILE"],
                    str(root / "product/product-turn-%p-%m.profraw"),
                )
                self.assertIn("PRODUCT_REAL_SIGNED_WEBRTC_COTURN_PASS", output.getvalue())
                self.driver.main(["--product", *argv])
                product.assert_called_once()
                self.assertEqual(product.call_args.args[1:], ("coturn", "reviewer", "standalone", "native"))
            self.assertEqual(calls.read_text().splitlines(), ["coturn relay"])

    def test_signed_socket_identity_and_ephemeral_credential_lifetime(self):
        for outcome, expected in (
            ("valid", None),
            ("regular-file", "owner or permissions"),
            ("wrong-mode", "owner or permissions"),
            ("wrong-owner", "owner or permissions"),
            ("missing-listener", "not owned by systemd PID 1"),
            ("wrong-pid", "not owned by systemd PID 1"),
            ("review-failure", "review did not pass"),
        ):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                generated = root / "generated"
                generated.mkdir()
                (generated / "tls.credentials").write_text("12345:fixture\nsynthetic-test-only\n")
                (generated / "ca.der").write_bytes(b"synthetic-ca")
                load = root / "credentials"
                dropin = root / "dropin"
                listener = MagicMock(spec=Path)
                listener.__str__.return_value = "/run/worker.sock"
                listener.stat.return_value = SimpleNamespace(
                    st_mode=(stat.S_IFREG if outcome == "regular-file" else stat.S_IFSOCK)
                    | (0o666 if outcome == "wrong-mode" else 0o600),
                    st_uid=2 if outcome == "wrong-owner" else 1,
                )
                pid = 2 if outcome == "wrong-pid" else 1
                listing = f'u_str LISTEN 0 4096 {listener} 1 * 0 users:(("systemd",pid={pid},fd=2))\n'
                if outcome == "missing-listener":
                    listing = ""
                visits = []

                @contextmanager
                def coturn(*args, **kwargs):
                    self.assertEqual(args, ("coturn",))
                    self.assertEqual(kwargs, {"tcp_peer": False})
                    visits.append("relay-open")
                    try:
                        yield generated
                    finally:
                        visits.append("relay-closed")

                def review(turnserver, reviewer, standalone, native):
                    self.assertEqual((turnserver, reviewer, standalone, native),
                                     ("coturn", "reviewer", "standalone", "native"))
                    with fixture.serve_coturn(turnserver, tcp_peer=False):
                        visits.append("review")
                        self.assertEqual(stat.S_IMODE(load.stat().st_mode), 0o700)
                        files = sorted(load.iterdir())
                        self.assertEqual([file.name for file in files], [
                            "rpt-advanced.tls.turn-fixture-ca", "rpt-advanced.turn.fixture"
                        ])
                        self.assertTrue(all(stat.S_IMODE(file.stat().st_mode) == 0o400 for file in files))
                        self.assertEqual(files[0].read_bytes(), b"synthetic-ca")
                        self.assertEqual(json.loads(files[1].read_text()), {
                            "expires_unix": 12345, "password": "synthetic-test-only",
                            "server": "127.0.0.1:5349", "tls_issuer": "turn-fixture-ca",
                            "tls_name": "localhost", "transport": "tls", "username": "12345:fixture",
                        })
                        self.assertCountEqual(
                            (dropin / "50-ci-turn-fixture.conf").read_text().splitlines(),
                            ["[Service]", *(f"LoadCredential={file.name}:{file}" for file in files)],
                        )
                        if outcome == "review-failure":
                            raise RuntimeError("review did not pass")

                fixture = SimpleNamespace(serve_coturn=coturn, product_inside=review)
                with (
                    patch.object(self.driver, "LOAD", load),
                    patch.object(self.driver, "Path", return_value=dropin),
                    patch.object(self.driver, "SOCKET_PATH", listener),
                    patch.object(self.driver.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=1)),
                    patch.object(subprocess, "check_output", return_value=listing),
                    patch.object(subprocess, "run") as commands,
                ):
                    if expected:
                        with self.assertRaisesRegex(RuntimeError, expected):
                            self.driver.product(fixture, "coturn", "reviewer", "standalone", "native")
                    else:
                        self.driver.product(fixture, "coturn", "reviewer", "standalone", "native")
                    self.assertEqual(
                        [call.args[0] for call in commands.call_args_list],
                        [["systemctl", "daemon-reload"], ["systemctl", "start", self.driver.SOCKET],
                         ["systemctl", "stop", self.driver.SOCKET]],
                    )
                self.assertEqual(visits[0], "relay-open")
                self.assertEqual(visits[-1], "relay-closed")
                self.assertEqual("review" in visits, outcome in {"valid", "review-failure"})


if __name__ == "__main__":
    unittest.main()
