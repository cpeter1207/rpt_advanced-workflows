"""Verify quality launcher arguments and TURN profile collection with mocked Docker."""

import fcntl
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("run-in-quality-container.sh")
TURN_SCRIPT = SCRIPT.with_name("run-turn-quality-container.sh")


class LauncherTests(unittest.TestCase):
    def run_launcher(
        self, profile="constrained", socket="0", pull="1", result=0, locked=False
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docker = root / "docker"
            docker.write_text("""#!/usr/bin/python3
import json, os, sys
with open(os.environ["CAPTURE"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args[:2] == ["image", "pull"]:
    print("Digest: sha256:" + "a" * 64)
if args and args[0] == "run":
    open(args[args.index("--cidfile") + 1], "w").write("test-owned-container")
    sys.exit(int(os.environ["RESULT"]))
""")
            docker.chmod(0o755)
            capture = root / "capture"
            lock_dir = root / ".cache/rpt-advanced"
            lock_dir.mkdir(parents=True)
            lock = (lock_dir / "constrained.lock").open("w")
            self.addCleanup(lock.close)
            if locked:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            env = dict(
                os.environ,
                HOME=str(root),
                PATH=f"{root}:/usr/bin:/bin",
                CAPTURE=str(capture),
                RESULT=str(result),
                RPTADV_CONTAINER_PROFILE=profile,
                RPTADV_CONTAINER_DOCKER_SOCKET=socket,
                RPTADV_CONTAINER_PULL=pull,
            )
            completed = subprocess.run(
                [
                    "sh",
                    str(SCRIPT),
                    "example:latest",
                    str(root),
                    "printf",
                    "one argument",
                ],
                env=env,
                check=False,
                text=True,
                capture_output=True,
            )
            calls = (
                [json.loads(x) for x in capture.read_text().splitlines()]
                if capture.exists()
                else []
            )
            return completed, calls

    def test_constrained_limits_and_serial_work_are_enforced(self):
        completed, calls = self.run_launcher()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        args = next(c for c in calls if c[0] == "run")
        for flag, value in [
            ("--cpus", "1"),
            ("--memory", "1536m"),
            ("--memory-swap", "1536m"),
            ("--pids-limit", "256"),
        ]:
            self.assertIn(flag, args)
            self.assertEqual(args[args.index(flag) + 1], value)
        for item in ["CARGO_BUILD_JOBS=1", "RUST_TEST_THREADS=1", "OMP_NUM_THREADS=1"]:
            self.assertIn(item, args)
        self.assertIn("RPTADV_QUALITY_IMAGE=example:latest@sha256:" + "a" * 64, args)
        image_index = next(
            i for i, a in enumerate(args) if a.startswith("example:latest@sha256:")
        )
        self.assertEqual(
            args[image_index + 1 :],
            [
                "timeout",
                "--signal=TERM",
                "--kill-after=15s",
                "20m",
                "printf",
                "one argument",
            ],
        )
        self.assertIn(["container", "rm", "--force", "test-owned-container"], calls)
        self.assertTrue(any(c[:2] == ["image", "pull"] for c in calls))

    def test_default_profile_preserves_unlimited_command(self):
        completed, calls = self.run_launcher("default")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        args = next(c for c in calls if c[0] == "run")
        self.assertNotIn("--memory", args)
        self.assertEqual(args[-2:], ["printf", "one argument"])

    def test_allocator_thresholds_are_constrained_only(self):
        for profile in ("constrained", "default"):
            with self.subTest(profile=profile):
                completed, calls = self.run_launcher(profile)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                args = next(c for c in calls if c[0] == "run")
                for setting in (
                    "MALLOC_MMAP_THRESHOLD_=131072",
                    "MALLOC_TRIM_THRESHOLD_=131072",
                ):
                    self.assertEqual(setting in args, profile == "constrained")

    def test_invalid_profile_fails_before_docker(self):
        completed, calls = self.run_launcher("typo")
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(calls, [])

    def test_constrained_disallows_docker_socket(self):
        completed, calls = self.run_launcher(socket="1")
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(calls, [])

    def test_constrained_requires_fresh_pull(self):
        completed, calls = self.run_launcher(pull="0")
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(calls, [])

    def test_concurrent_constrained_run_is_rejected(self):
        completed, calls = self.run_launcher(locked=True)
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(calls, [])

    def test_failure_propagates_and_cleans_own_container(self):
        completed, calls = self.run_launcher(result=124)
        self.assertEqual(completed.returncode, 124)
        self.assertIn(["container", "rm", "--force", "test-owned-container"], calls)


class TurnProfileTests(unittest.TestCase):
    def run_turn(self, profile_state="complete"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "output"
            output.mkdir()
            docker = root / "docker"
            docker.write_text("""#!/usr/bin/python3
import os
import shutil
import sys
from pathlib import Path

root = Path(os.environ["MOCK_TURN_CONTAINER"])
args = sys.argv[1:]
command = args[:2]

def location(spec):
    prefix = "test-turn:"
    return root / spec[len(prefix):].lstrip("/") if spec.startswith(prefix) else Path(spec)

if command == ["container", "inspect"]:
    print("sha256:test-quality-image")
elif command == ["container", "create"]:
    pattern, = (a.split("=", 1)[1] for a in args if a.startswith("LLVM_PROFILE_FILE="))
    (root / "profile-path").write_text(pattern)
    directory = next(
        (
            a.split("=", 1)[1]
            for a in args
            if a.startswith("RPTADV_TURN_COVERAGE_DIRECTORY=")
        ),
        "",
    )
    (root / "coverage-directory").write_text(directory)
    print("test-turn")
elif command == ["container", "cp"]:
    original, destination = args[2:]
    source, target = location(original), location(destination)
    if source.is_dir():
        if target.is_dir() and not original.endswith("/."):
            target /= source.name
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        shutil.copyfile(source, target)
elif command == ["container", "start"]:
    pattern = (root / "profile-path").read_text()
    state = os.environ["TURN_PROFILE_STATE"]
    if state == "partial":
        directory = (root / "coverage-directory").read_text()
        name = (
            f"{directory}/webrtc-relay-udp.profraw"
            if directory else pattern.replace("%p", "101")
        )
        (root / name.lstrip("/")).write_bytes(b"udp fixture")
    elif state != "missing":
        for pid, content in (("101", b"udp fixture"), ("102", b"tcp fixture")):
            profile = root / pattern.replace("%p", pid).lstrip("/")
            profile.write_bytes(content if state == "complete" else b"")
elif command not in (["container", "ls"], ["container", "rm"]):
    raise SystemExit(f"unexpected Docker command: {args}")
""")
            docker.chmod(0o755)
            for name, script in {
                "apt-get": (
                    'for arg; do case "$arg" in Dir::Cache::archives=*) '
                    'touch "${arg#*=}/coturn.deb";; esac; done'
                ),
                "dpkg-architecture": "printf '%s\\n' x86_64-linux-gnu",
                "dpkg-deb": "exit 0",
            }.items():
                command = root / name
                command.write_text(f"#!/bin/sh\n{script}\n")
                command.chmod(0o755)
            container = root / "container"
            status = container / "var/lib/dpkg/status"
            status.parent.mkdir(parents=True)
            status.touch()
            fixture, relay = root / "fixture.py", root / "relay"
            fixture.touch()
            relay.touch()
            completed = subprocess.run(
                ["sh", TURN_SCRIPT, fixture, relay],
                env=dict(
                    os.environ,
                    PATH=f"{root}:/usr/bin:/bin",
                    MOCK_TURN_CONTAINER=str(container),
                    TURN_PROFILE_STATE=profile_state,
                    TMPDIR=str(root),
                    RPTADV_COVERAGE_JOB_CONTAINER="test-quality-job",
                    LLVM_PROFILE_FILE=str(output / "coverage-%p.profraw"),
                ),
                check=False,
                text=True,
                capture_output=True,
            )
            profiles = sorted(path.read_bytes() for path in output.glob("*.profraw"))
            return completed, profiles

    def test_turn_process_profiles_are_both_collected(self):
        completed, profiles = self.run_turn()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(profiles, [b"tcp fixture", b"udp fixture"])

    def test_turn_fails_without_complete_coverage_profiles(self):
        for state in ("missing", "empty", "partial"):
            with self.subTest(state=state):
                completed, profiles = self.run_turn(state)
                self.assertNotEqual(completed.returncode, 0, completed.stdout)
                self.assertEqual(profiles, [])


class ImageDefaultsTests(unittest.TestCase):
    def test_quality_and_test_images_default_to_serial_work(self):
        for name in ("quality.Dockerfile", "test.Dockerfile"):
            with self.subTest(image=name):
                contents = (SCRIPT.parent.parent / "containers" / name).read_text()
                for assignment in (
                    "CARGO_BUILD_JOBS=1",
                    "RUST_TEST_THREADS=1",
                    "OMP_NUM_THREADS=1",
                    "OPENBLAS_NUM_THREADS=1",
                ):
                    self.assertIn(assignment, contents)


if __name__ == "__main__":
    unittest.main()
