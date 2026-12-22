"""Check installed-image runtime selection without building production."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from stage_test_image_packages import (
    ASTERISK_PACKAGES,
    PACKAGES,
    legacy_asterisk,
    select_packages,
    stage_packages,
)


class PackageSelectionTests(unittest.TestCase):
    def fixture(self, product="librptadv-product3"):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name in (*PACKAGES, product):
            (root / f"{name}_0.1.0~alpha25-1_arm64.deb").touch()
        return root

    def test_supported_runtime_versions_and_exact_count(self):
        for version in (2, 3):
            with self.subTest(version=version):
                root = self.fixture(f"librptadv-product{version}")
                for unrelated in (
                    "librptadv-product-dev",
                    "librptadv-product3-dbgsym",
                    "librptadv-product3extra",
                    "unrelated",
                ):
                    (root / f"{unrelated}_1_arm64.deb").touch()
                selected = select_packages(root)
                self.assertEqual(len(selected), len(PACKAGES) + 1)
                destination = root / "staged"
                stage_packages(root, destination)
                self.assertEqual(
                    sorted(p.name for p in destination.iterdir()),
                    sorted(p.name for p in selected),
                )

    def test_legacy_requires_exact_retired_packages_but_standalone_rejects_them(self):
        root = self.fixture()
        with self.assertRaisesRegex(ValueError, "Expected exactly one app-rpt-advanced"):
            select_packages(root, asterisk=True)
        for package in ASTERISK_PACKAGES:
            (root / f"{package}_1_arm64.deb").touch()
        with self.assertRaisesRegex(ValueError, "Retired package unexpectedly built"):
            select_packages(root)
        selected = select_packages(root, asterisk=True)
        self.assertEqual(len(selected), len(PACKAGES) + len(ASTERISK_PACKAGES) + 1)

    def test_exact_controller_stanza_selects_build_targets_and_staged_packages(self):
        workflow = Path(".github/workflows/test-images.yml").read_text()
        stage = workflow.split("      - id: revision\n", 1)[1].split("\n  build:", 1)[0]
        program = textwrap.dedent(stage.split("        run: |\n", 1)[1])
        for stanza, kind, clean, installed in (
            ("", "standalone", "clean-standalone", "installed-standalone"),
            ("Depends: app-rpt-advanced\n", "standalone", "clean-standalone", "installed-standalone"),
            ("\nPackage: app-rpt-advanced\n", "asl3", "clean", "installed"),
        ):
            with self.subTest(stanza=stanza), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / "debian").mkdir()
                control = "Package: rpt-advanced\n" + stanza
                (root / "debian/control").write_text(control)
                self.assertEqual(legacy_asterisk(control), kind == "asl3")
                output = root / "output"
                subprocess.run(
                    ["bash", "-c", "git() { echo exact-revision; }\n" + program],
                    cwd=root,
                    env=dict(os.environ, GITHUB_OUTPUT=str(output)),
                    check=True,
                )
                self.assertEqual(
                    output.read_text().splitlines(),
                    [
                        "sha=exact-revision",
                        f"clean-kind={kind}",
                        f"clean-target={clean}",
                        f"installed-target={installed}",
                    ],
                )

    def test_new_runtime_only_checks_installed_standalone_entry_point(self):
        dockerfile = Path("containers/test.Dockerfile").read_text()
        stage = dockerfile.split(" AS installed-standalone\n", 1)[1]
        self.assertNotIn("asterisk", stage)
        self.assertIn("USER rpt-advanced", stage)
        self.assertIn('CMD ["/usr/bin/rpt-advanced", "--check-providers"]', stage)

    def test_missing_runtime_rejected(self):
        root = self.fixture()
        next(root.glob("librptadv-product3_*.deb")).unlink()
        with self.assertRaises(ValueError):
            select_packages(root)

    def test_multiple_runtime_versions_rejected(self):
        root = self.fixture()
        (root / "librptadv-product2_1_arm64.deb").touch()
        with self.assertRaises(ValueError):
            select_packages(root)

    def test_duplicate_package_architecture_rejected(self):
        root = self.fixture()
        (root / "rpt-advanced_1_amd64.deb").touch()
        with self.assertRaises(ValueError):
            select_packages(root)

    def test_missing_adapter_fails_before_copy(self):
        root = self.fixture()
        next(root.glob("librptadv-jitter-adapter1_*.deb")).unlink()
        destination = root / "staged"
        with self.assertRaises(ValueError):
            stage_packages(root, destination)
        self.assertFalse(destination.exists())

    def test_image_build_can_install_older_candidate_archives(self):
        dockerfile = Path(__file__).resolve().parents[1] / "containers/test.Dockerfile"
        build = dockerfile.read_text().split(" AS build\n", 1)[1]
        install = build.split("\nRUN ", 1)[1].split("\nWORKDIR ", 1)[0]
        with tempfile.TemporaryDirectory() as work:
            archive = Path(work) / "librptadvdtmf1_0.1.0~alpha3-1_amd64.deb"
            archive.touch()
            apt = Path(work) / "apt-get"
            apt.write_text("""#!/bin/sh
