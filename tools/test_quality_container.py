"""Verify quality launcher arguments and loopback profile collection with mocked Docker."""

import fcntl
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("run-in-quality-container.sh")
TURN_SCRIPT = SCRIPT.with_name("run-turn-quality-container.sh")


class LoopbackDefaultsTests(unittest.TestCase):
    def test_systemd_console_and_exit_status(self):
        helper = SCRIPT.with_name("loopback-quality-container.sh")
        for variant in ("standard", "signed-turn"):
            for guest_status, expected in (("0", 0), ("41", 41), ("invalid", 1)):
                with self.subTest(variant=variant, guest_status=guest_status), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    docker = root / "docker"
                    docker.write_text(
                        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$TRACE"\n'
                        'case "$2" in\n'
                        'create) echo test-container ;;\n'
                        'start) echo test-container ;;\n'
                        'wait) echo "$GUEST_STATUS" ;;\n'
                        'logs) echo witness ;;\n'
                        '*) exit 73 ;;\nesac\n'
                    )
                    docker.chmod(0o755)
                    trace = root / "trace"
                    log = root / "guest.log"
                    env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                               TRACE=str(trace), GUEST_STATUS=guest_status)
                    result = subprocess.run(
                        ["sh", "-ec", '. "$1"; image=test-image; scope=test-scope; '
                         'create_loopback_systemd_container "$2"; '
                         'run_loopback_systemd_container 2 "$3"',
                         "quality", helper, variant, log],
                        env=env, capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(result.returncode, expected, result.stderr)
                    calls = trace.read_text().splitlines()
                    self.assertIn("--tty", calls[0])
                    self.assertIn("--network none", calls[0])
                    self.assertIn("--cgroupns private", calls[0])
                    self.assertEqual(calls[1:], [
                        "container start test-container",
                        "container wait test-container",
                        "container logs test-container",
                    ])
                    self.assertEqual(log.read_text(), "witness\n")

    def test_systemd_console_marker_requires_complete_line(self):
        helper = SCRIPT.with_name("loopback-quality-container.sh")
        marker = "PRODUCT_REAL_SIGNED_EXTRA_COVERAGE_PASS"
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "guest.log"
            for line, expected in (
                (marker + "\r\n", 0),
                ("[  122.228513] bash[427]: " + marker + "\r\n", 0),
                ("bash[427]: " + marker + "\r\n", 0),
                ("[  122.228513] systemd-nspawn[80]: bash[427]: " + marker + "\r\n", 0),
                ("[  122.228513] systemd-nspawn[80]: bash[427]: + echo " + marker + "\n", 1),
                ("[  122.228513] systemd-nspawn[80]: bash[427]: " + marker + "_NOT\n", 1),
                ("prefix " + marker + "\n", 1),
                (marker + "_NOT", 1),
            ):
                with self.subTest(line=line):
                    log.write_bytes(line.encode())
                    result = subprocess.run(
                        ["sh", "-ec", '. "$1"; loopback_systemd_log_has_marker "$2" "$3"',
                         "quality", helper, log, marker], check=False,
                    )
                    self.assertEqual(result.returncode, expected)

    def test_exported_managed_root_has_only_loopback_hosts(self):
        helper = SCRIPT.with_name("loopback-nspawn-managed.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docker = root / "docker"
            docker.write_text('#!/bin/sh\n[ "$#" = 4 ] && [ "$1" = container ] && [ "$2" = cp ] && '
                              '[ "$4" = test-container:/fixture-root/etc/hosts ] && cp "$3" "$OUTPUT"\n')
            docker.chmod(0o755)
            target = root / "copied-hosts"
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"], OUTPUT=str(target))
            result = subprocess.run(
                ["sh", "-ec", '. "$1"; work="$2"; container=test-container; stage_managed_loopback_hosts',
                 "quality", helper, root], env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(target.read_text(), "127.0.0.1 localhost\n::1 localhost ip6-localhost ip6-loopback\n")

    def test_sip_fixture_matches_declared_phone_provider(self):
        helper = SCRIPT.with_name("loopback-quality-container.sh")
        for split in (False, True):
            with self.subTest(split=split), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                control = root / "debian/control"
                control.parent.mkdir()
                control.write_text("Package: rpt-advanced\nDepends: libc6,\n" + (
                    " rpt-advanced-phone-gateway (>= 0.1.0~alpha2-1)\n" if split else " python3\n"
                ))
                tests = root / "tests"
                tests.mkdir()
                old = tests / "test_sip_registration.py"
                new = tests / "sip_digest_fixture.py"
                selected, other = (new, old) if split else (old, new)
                other.write_bytes(b"wrong registrar")

                def stage(root=root):
                    return subprocess.run(
                        ["sh", "-ec", '. "$1"; stage_loopback_sip_fixture input', "quality", helper],
                        cwd=root, capture_output=True, text=True, check=False,
                    )

                self.assertNotEqual(stage().returncode, 0)
                selected.symlink_to(other)
                self.assertNotEqual(stage().returncode, 0)
                selected.unlink()
                selected.touch()
                self.assertNotEqual(stage().returncode, 0)
                selected.write_bytes(b"selected registrar")
                result = stage()
                self.assertEqual(result.returncode, 0, result.stderr)
                target = root / "input/tests"
                self.assertEqual(list(target.iterdir()), [target / selected.name])
                self.assertEqual((target / selected.name).read_bytes(), selected.read_bytes())

    def test_catalog_is_staged_at_service_path_only_for_split_controller(self):
        for package, path in (
            ("rpt-advanced-defaults", "factory-defaults-v1.json"),
            ("rpt-advanced-lang-en-us", "messages/v1/en-US.ftl"),
        ):
            with self.subTest(package=package):
                self.check_catalog(package, Path("usr/share/rpt-advanced") / path)

    def check_catalog(self, package, relative):
        helper = SCRIPT.with_name("loopback-quality-container.sh")
        for split, supplied in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(split=split, supplied=supplied), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                control = root / "debian/control"
                control.parent.mkdir()
                control.write_text("Package: example\nDepends: libc6,\n" + (
                    f" {package} (>= 1.0.0-1),\n" if split else ""
                ))
                sdk = root / "sdk" / relative
                if supplied:
                    sdk.parent.mkdir(parents=True)
                    sdk.write_bytes(b'{"fixture":"trusted archive"}\n')
                target = root / "input" / relative
                result = subprocess.run(
                    ["sh", "-ec", '. "$1"; stage_loopback_defaults sdk input', "quality", helper],
                    cwd=root, capture_output=True, text=True, check=False,
                )
                if split and not supplied:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"Signed {package} missing", result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(target.exists(), split and supplied)
                if target.exists():
                    self.assertEqual(target.read_bytes(), sdk.read_bytes())
                    self.assertEqual(target.stat().st_mode & 0o777, 0o644)


class MediaBuildTests(unittest.TestCase):
    def test_only_committed_media_inputs_reach_the_builder(self):
        files = [
            "containers/quality.Dockerfile", "containers/media-packages.tsv",
            "Cargo.toml", "Cargo.lock", "src/lib.rs", "build.rs",
            "worker/Cargo.toml", "worker/Cargo.lock", "worker/src/lib.rs", "worker/src/main.rs",
            "worker/src/bin/rpt-advanced-speech.rs", "worker/build.rs", "worker/rust-toolchain.toml",
            "worker/rust/media-ipc/Cargo.toml", "worker/rust/media-ipc/src/lib.rs",
            "worker/rust/media-storage/Cargo.toml", "worker/rust/media-storage/src/lib.rs",
            "worker/rust/media-storage/build.rs",
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source tree"
            source.mkdir()
            for name in files + ["private/omitted", "worker/tests/omitted"]:
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            env = {"HOME": directory, "PATH": f"{root}:/usr/bin:/bin", "OUT": directory}
            for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"]):
                subprocess.run(
                    ["git", "-c", "user.name=Fixture", "-c",
                     "user.email=fixture@example.invalid", *args],
                    cwd=source, env=env, check=True,
                )
            (source / "worker/Cargo.lock").write_text("uncommitted")
            (source / "local-only").touch()
            docker = root / "docker"
            docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$OUT/args"\ncat > "$OUT/context"\n')
            docker.chmod(0o755)
            identity = root / "id"
            identity.write_text(
                '#!/bin/sh\ncase "$1" in -u) echo "$UID_FOR_TEST";; -g) echo "$GID_FOR_TEST";; *) exit 1;; esac\n'
            )
            identity.chmod(0o755)
            args = root / "args"
            context = root / "context"
            repo = "cpeter1207/rpt-advanced-media"
            for owner, uid, gid in (("other/repo", "10", "20"), (repo, "0", "20"),
                                    (repo, "10", "0"), (repo, "10", "20")):
                result = subprocess.run(
                    ["bash", SCRIPT.with_name("prepare-media-quality-image.sh"), source],
                    env=dict(env, GITHUB_REPOSITORY=owner, UID_FOR_TEST=uid, GID_FOR_TEST=gid),
                    capture_output=True, text=True, check=False,
                )
                if owner != repo or "0" in (uid, gid):
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(args.exists() or context.exists())
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(args.read_text().splitlines(), [
                "build", "--pull", "--build-arg", "MEDIA_UID=10", "--build-arg",
                "MEDIA_GID=20", "-f", "containers/quality.Dockerfile", "-t", "shared-quality:local", "-",
            ])
            with tarfile.open(context) as archive:
                entries = [member for member in archive if not member.isdir()]
                self.assertCountEqual([entry.name for entry in entries], files)
                for entry in entries:
                    self.assertTrue(entry.isfile())
                    self.assertEqual(archive.extractfile(entry).read(), entry.name.encode())


class LauncherTests(unittest.TestCase):
    def run_launcher(
        self,
        profile="constrained",
        socket="0",
        pull="1",
        result=0,
        locked=False,
        checked=False,
        prepared=False,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docker = root / "docker"
            docker.write_text("""#!/usr/bin/python3
import json, os, sys
with open(os.environ["CAPTURE"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args[:2] == ["image", "inspect"]:
    print("sha256:" + "a" * 64)
if args and args[0] == "create":
    open(args[args.index("--cidfile") + 1], "w").write("b" * 64)
if args[:2] == ["image", "pull"]:
    print("Digest: sha256:" + "a" * 64)
if args and args[0] == "run":
    open(args[args.index("--cidfile") + 1], "w").write("test-owned-container")
    sys.exit(int(os.environ["RESULT"]))
""")
            docker.chmod(0o755)
            if profile == "media":
                identity = root / "id"
                identity.write_text(
                    '#!/bin/sh\ncase "$1" in -u) echo 1001;; -g) echo 1002;; *) exit 1;; esac\n'
                )
                identity.chmod(0o755)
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
            if prepared:
                env["RPTADV_SPEECH_BASE"] = str(root / "missing-guest")
                env["RPTADV_SPEECH_BASE_SHA256"] = "c" * 64
                git = root / "git"
                git.write_text(
                    '#!/bin/sh\ncase "$3" in rev-parse) echo ' + "d" * 40 + ";; esac\n"
                )
                git.chmod(0o755)
            completed = subprocess.run(
                [
                    "sh",
                    str(SCRIPT),
                    "example:latest",
                    str(root),
                    *(["--checked-speech"] if checked else ["printf", "one argument"]),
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

    def test_checked_speech_without_prepared_guest_stops_before_build(self):
        run, calls = self.run_launcher(profile="media", pull="0", checked=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(any(c[0] in ("run", "start", "create") for c in calls))

    def test_media_builder_restricts_writes_and_cleans_up_on_bad_seed(self):
        result, calls = self.run_launcher(
            profile="media", pull="0", checked=True, prepared=True
        )
        self.assertNotEqual(result.returncode, 0)
        [create] = [call for call in calls if call[0] == "create"]
        self.assertIn("--network=none", create)
        self.assertIn("--cap-drop=ALL", create)
        self.assertIn("--security-opt=no-new-privileges", create)
        self.assertIn("--user=1001:1002", create)
        root = create[create.index("--volume") + 1]
        self.assertTrue(root.endswith(":/workspace:ro"))
        self.assertNotIn("docker.sock", str(create))
        mounts = [create[i + 1] for i, s in enumerate(create) if s == "--mount"]
        self.assertEqual(len(mounts), 4)
        for name in ("build", "target"):
            self.assertIn(
                f"type=bind,source={root.split(':')[0]}/{name},target=/workspace/{name}",
                mounts,
            )
        self.assertTrue(mounts[2].endswith("target=/run/speech-inbox,readonly"))
        self.assertTrue(mounts[3].endswith("target=/speech-build.sh,readonly"))
        self.assertEqual(create[-2:], ["sha256:" + "a" * 64, "/speech-build.sh"])
        self.assertFalse(any(call[0] in ("start", "run") for call in calls))
        self.assertIn(["container", "rm", "--force", "b" * 64], calls)

    def test_media_requires_local_image_and_rejects_docker_socket(self):
        for pull, socket in (("1", "0"), ("0", "1")):
            with self.subTest(pull=pull, socket=socket):
                result, calls = self.run_launcher("media", socket, pull)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_media_has_no_network_or_administrative_access(self):
        result, calls = self.run_launcher("media", pull="0")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = next(call for call in calls if call[0] == "run")
        for item in (
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=1001:1002",
            "CARGO_NET_OFFLINE=true",
        ):
            self.assertIn(item, args)
        self.assertNotIn("docker.sock", " ".join(args))
        self.assertNotIn("RPTADV_TEST_OFFLINE_PUBLIC_AMY_ONLY", " ".join(args))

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


class LoopbackProfileFixture:
    def run_loopback(self, profile_state="complete", product_state=None, signed=None, *, echo=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "output"
            output.mkdir()
            docker = root / "docker"
            docker.write_text("""#!/usr/bin/python3
import json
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
    assert not (root / "create-args").exists(), "second loopback sibling selected"
    (root / "create-args").write_text(json.dumps(args))
    signed = os.environ.get("MOCK_SIGNED_TURN")
    if signed:
        # The signed path must not quietly boot the legacy Python/API entrypoint.
        assert "--privileged" in args and "--network" in args and "--tty" in args, args
        assert args[args.index("--network") + 1] == "none"
        assert args[args.index("--cgroupns") + 1] == "private"
        assert not {"--volume", "-v", "--mount", "--pid"} & set(args)
        assert args[args.index("--entrypoint") + 1] == "/bin/sh"
        assert [args[i + 1] for i, a in enumerate(args) if a == "--tmpfs"] == ["/run", "/run/lock"]
        if os.environ.get("MOCK_ECHO"):
            assert args[-1] == "/fixture/boot" and "signed-turn" not in args
        else:
            assert args[-2:] == ["/fixture/boot", "signed-turn"]
        pattern = "/fixture/profiles/webrtc-relay-%p.profraw"
    else:
        assert "--privileged" not in args and "--tty" not in args
        assert "signed-turn" not in args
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
    assert not (root / "started").exists(), "second loopback fixture start"
    (root / "started").touch()
    pattern = (root / "profile-path").read_text()
    signed = os.environ.get("MOCK_SIGNED_TURN")
    if signed:
        assert args == ["container", "start", "test-turn"]
        (root / "guest-exit").write_text("1" if signed == "boot-failed" else "0")
        (root / "guest-log").write_text("")
    else:
        assert "--attach" in args
    if os.environ.get("MOCK_ECHO"):
        create = json.loads((root / "create-args").read_text())
        assert create[create.index("--network") + 1] == "none"
        fixture = root / "fixture"
        source = root / str(Path.cwd()).lstrip("/")
        for name in ("managed_direct_echo.py", "echolink_fixture.py"):
            assert (source / "tests" / name).is_file(), name
        assert (fixture / "api-entrypoint").is_file()
        profiles = fixture / "profiles"
        if signed:
            assert (fixture / "reviewer").read_bytes() == b"pinned"
            assert (source / "tests/sip_digest_fixture.py").is_file()
            assert (source / "tests/echo_worker_witness.py").is_file()
            assert (source / "rust/product/src/management/factory_defaults.fixture.json").is_file()
            for name in ("boot", "managed-fixture.service", "run", "echo-signed/SHA256SUMS"):
                assert (fixture / name).is_file(), name
            assert (fixture / "run").read_bytes() == Path(os.environ["MOCK_ECHO"]).read_bytes()
            assert len(list((fixture / "echo-signed").glob("*.deb"))) == 7
            assert (fixture / "debian/mock-signed-package.deb").is_file()
            assert (fixture / "echo-config").read_text().splitlines() == [
                str(Path.cwd()), "x86_64-linux-gnu", os.readlink("/proc/self/ns/net")
            ]
            (profiles / "list.profraw").write_bytes(b"inventory")
            if signed != "no-pass":
                (root / "guest-log").write_text("PRODUCT_REAL_SIGNED_ECHOLINK_PASS\\n")
            name = "standalone-managed-direct-echo-echo-101-123.profraw"
        else:
            assert (fixture / "reviewer").read_bytes() == b"legacy"
            assert (source / "tests/test_sip_registration.py").is_file()
            assert create[create.index("--entrypoint") + 1] == "/fixture/api-entrypoint"
            assert create[-3:] == ["--reviewer-binary", "/fixture/reviewer", "--isolated-echo"]
            assert not (fixture / "boot").exists()
            name = "standalone-managed-direct-echo-101-123.profraw"
        state = os.environ["PRODUCT_TURN_PROFILE_STATE"]
        if state != "missing":
            (profiles / name).write_bytes(b"" if state == "empty" else b"foreground")
        (root / "echo-evidence").touch()
        raise SystemExit(0)
    if signed:
        for file in ("boot", "run", "managed-fixture.service", "turn-systemd.py", "product-reviewer"):
            assert (root / "fixture" / file).is_file(), file
        assert "--inside" not in (root / "fixture/run").read_text()
        assert "/fixture/api-entrypoint" in (root / "fixture/run").read_text()
        if signed == "boot-failed":
            (root / "guest-log").write_text("mock native systemd boot refused\\n")
            raise SystemExit(0)
    state = os.environ["TURN_PROFILE_STATE"]
    if state == "partial":
        directory = (root / "coverage-directory").read_text()
        name = (
            f"{directory}/webrtc-relay-udp.profraw"
            if directory else pattern.replace("%p", "101")
        )
        (root / name.lstrip("/")).write_bytes(b"udp fixture")
    elif state != "missing":
        for pid, content in (("udp" if signed else "101", b"udp fixture"),
                             ("tcp" if signed else "102", b"tcp fixture")):
            profile = root / pattern.replace("%p", pid).lstrip("/")
            profile.write_bytes(content if state == "complete" else b"")
    create = json.loads((root / "create-args").read_text())
    product = os.environ.get("PRODUCT_TURN_PROFILE_STATE")
    if product:
        if not signed:
            assert create[-3] == "/fixture/product-reviewer", create
            for item in create[-3:]:
                assert (root / item.lstrip("/")).is_file(), item
        else:
            (root / "guest-log").write_text("PRODUCT_REAL_SIGNED_WEBRTC_COTURN_PASS\\n")
        assert "--network" in create and create[create.index("--network") + 1] == "none"
        if product != "missing":
            profiles = root / "fixture/profiles/product"
            profiles.mkdir()
            prefix = "standalone-managed-webrtc-receive-only-product-turn-"
            for suffix, content in (("10-20", b"reviewer"), ("30-40", b"foreground")):
                (profiles / f"{prefix}{suffix}.profraw").write_bytes(
                    b"" if product == "empty" else content
                )
elif command == ["container", "wait"]:
    assert os.environ.get("MOCK_SIGNED_TURN") and (root / "started").exists()
    print((root / "guest-exit").read_text())
elif command == ["container", "logs"]:
    assert os.environ.get("MOCK_SIGNED_TURN") and (root / "started").exists()
    print((root / "guest-log").read_text(), end="")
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
                "dpkg": 'test "$1" = --print-architecture && echo amd64',
                "dpkg-deb": """
                    [ -n "$MOCK_ECHO" ] || exit 0
                    case "$1:$3" in
                        -x:*) lib="$3/usr/lib/x86_64-linux-gnu"
                              mkdir -p "$lib"
                              touch "$lib/librptadv_echolink.so.1" ;;
                        -f:Package) basename "$2" | cut -d_ -f1 ;;
                        -f:Architecture) echo amd64 ;;
                        *) exit 1 ;;
                    esac
                """,
                "readelf": "printf '%s\\n' 'Build ID: product-id'",
                "rustc": 'printf "%s\\n" "$TMPDIR/mock-rustup/lib"',
                "mock-rustup/bin/llvm-profdata": (
                    'if [ "$1" = merge ]; then '
                    'for arg; do :; done; printf product > "$arg"; '
                    'elif [ "$PRODUCT_TURN_PROFILE_STATE" = wrong-object ]; then '
                    'printf "%s\\n" reviewer-id; else printf "%s\\n" product-id; fi'
                ),
            }.items():
                command = root / name
                command.parent.mkdir(parents=True, exist_ok=True)
                command.write_text(f"#!/bin/sh\n{script}\n")
                command.chmod(0o755)
            container = root / "container"
            status = container / "var/lib/dpkg/status"
            status.parent.mkdir(parents=True)
            status.touch()
            fixture, relay = root / "fixture.py", root / "relay"
            fixture.touch()
            relay.touch()
            workspace = root / "source"
            workspace.mkdir()
            args = ["sh", TURN_SCRIPT, fixture, relay]
            product_environment = {}
            if product_state is not None:
                (root / "mock-rustup/lib").mkdir()
                for name in (
                    "build/rpt-advanced",
                    "debian/control",
                    "build/librptadv_product.so.3",
                    "dependencies/packages/test.deb",
                    "rust/peer-support/tests/https-pki.sh",
                    "tests/managed_station_fixture/audio.c",
                    "tests/managed_station_fixture/gpio.c",
                    "tests/managed_station_fixture/run_reviews.py",
                ):
                    staged = workspace / name
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    staged.touch()
                registrar = "sip_digest_fixture.py" if signed else "test_sip_registration.py"
                (workspace / "tests" / registrar).write_bytes(b"fixture")
                control = "Package: rpt-advanced\nDepends: libc6\n"
                if signed:
                    control = (
                        "Package: rpt-advanced\nDepends: libc6,\n"
                        " rpt-advanced-webrtc-gateway (>= 0.1.0~alpha1-1),\n"
                        " rpt-advanced-phone-gateway (>= 0.1.0~alpha2-1)\n"
                    )
                    product_environment["MOCK_SIGNED_TURN"] = signed
                    folders = ("phone-systemd",) if echo else ("webrtc-fixture", "phone-systemd")
                    for folder in folders:
                        packages = workspace / "dependencies/packages" / folder
                        packages.mkdir()
                        fake_archive = packages / "mock-signed-package.deb"
                        if signed == "missing-archive" and folder == "webrtc-fixture":
                            continue
                        fake_archive.write_bytes(b"")
                        digest = (
                            "0" * 64 if signed == "corrupt-archive" and folder == "webrtc-fixture"
                            else "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
                        )
                        (packages / "SHA256SUMS").write_text(f"{digest}  ./{fake_archive.name}\n")
                (workspace / "debian/control").write_text(control)
                reviewer = root / "product-reviewer"
                reviewer.touch()
                if echo:
                    args = ["sh", SCRIPT.with_name("run-echo-quality-container.sh"), "cargo"]
                    self.stage_echo(workspace, reviewer, product_environment, signed)
                else:
                    args.append(reviewer)
                product_environment["PRODUCT_TURN_PROFILE_STATE"] = product_state
            completed = subprocess.run(
                args,
                cwd=workspace,
                env=dict(
                    os.environ,
                    PATH=f"{root}:/usr/bin:/bin",
                    MOCK_TURN_CONTAINER=str(container),
                    TURN_PROFILE_STATE=profile_state,
                    TMPDIR=str(root),
                    RPTADV_COVERAGE_JOB_CONTAINER="test-quality-job",
                    LLVM_PROFILE_FILE=str(output / "coverage-%p.profraw"),
                    **product_environment,
                ),
                check=False,
                text=True,
                capture_output=True,
            )
            profiles = sorted(path.read_bytes() for path in output.glob("*.profraw"))
            if signed in {
                "missing-archive", "corrupt-archive", "missing-witness", "missing-defaults",
                "missing-reviewer", "missing-sip", "missing-systemd", "extra-archive",
            }:
                self.assertFalse((container / "create-args").exists())
            elif echo:
                self.assertTrue((container / "echo-evidence").exists(), completed.stdout + completed.stderr)
            elif signed:
                self.assertTrue((container / "started").exists())
            return completed, profiles


class TurnProfileTests(LoopbackProfileFixture, unittest.TestCase):
    def test_turn_credentials_require_a_fresh_private_run_tmpfs(self):
        # Extract only the mount predicate. No boot or real mount executable is available.
        boot = SCRIPT.with_name("loopback-systemd-boot.sh").read_text()
        self.assertIn('test "$1" = signed-turn', boot)
        self.assertIn('test "$$" = 1', boot)
        self.assertIn("test -f /fixture/turn-systemd.py", boot)
        body = boot.split("prepare_turn_mount()\n{\n", 1)[1].split("\n}", 1)[0]
        commands = """
findmnt() {
    case "$*" in
        "-n -o FSTYPE -T /run") echo "$FS" ;;
        "-n -o TARGET -T /run") echo "$TARGET" ;;
        "-n -o PROPAGATION -T /run") echo "$STATE" ;;
        *) exit 3 ;;
    esac
}
mount() {
    test "$*" = "--make-shared /run"
    echo requested
    STATE=$AFTER
}
"""
        for fs, target, before, after, called, ok in [
            ("tmpfs", "/run", "private", "shared", True, True),
            ("overlay", "/run", "private", "shared", False, False),
            ("tmpfs", "/", "private", "shared", False, False),
            ("tmpfs", "/run", "shared", "shared", False, False),
            ("tmpfs", "/run", "slave", "shared", False, False),
            ("tmpfs", "/run", "private", "private", True, False),
        ]:
            with self.subTest(fs=fs, target=target, before=before, after=after):
                result = subprocess.run(
                    ["/bin/sh", "-eu", "-c", commands + body],
                    env={"PATH": "/nonexistent", "FS": fs, "TARGET": target,
                         "STATE": before, "AFTER": after},
                    check=False, capture_output=True, text=True,
                )
                self.assertEqual(result.stdout.splitlines(), ["requested"] if called else [])
                self.assertEqual(result.returncode == 0, ok, result.stderr)

    def run_turn(self, profile_state="complete", product_state=None, signed=None):
        return self.run_loopback(profile_state, product_state, signed)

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

    def test_product_turn_collects_native_profiles_alongside_peer_suites(self):
        completed, profiles = self.run_turn(product_state="complete")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            profiles, [b"foreground", b"reviewer", b"tcp fixture", b"udp fixture"]
        )

    def test_external_webrtc_fixture_never_falls_back_to_legacy_runner(self):
        completed, profiles = self.run_turn(product_state="complete", signed="ready")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(profiles, [b"foreground", b"reviewer", b"tcp fixture", b"udp fixture"])
        for failure in ("missing-archive", "corrupt-archive", "boot-failed"):
            with self.subTest(failure=failure):
                completed, profiles = self.run_turn(product_state="complete", signed=failure)
                self.assertNotEqual(completed.returncode, 0, completed.stdout)
                self.assertEqual(profiles, [])
                self.assertNotIn("PRODUCT_REAL_SIGNED_WEBRTC_COTURN_PASS", completed.stdout)
                if failure == "boot-failed":
                    self.assertIn("mock native systemd boot refused", completed.stdout)

    def test_product_turn_requires_the_expected_foreground_profile(self):
        for state in ("missing", "empty", "wrong-object"):
            with self.subTest(state=state):
                completed, profiles = self.run_turn(product_state=state)
                self.assertNotEqual(completed.returncode, 0, completed.stdout)
                self.assertEqual(profiles, [b"tcp fixture", b"udp fixture"])


class EchoProfileTests(LoopbackProfileFixture, unittest.TestCase):
    @staticmethod
    def stage_echo(workspace, reviewer, env, signed):
        env.update(
            MOCK_ECHO=str(SCRIPT.with_name("run-echo-with-signed-systemd.sh")),
            LC_ALL="C", RPTADV_COVERAGE_REVIEWER="",
        )
        for name in ("managed_direct_echo.py", "echolink_fixture.py"):
            (workspace / "tests" / name).write_text("# peer\n")
        if not signed:
            reviewer.write_bytes(b"legacy")
            reviewer.chmod(0o755)
            (workspace / "tests/managed_station_fixture/run_reviews.py").write_text(
                "def cargo_reviewer(cargo, release):\n"
                "    assert cargo == 'cargo' and release\n"
                f"    return {str(reviewer)!r}\n"
            )
            return

        reviewer.write_bytes(b"pinned")
        reviewer.chmod(0o755)
        if signed != "missing-reviewer":
            env["RPTADV_COVERAGE_REVIEWER"] = str(reviewer)
        (workspace / "debian/control").write_text(
            "Package: rpt-advanced\nDepends: libc6,\n"
            " rpt-advanced-asl-gateway (>= 0.1.0~alpha5-1),\n"
            " rpt-advanced-phone-gateway (>= 0.1.0~alpha2-1),\n"
            " rpt-advanced-webrtc-gateway (>= 0.1.0~alpha4-1),\n"
            " rpt-advanced-echolink-gateway (>= 0.1.0~alpha2-1)\n"
        )
        if signed != "missing-witness":
            (workspace / "tests/echo_worker_witness.py").write_text("# witness\n")
        if signed != "missing-defaults":
            defaults = workspace / "rust/product/src/management/factory_defaults.fixture.json"
            defaults.parent.mkdir(parents=True)
            defaults.write_text("{}")
        if signed == "missing-sip":
            (workspace / "tests/sip_digest_fixture.py").unlink()
        if signed == "missing-systemd":
            (workspace / "dependencies/packages/phone-systemd/SHA256SUMS").unlink()

        packages = workspace / "dependencies/packages/echo-fixture"
        packages.mkdir()
        names = [
            "librptadv-codec-gsm1", "librptadv-codec-speex1", "librptadv-control-standalone-adapter1",
            "librptadv-gateway-pcm1", "librptadv-jitter-adapter1", "librptadvecholink1",
            "rpt-advanced-echolink-gateway",
        ]
        if signed == "missing-archive":
            names.remove("librptadv-codec-speex1")
        if signed == "extra-archive":
            names.append("unexpected")
        with (packages / "SHA256SUMS").open("w") as manifest:
            for package in sorted(names):
                archive = packages / f"{package}_1_amd64.deb"
                archive.touch()
                digest = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
                manifest.write(f"{digest}  ./{archive.name}\n")
        if signed == "corrupt-archive":
            (packages / "rpt-advanced-echolink-gateway_1_amd64.deb").write_bytes(b"changed")

    def test_echo_uses_declared_worker_or_unsplit_reviewer(self):
        for signed in (None, "ready"):
            with self.subTest(signed=signed):
                completed, profiles = self.run_loopback(product_state="complete", signed=signed, echo=True)
                self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
                self.assertEqual(profiles, [b"foreground"])

    def test_signed_echo_refuses_incomplete_inputs_before_create(self):
        for failure in (
            "missing-reviewer", "missing-witness", "missing-defaults", "missing-sip",
            "missing-systemd", "missing-archive", "extra-archive", "corrupt-archive",
        ):
            with self.subTest(failure=failure):
                completed, profiles = self.run_loopback(product_state="complete", signed=failure, echo=True)
                self.assertNotEqual(completed.returncode, 0, completed.stdout)
                self.assertEqual(profiles, [])

    def test_echo_requires_success_and_matching_foreground(self):
        for signed, state in (
            (None, "missing"), ("no-pass", "complete"), ("boot-failed", "complete"),
            ("ready", "missing"), ("ready", "empty"), ("ready", "wrong-object"),
        ):
            with self.subTest(signed=signed, state=state):
                completed, profiles = self.run_loopback(product_state=state, signed=signed, echo=True)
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
