"""Focused verification and its containers preserve execution boundaries."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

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
        self.assertIn(
            "          command: make --assume-old=distcheck "
            "${{ inputs.amd64_suite_in_coverage && matrix.arch == 'amd64' "
            "&& 'platform-release-verify' || 'platform-verify' }}",
            platforms,
        )
        coverage, required = text.split("\n  coverage:\n", 1)[1].split("\n  required:\n", 1)
        self.assertIn("            make coverage\n", coverage)
        self.assertIn("needs: [independent, platforms, coverage]", required)
        self.assertIn("COVERAGE: ${{ needs.coverage.result }}", required)
        self.assertIn('test "$COVERAGE" = success', required)


if __name__ == "__main__":
    unittest.main()