[ "$1" != update ] || exit 0
case " $* " in
    *" --allow-downgrades "*) printf '%s\\n' "$@" ;;
    *) printf '%s\\n' 'A newer image package is already installed' >&2; exit 100 ;;
esac
""")
            apt.chmod(0o755)
            result = subprocess.run(
                [
                    "sh",
                    "-ec",
                    "rm() { :; }\n" + install.replace("/tmp/dependencies/", "./"),
                ],
                cwd=work,
                env=dict(os.environ, PATH=f"{work}:{os.environ['PATH']}"),
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "install",
                "--reinstall",
                "--allow-downgrades",
                "-y",
                "--no-install-recommends",
                "libssl-dev",
                f"./{archive.name}",
            ],
        )

    def test_runtime_staging_includes_only_requested_api(self):
        dockerfile = Path(__file__).resolve().parents[1] / "containers/test.Dockerfile"
        clean, rest = dockerfile.read_text().split(" AS clean\n", 1)[1].split(" AS build\n", 1)
        self.assertNotIn("/tmp/dependencies/api", clean)
        staging = rest.split(" AS runtime-packages\n", 1)[1].split(" AS installed\n", 1)[0]
        program = staging.split("target=/tmp/dependencies,ro \\\n", 1)[1].rsplit("\nFROM", 1)[0]
        program = ("python3() { mkdir test-packages; }\n"
                   + program.replace("/tmp/dependencies/", "dependencies/")
                   .replace("/test-packages", "test-packages"))
        for archives in ((), ("rpt-advanced-api_0.1.0.alpha3-1_amd64.deb",),
                         ("rpt-advanced-api_0.1.0.alpha3-1_amd64.deb",
                          "rpt-advanced-api_0.1.0.alpha4-1_amd64.deb")):
            with self.subTest(archives=archives), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / "debian").mkdir()
                (root / "debian/control").touch()
                api = root / "dependencies/api"
                if archives:
                    api.mkdir(parents=True)
                    for name in archives:
                        (api / name).write_text(name)
                result = subprocess.run(["sh", "-ec", program], cwd=root,
                                        capture_output=True, text=True, check=False)
                if len(archives) <= 1:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(sorted(p.name for p in (root / "test-packages").iterdir()),
                                     list(archives))
                else:
                    self.assertNotEqual(result.returncode, 0)

    def test_gateways_join_only_the_installed_standalone_transaction(self):
        root = Path(__file__).resolve().parents[1]
        image = (root / "containers/test.Dockerfile").read_text()
        preparation, staging = image.split(" AS runtime-packages\n", 1)
        self.assertNotIn("/tmp/dependencies/gateways", preparation)
        self.assertNotIn("/tmp/dependencies/media-runtime", preparation)
        stage = staging.split("target=/tmp/dependencies,ro \\\n", 1)[1].split("\n\nFROM ", 1)[0]
        program = (stage.replace("python3 /tmp/stage_test_image_packages.py / ", 'python3 "$STAGE" . ')
                   .replace("/tmp/dependencies/", "dependencies/")
                   .replace("/test-packages", "test-packages"))
        env = dict(os.environ, STAGE=str(root / "tools/stage_test_image_packages.py"))
        workers = {f"rpt-advanced-{kind}-gateway" for kind in ("asl", "echolink", "phone", "webrtc")}
        for profile in ("standalone", "legacy", "missing", "duplicate", "media", "media-empty", "media-duplicate"):
            with self.subTest(profile=profile):
                work = self.fixture()
                control = ("Package: rpt-advanced\nDepends: libc6,\n"
                           " rpt-advanced-management (>= 1),\n rpt-advanced-api (>= 1)\n")
                if profile == "legacy":
                    control += "\nPackage: app-rpt-advanced\n"
                    for name in ASTERISK_PACKAGES:
                        (work / f"{name}_1_arm64.deb").touch()
                else:
                    clauses = [f"{name} (>= 1)" for name in sorted(workers)]
                    if profile.startswith("media"):
                        clauses.append("rpt-advanced-media (>= 1)")
                    control = control.rstrip() + ",\n " + ",\n ".join(clauses) + "\n"
                (work / "debian").mkdir()
                (work / "debian/control").write_text(control)
                expected = {p.name for p in work.glob("*.deb")}
                for service in ("management", "api"):
                    directory = work / "dependencies" / service
                    directory.mkdir(parents=True)
                    package = directory / f"rpt-advanced-{service}_1_arm64.deb"
                    package.touch()
                    expected.add(package.name)
                if profile.startswith("media"):
                    media = work / "dependencies/media-runtime"
                    media.mkdir()
                    if profile != "media-empty":
                        package = media / "rpt-advanced-media_1_arm64.deb"
                        package.write_text("signed media")
                        expected.add(package.name)
                    if profile == "media-duplicate":
                        (media / "rpt-advanced-media_2_arm64.deb").touch()
                gateways = work / "dependencies/gateways"
                gateways.mkdir()
                for name in workers:
                    package = gateways / f"{name}_1_arm64.deb"
                    package.write_text("signed")
                    if profile != "legacy":
                        expected.add(package.name)
                if profile == "missing":
                    (gateways / "rpt-advanced-phone-gateway_1_arm64.deb").unlink()
                if profile == "duplicate":
                    (gateways / "rpt-advanced-phone-gateway_2_arm64.deb").touch()
                result = subprocess.run(["sh", "-ec", program], cwd=work, env=env,
                                        capture_output=True, text=True, check=False)
                ok = profile in ("standalone", "legacy", "media")
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                if ok:
                    output = work / "test-packages"
                    if profile == "media":
                        self.assertEqual((output / "rpt-advanced-media_1_arm64.deb").read_text(), "signed media")
                    self.assertEqual({p.name for p in output.iterdir()}, expected)
                    for package in output.glob("*-gateway_*.deb"):
                        self.assertEqual(package.read_text(), "signed")

    def test_working_store_gets_its_api_fixture_if_imported(self):
        dockerfile = Path(__file__).resolve().parents[1] / "containers/test.Dockerfile"
        installed = dockerfile.read_text().split(" AS installed\n", 1)[1]
        marker = "target=/fixture-tests,ro"
        _, has_stage, command = installed.partition(marker)
        program = command.split("\n# Load the packaged module", 1)[0] if has_stage else ":"
        program = program.replace("/fixture-tests/", "fixture-tests/")
        for needs_api, present in ((False, False), (False, True), (True, True), (True, False)):
            with self.subTest(needs_api=needs_api, present=present), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / "tests").mkdir()
                (root / "fixture-tests").mkdir()
                (root / "tests/asterisk_working_store.py").write_text(
                    "from api_fixture import installed_api\n" if needs_api else ""
                )
                if present:
                    (root / "fixture-tests/api_fixture.py").write_text("installed_api = object()\n")
                result = subprocess.run(["sh", "-ec", program], cwd=root,
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode == 0, not needs_api or present, result.stderr)
                self.assertEqual((root / "tests/api_fixture.py").exists(), needs_api and present)
                if result.returncode == 0:
                    subprocess.run(
                        [sys.executable, "-B", "-c", "import asterisk_working_store"],
                        cwd=root / "tests", check=True,
                    )

    def test_dockerfile_uses_validated_staging(self):
        dockerfile = Path(__file__).resolve().parents[1] / "containers/test.Dockerfile"
        text = dockerfile.read_text()
        self.assertIn(
            "python3 /tmp/stage_test_image_packages.py / /test-packages debian/control", text
        )
        self.assertIn(
            "COPY --from=runtime-packages /test-packages/ /tmp/packages/", text
        )
        self.assertNotIn("/librptadv-product2_*.deb", text)


if __name__ == "__main__":
    unittest.main()
