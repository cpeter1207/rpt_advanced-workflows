"""Exercise signed management intake without contacting or installing on a host."""

import hashlib
import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTION = (ROOT / ".github/actions/install-shared-dependencies/action.yml").read_text()
CONTROL = '        control="$(dirname -- "$MANIFEST_PATH")/../debian/control"'
DOWNLOAD = (
    CONTROL
    + ACTION.split(CONTROL, 1)[1].split(
        '        apt-get "${options[@]}" download "${released_usb[@]}"', 1
    )[0]
)
INSTALL = 'if [[ "$INSTALL_PACKAGES" == true ]]; then'
INSTALL = (
    INSTALL
    + ACTION.split(INSTALL, 1)[1].split("        printf 'package_directory=", 1)[0]
)
MANAGEMENT = "rpt-advanced-management"
LANG = "rpt-advanced-lang-en-us"
ENGLISH = f" {LANG} (>= 1.0.0-1), {LANG} (<< 2~),\n"
PRODUCT = "librptadv-product3"
CLI = "rpt-advanced-cli"
JITTER = "librptadv-jitter-adapter1"
API = "rpt-advanced-api"
MEDIA = "rpt-advanced-media"
FACADE = "librptadvmedia1"
CROSSPOINT = "librptadv-audio-crosspoint1"
CROSSPOINT_DEV = "librptadv-audio-crosspoint-dev"
WORKER_DEPENDS = "libc6, librptadvmedia1 (>= 2.0.0-1)"
MEDIA_FILES = (
    "usr/libexec/rpt-advanced-speech",
    "usr/lib/systemd/system/rpt-advanced-media.service",
    "usr/lib/systemd/system/rpt-advanced-speech.service",
    "usr/lib/sysusers.d/rpt-advanced-media.conf",
)
API_FLOOR = "0.1.0~alpha3-1"
API_CONTROL = (
    f"Package: rpt-advanced\nDepends: libc6,\n {API} (>= {API_FLOOR}), adduser\n\n"
    f"Package: app-rpt-advanced\nDepends: libc6, {API} (>= {API_FLOOR})\n"
)
FLOOR = "0.1.0~alpha29-1"
FIRST = "0.1.0~alpha1-1"
SPLIT = "Package: rpt-advanced\nDepends: libc6,\n rpt-advanced-management (>= 0.1.0~alpha1-1),\n"
APT = r"""
set -euo pipefail
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
options=(-o 'Dir::Etc::sourcelist=signed-fixture')
apt-get() {
  test "$1 $2" = '-o Dir::Etc::sourcelist=signed-fixture'
  test "$3 $4 $5" = '-o APT::Get::AllowUnauthenticated=false download'
  shift 5
  for package do
    if [[ "$package" == rpt-advanced-lang-en-us* ]]; then
      test "$package" = 'rpt-advanced-lang-en-us=1.*'
      package=rpt-advanced-lang-en-us
    fi
    printf '%s\n' "$package" >>"$GITHUB_WORKSPACE/log"
    test "$package" != "$UNPUBLISHED" || return 100
    cp "$GITHUB_WORKSPACE/repo/${package}_"*.deb .
  done
}
"""


GATEWAYS = {
    "rpt-advanced-asl-gateway": "0.1.0~alpha5-1",
    "rpt-advanced-echolink-gateway": "0.1.0~alpha2-1",
    "rpt-advanced-phone-gateway": "0.1.0~alpha2-1",
    "rpt-advanced-webrtc-gateway": "0.1.0~alpha4-1",
}


def gateway_units(name):
    sockets = [name]
    if name == "rpt-advanced-asl-gateway":
        sockets += ["rpt-advanced-asl-dial", "rpt-advanced-asl-register"]
    return [f"usr/lib/systemd/system/{unit}{suffix}"
            for unit in sockets for suffix in (".socket", "@.service")]


class ManagementDependencies(unittest.TestCase):
    def test_managed_batch_budget_is_scoped_to_the_ordinary_reviewer(self):
        runner = (ROOT / "tools/run-managed-quality-container.sh").read_text()
        self.assertIn('stage_loopback_systemd "$input" dependencies/packages/managed-systemd managed-batch', runner)
        self.assertIn('run_loopback_systemd_container 650 "$work/guest.log"', runner)
        helper = ROOT / "tools/loopback-quality-container.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "fixture.deb").touch()
            (root / "SHA256SUMS").write_bytes(
                subprocess.check_output(["sha256sum", "fixture.deb"], cwd=root)
            )
            for args, seconds in (([], 250), (["managed-batch"], 600)):
                target = root / str(seconds)
                subprocess.run(
                    ["sh", "-ec", '. "$0"; stage_loopback_systemd "$@"', helper, target, root, *args],
                    check=True, capture_output=True,
                )
                self.assertEqual((target / "fixture/debian/SHA256SUMS").read_bytes(),
                                 (root / "SHA256SUMS").read_bytes())
                unit = (target / "fixture/managed-fixture.service").read_text()
                self.assertIn("SuccessAction=exit\n", unit)
                self.assertIn("FailureAction=exit\n", unit)
                self.assertEqual([line for line in unit.splitlines() if line.startswith("TimeoutStartSec=")],
                                 [f"TimeoutStartSec={seconds}"])

    def test_exact_managed_release_sdk_selection(self):
        step = ACTION.split("    - name: Reuse exact released managed codec and IAX2 SDKs", 1)[1]
        run = textwrap.dedent(step.split("      run: |\n", 1)[1].split(
            "    - uses: cpeter1207/rptadv-shared-library-workflows", 1)[0])
        groups = {
            "rptadv-codec-adapters": (
                "a" * 40, "0.1.0~alpha2-1.deb13", "v0.1.0-alpha2",
                ["librptadv-codec-dev"]
                + ["librptadv-codec-" + role + "1" for role in
                   ("g711", "pcm", "gsm", "speex", "opus", "ffmpeg", "bcg729", "ilbc", "spandsp", "dialogic")]
                + ["librptadv-bcg729-gpl2-0", "librptadv-ilbc2-2", "librptadv-dialogic1"],
            ),
            "librptadviax2": ("b" * 40, "0.1.0~alpha17", "v0.1.0-alpha17",
                            ["librptadv-iax2-client2", "librptadv-iax2-client-dev"]),
        }
        pins = []
        artifacts = {}
        metadata = {}
        for repository, (pin, version, tag, packages) in groups.items():
            pins.append({"repository": repository, "sha": pin, "packages": packages})
            assets = []
            for package in packages:
                self.paths[package] = "usr/share/sdk-test/" + package
                self.fixture(package, version)
                archive = next(self.repo.glob(package + "_*.deb"))
                artifacts[package] = archive
                assets.append({"name": archive.name.replace("~", "."),
                               "digest": "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()})
            metadata[repository] = {"tag_name": tag, "draft": False, "assets": assets}
        other = {"repository": "librptadvradio", "sha": "c" * 40,
                 "packages": ["librptadvradio5", "librptadvradio-dev"]}
        pins.append(other)
        gh = r"""
gh() {
    case "$2" in
        repos/cpeter1207/rptadv-codec-adapters/commits/v0.1.0-alpha2)
            cat "$GITHUB_WORKSPACE/codec-pin" ;;
        repos/cpeter1207/librptadviax2/commits/v0.1.0-alpha17)
            cat "$GITHUB_WORKSPACE/iax-pin" ;;
        repos/cpeter1207/rptadv-codec-adapters/releases/tags/v0.1.0-alpha2)
            cat "$GITHUB_WORKSPACE/codec-release" ;;
        repos/cpeter1207/librptadviax2/releases/tags/v0.1.0-alpha17)
            cat "$GITHUB_WORKSPACE/iax-release" ;;
        *) return 90 ;;
    esac
}
"""
        for scenario in ("valid", "wrong-pin", "wrong-digest", "ordinary"):
            with self.subTest(scenario=scenario):
                root = self.root / scenario
                output = root / "dependencies/packages"
                output.mkdir(parents=True)
                (output / "bootstrap").mkdir()
                manifest = root / "dependencies.json"
                manifest.write_text(json.dumps(pins))
                (root / "codec-pin").write_text("d" * 40 if scenario == "wrong-pin" else "a" * 40)
                (root / "iax-pin").write_text("b" * 40)
                codec_release = json.loads(json.dumps(metadata["rptadv-codec-adapters"]))
                if scenario == "wrong-digest":
                    codec_release["assets"][0]["digest"] = "sha256:" + "0" * 64
                (root / "codec-release").write_text(json.dumps(codec_release))
                (root / "iax-release").write_text(json.dumps(metadata["librptadviax2"]))
                if scenario != "ordinary":
                    for cohort in ("managed-signed", "managed-sdk-compat"):
                        folder = output / cohort
                        folder.mkdir()
                        for package, archive in artifacts.items():
                            if package.endswith("-dev") == (cohort == "managed-sdk-compat"):
                                (folder / archive.name).write_bytes(archive.read_bytes())
                        (folder / "SHA256SUMS").write_bytes(subprocess.check_output(
                            ["sha256sum", *sorted(p.name for p in folder.glob("*.deb"))], cwd=folder))
                result = subprocess.run(["bash", "-c", gh + run], cwd=root, capture_output=True,
                                        env=dict(os.environ, GITHUB_WORKSPACE=str(root),
                                                 MANIFEST_PATH=str(manifest), GITHUB_OUTPUT=str(root / "out")),
                                        text=True, check=False)
                self.assertEqual(result.returncode == 0, scenario in ("valid", "ordinary"), result.stderr)
                self.assertEqual(json.loads(manifest.read_text()), pins)
                if scenario == "valid":
                    self.assertEqual(json.loads((output / ".managed-candidate-dependencies.json").read_text()), [other])
                    for archive in artifacts.values():
                        for folder in (output, output / "bootstrap"):
                            self.assertEqual((folder / archive.name).read_bytes(), archive.read_bytes())
                else:
                    self.assertFalse((output / ".managed-candidate-dependencies.json").exists())

    def test_managed_runner_rejects_bad_identity_before_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            invoked = root / "docker"
            invoked.write_text("#!/bin/sh\ntouch \"$SEEN\"\nexit 1\n")
            invoked.chmod(0o755)
            regular = root / "target/llvm-cov-target/release"
            reviewer = regular / "deps/rptadv_product-abcd"
            cli, product = regular / "rpt-advanced-cli", root / "build/rpt-advanced"
            for executable in (reviewer, cli, product):
                executable.parent.mkdir(parents=True, exist_ok=True)
                executable.write_bytes(b"fixture")
                executable.chmod(0o755)
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                       GITHUB_ACTIONS="true", RUNNER_ARCH="X64", RPTADV_COVERAGE_JOB_CONTAINER="test",
                       RPTADV_COVERAGE_REVIEWER=str(reviewer), RPTADV_TEST_OPERATOR_CLI=str(cli),
                       CARGO_TARGET_DIR=str(regular.parent), LLVM_PROFILE_FILE=str(root / "%p-%m.profraw"),
                       SEEN=str(root / "docker-called"))
            script = ROOT / "tools/run-managed-quality-container.sh"
            self.assertTrue(script.is_file())
            for mode, args in [
                ("split", (reviewer, cli, product)),
                ("coverage", (product, cli, product)),
                ("coverage", (reviewer, product, product)),
                ("coverage", (reviewer, cli, cli)),
                ("native", (reviewer, cli, product)),
            ]:
                with self.subTest(mode=mode, args=args):
                    result = subprocess.run(["sh", script, mode, *args], env=env, cwd=root,
                                            capture_output=True, check=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse((root / "docker-called").exists())
            # A real selection must reach only the intercepted image inspection.
            native = regular.parent / "debug/deps/rptadv_product-abcd"
            native.parent.mkdir(parents=True)
            native.write_bytes(b"fixture")
            native.chmod(0o755)
            modes = [("native", native)]
            if self.arch == "amd64":
                modes.append(("coverage", reviewer))
            for mode, selected in modes:
                settings = dict(env, RUNNER_ARCH={"amd64": "X64", "arm64": "ARM64"}[self.arch])
                if mode == "native":
                    settings.pop("RPTADV_COVERAGE_REVIEWER")
                    settings.pop("LLVM_PROFILE_FILE")
                result = subprocess.run(["sh", script, mode, selected, cli, product],
                                        env=settings, cwd=root, capture_output=True, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue((root / "docker-called").exists(), result.stderr)
                (root / "docker-called").unlink()

    def managed_inputs(self):
        self.media_inputs()
        self.gateway_packages()
        self.echo_packages()
        lib = f"usr/lib/{self.triplet}"
        extra = {
            "librptadvmedia-dev": "usr/include/rptadvmedia/rptadvmedia.h",
            "librptadv-sip-adapter2": f"{lib}/librptadv_sip_adapter.so.2",
            "libsofia-sip-ua0": "usr/lib/libsofia-sip-ua.so.0",
        }
        for role in ("file", "speech"):
            extra[f"librptadv-{role}-adapter2"] = f"{lib}/rpt_advanced/librptadv_{role}_adapter.so.2"
            extra[f"librptadv-{role}-adapter-dev"] = (
                f"usr/include/rpt_advanced/{role}/rptadv_{role}_adapter.h"
            )
        for pkg in ("librate-adjusting-pcm-ring3", "librate-adjusting-pcm-ring3-dev",
                    "librptadv-samplerate-adapter2", "librptadv-samplerate-adapter-dev"):
            extra[pkg] = "usr/share/" + pkg
        for suffix in ("iax2-client2", "ilbc2-2", "bcg729-gpl2-0", "dialogic1",
                       "codec-pcm1", "codec-spandsp1", "codec-ilbc1", "codec-opus1",
                       "codec-g7111", "codec-ffmpeg1", "codec-dialogic1", "codec-bcg7291"):
            extra["librptadv-" + suffix] = "usr/share/" + suffix
        for name in ("librptadv-codec-dev", "librptadv-iax2-client-dev"):
            extra[name] = "usr/share/" + name
        self.paths.update(extra)
        for name in extra:
            self.fixture(name, "2.0.0-1" if name == "librptadvmedia-dev" else "4.0.0-1")
        for name in ("librptadv-codec-gsm1", "librptadv-codec-speex1"):
            self.fixture(name, "4.0.0-1")
        (self.root / "tests").mkdir()
        (self.root / "tests/run_signed_managed_fixture_inside.sh").write_text("exit 1\n")
        return (
            "Source: fixture\nBuild-Depends: libc6,\n librptadvmedia-dev (>= 0.1.0~alpha3-1)\n\n"
            "Package: rpt-advanced\nDepends: libc6,\n rpt-advanced-media (>= 1.0),\n "
            + ",\n ".join(f"{name} (>= {version})" for name, version in GATEWAYS.items()) + "\n"
        )

    def test_managed_reviews_require_separate_signed_worker_and_gateway_sets(self):
        result = self.download(control=self.managed_inputs(), api_fixture=True, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        for group, count in (("managed-signed", 21), ("managed-media", 13), ("managed-sdk-compat", 2)):
            directory = self.output / group
            self.assertEqual(len(list(directory.glob("*.deb"))), count)
            manifest = (directory / "SHA256SUMS").read_text().splitlines()
            self.assertEqual(len(manifest), count)
            subprocess.run(["sha256sum", "--strict", "--quiet", "-c", "SHA256SUMS"],
                           check=True, cwd=directory)
        self.assertFalse(any(self.output.glob("rpt-advanced-*.deb")))
        self.assertFalse(any((self.output / "managed-signed").glob("*echolink*.deb")))

    def test_managed_reviews_reject_a_stale_sdk_pair(self):
        control = self.managed_inputs()
        for package in ("librptadv-codec-dev", "librptadv-iax2-client-dev"):
            with self.subTest(package=package):
                self.output = self.root / package
                self.output.mkdir()
                self.fixture(package, "3.0.0-1")
                result = self.download(control=control, api_fixture=True, jitter=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.output / "managed-sdk-compat").exists())
                self.fixture(package, "4.0.0-1")

    def test_managed_reviews_reject_a_stale_paired_ring(self):
        control = self.managed_inputs()
        for name in ("librate-adjusting-pcm-ring3", "librate-adjusting-pcm-ring3-dev"):
            self.fixture(name, "3.0.0~alpha6-1")
        result = self.download(control=control, api_fixture=True, jitter=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / "managed-media").exists())

    def test_managed_debian_prerequisites_are_separate_from_phone(self):
        for arch in ("amd64", "arm64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                # No package manager runs. Record only the requested dependency lists.
                apt = root / "apt-get"
                apt.write_text(
                    "#!/bin/sh\nset -eu\nout=${2#Dir::Cache::archives=}\n"
                    "test -d \"$out/partial\"\nprintf '%s\\n' \"$@\" >\"$out/fake.deb\"\n"
                )
                apt.chmod(0o755)
                dpkg = root / "dpkg"
                dpkg.write_text(f'#!/bin/sh\n[ "$1" = --print-architecture ] && echo {arch}\n')
                dpkg.chmod(0o755)
                for group in ("managed-media", "echo-fixture"):
                    directory = root / group
                    directory.mkdir()
                    (directory / "SHA256SUMS").touch()
                subprocess.run(
                    ["sh", ROOT / "tools/stage-phone-systemd-apt.sh",
                     root / "phone-systemd", "libgsm1", "libspandsp2t64"],
                    check=True, env=dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"]),
                )
                for group in ("managed-systemd", "phone-systemd"):
                    args = (root / group / "fake.deb").read_text().splitlines()
                    for package in ("libgsm1", "libspandsp2t64", "libspeex1", "libspeexdsp1",
                                    "systemd", "iproute2", "libtirpc3t64", "libtirpc-common",
                                    "--download-only", "APT::Get::AllowUnauthenticated=false"):
                        self.assertIn(package, args)
                    for package in ("dbus", "dbus-daemon", "libopus0", "ffmpeg", "libswresample5"):
                        self.assertEqual(package in args, group == "managed-systemd")
                    for package in ("systemd-sysv", "systemd-container", "libfdisk1"):
                        self.assertEqual(package in args, group == "managed-systemd")

    def media_inputs(self):
        self.paths.update({
            MEDIA: "usr/libexec/rpt-advanced-media",
            FACADE: f"usr/lib/{self.triplet}/librptadvmedia.so.1",
            CROSSPOINT: f"usr/lib/{self.triplet}/librptadv_audio_crosspoint.so.1",
            CROSSPOINT_DEV: "usr/include/rptadv_audio_crosspoint_v1.h",
        })
        self.fixture(MEDIA, "1.2.3", extra=MEDIA_FILES, depends=WORKER_DEPENDS)
        self.fixture(FACADE, "2.0.0-1")
        for package in (CROSSPOINT, CROSSPOINT_DEV):
            self.fixture(package, "1.2.3")

    def test_media_facade_requires_descriptor_support_even_with_a_weaker_dependency(self):
        self.media_inputs()
        control = "Package: rpt-advanced\nDepends: rpt-advanced-media (>= 1.2.3)\n"
        self.fixture(MEDIA, "1.2.3", extra=MEDIA_FILES, depends="librptadvmedia1 (>= 0.1.0~alpha2-1)")
        for version, compatible in (("0.1.0~alpha2-2", False), ("0.1.0~alpha3-1", True)):
            with self.subTest(version=version):
                self.output = self.root / f"facade-{version}"
                self.output.mkdir()
                self.fixture(FACADE, version)
                result = self.download(control=control, api_runtime=True)
                self.assertEqual(result.returncode == 0, compatible, result.stderr)
                self.assertEqual((self.output / "media-runtime").exists(), compatible)

    def test_media_rejects_missing_or_unpaired_providers(self):
        control = "Package: rpt-advanced\nDepends: rpt-advanced-media (>= 1.2.3)\n"
        self.media_inputs()
        for missing in (CROSSPOINT, CROSSPOINT_DEV, FACADE):
            with self.subTest(missing=missing):
                self.assertNotEqual(self.download(control=control, api_runtime=True, missing=missing).returncode, 0)
                self.assertFalse((self.output / "media-runtime").exists())
        # Give every candidate a clean staging directory. Two matching SDK
        # and runtime versions still fail when the worker version differs.
        for i, (runtime, sdk, facade, depends) in enumerate((
            ("1.2.4", "1.2.4", "2.0.0-1", WORKER_DEPENDS),
            ("1.2.3", "1.2.3-0", "2.0.0-1", WORKER_DEPENDS),
            ("1.2.3", "1.2.3", "1.9.9-1", WORKER_DEPENDS),
            ("1.2.3", "1.2.3", "0.1.0~alpha2-1", "librptadvmedia1 (>= 0.1.0~alpha2-1)"),
            ("1.2.3", "1.2.3", "2.0.0-1", "libc6"),
            ("1.2.3", "1.2.3", "2.0.0-1", WORKER_DEPENDS + " | other"),
        )):
            with self.subTest(runtime=runtime, sdk=sdk, facade=facade, depends=depends):
                self.output = self.root / f"candidate-{i}"
                self.output.mkdir()
                self.fixture(CROSSPOINT, runtime)
                self.fixture(CROSSPOINT_DEV, sdk)
                self.fixture(FACADE, facade)
                self.fixture(MEDIA, "1.2.3", extra=MEDIA_FILES, depends=depends)
                self.assertNotEqual(self.download(control=control, api_runtime=True).returncode, 0)
                self.assertFalse((self.output / "media-runtime").exists())

    def test_media_only_stages_for_the_declared_installed_controller(self):
        self.media_inputs()
        control = "Package: rpt-advanced\nDepends: libc6, rpt-advanced-media (>= 1.2.3)\n"
        for other, image in ((control, False), (control.replace("Package: rpt-advanced", "Package: other"), True)):
            result = self.download("production", other, api_runtime=image, jitter=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(list(self.output.iterdir()))
            self.assertFalse((self.root / "log").exists())
        result = self.download("production", control, api_runtime=True, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = next(self.repo.glob(f"{MEDIA}_*.deb"))
        self.assertCountEqual((self.root / "log").read_text().splitlines(),
                              [MEDIA, CROSSPOINT, CROSSPOINT_DEV, FACADE])
        self.assertEqual({p.name.split("_")[0] for p in self.output.iterdir()},
                         {"media-runtime", CROSSPOINT, CROSSPOINT_DEV, FACADE})
        self.assertEqual((self.output / "media-runtime" / archive.name).read_bytes(), archive.read_bytes())

    def test_media_requires_one_current_native_package_and_both_services(self):
        self.media_inputs()
        clause = "rpt-advanced-media (>= 1.2.3)"
        control = f"Package: rpt-advanced\nDepends: libc6,\n {clause}\n"
        for replacement in (clause + " | other", clause + ", " + clause, clause.replace(">=", "<<")):
            bad = control.replace(clause, replacement)
            self.assertNotEqual(self.download(control=bad, api_runtime=True).returncode, 0)
        self.assertFalse((self.root / "log").exists())
        self.assertNotEqual(self.download(control=control, api_runtime=True, missing=MEDIA).returncode, 0)
        changes = (
            {"arch": "all"}, {"omit": True}, {"duplicate": True}, {"version": "1.2.2"},
            *({"extra": MEDIA_FILES[:i] + MEDIA_FILES[i + 1:]} for i in range(len(MEDIA_FILES))),
        )
        for index, change in enumerate(changes):
            with self.subTest(change=change):
                self.output = self.root / f"worker-{index}"
                self.output.mkdir()
                self.fixture(MEDIA, "1.2.3", extra=MEDIA_FILES, depends=WORKER_DEPENDS)
                version = "1.2.4" if change.get("duplicate") else "1.2.3"
                options = {"version": version, "extra": MEDIA_FILES, **change}
                if "version" in change:
                    for package in (CROSSPOINT, CROSSPOINT_DEV):
                        self.fixture(package, change["version"])
                self.fixture(MEDIA, depends=WORKER_DEPENDS, **options)
                self.assertNotEqual(self.download(control=control, api_runtime=True).returncode, 0)
                self.assertFalse((self.output / "media-runtime").exists())

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "packages"
        self.output.mkdir()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.arch = subprocess.check_output(
            ["dpkg", "--print-architecture"], text=True
        ).strip()
        self.triplet = subprocess.check_output(
            ["dpkg-architecture", "-qDEB_HOST_MULTIARCH"], text=True
        ).strip()
        self.paths = {
            MANAGEMENT: "usr/bin/rpt-advanced-store",
            PRODUCT: f"usr/lib/{self.triplet}/rpt_advanced/librptadv_product.so.3",
            CLI: "usr/bin/rpt-advanced-cli",
            JITTER: "usr/lib/jitter",
        }
        for name in self.paths:
            self.fixture(name, FIRST if name == MANAGEMENT else FLOOR)
        self.paths[LANG] = "usr/share/rpt-advanced/messages/v1/en-US.ftl"
        self.fixture(LANG, "1.0.0-1", arch="all", multi="foreign")

    def fixture(self, name, version, *, arch=None, multi=None, omit=False, duplicate=False, extra=(), depends=""):
        arch = arch or self.arch
        if not duplicate:
            for old in self.repo.glob(name + "_*.deb"):
                old.unlink()
        with tempfile.TemporaryDirectory() as work:
            tree = Path(work)
            (tree / "DEBIAN").mkdir()
            (tree / "DEBIAN/control").write_text(
                f"Package: {name}\nVersion: {version}\nArchitecture: {arch}\nMaintainer: Test <test@example.invalid>\nDescription: fixture\n"
                + (f"Multi-Arch: {multi}\n" if multi else "")
                + (f"Depends: {depends}\n" if depends else "")
            )
            for path in (*extra, *(() if omit else (self.paths[name],))):
                data = tree / path
                data.parent.mkdir(parents=True, exist_ok=True)
                data.write_text(name)
                data.chmod(0o755)
            subprocess.run(
                [
                    "dpkg-deb",
                    "--build",
                    "--root-owner-group",
                    tree,
                    self.repo / f"{name}_{version}_{arch}.deb",
                ],
                capture_output=True,
                check=True,
            )

    def download(
        self, layout=".", control=SPLIT, missing="", *, jitter=True,
        api_fixture=False, api_runtime=False,
    ):
        source = self.root / layout
        (source / ".github").mkdir(parents=True, exist_ok=True)
        (source / "debian").mkdir(exist_ok=True)
        (source / "debian/control").write_text(control)
        (source / ".github/dependencies.json").write_text("[]")
        if jitter:
            for previous in self.output.glob(JITTER + "_*.deb"):
                previous.unlink()
            archive = next(self.repo.glob(JITTER + "_*.deb"))
            (self.output / archive.name).write_bytes(archive.read_bytes())
        return subprocess.run(
            ["bash", "-c", APT + textwrap.dedent(DOWNLOAD)],
            cwd=self.root,
            env=dict(
                os.environ,
                GITHUB_WORKSPACE=str(self.root),
                MANIFEST_PATH=f"{layout}/.github/dependencies.json",
                directory=str(self.output),
                UNPUBLISHED=missing,
                INSTALL_API_FIXTURE=str(api_fixture).lower(),
                STAGE_API_RUNTIME=str(api_runtime).lower(),
                GITHUB_ACTION_PATH=str(ROOT / ".github/actions/install-shared-dependencies"),
                RUNNER_TEMP=str(self.root),
                GITHUB_OUTPUT=str(self.root / "github-output"),
            ),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_api_only_installed_runtime_lanes_stage_one_signed_native_archive(self):
        self.paths[API] = "usr/bin/rpt-advanced-api"
        self.fixture(API, API_FLOOR)
        self.assertEqual(self.download(control=API_CONTROL).returncode, 0)
        self.assertEqual(self.download(control="Package: rpt-advanced\nDepends: libc6\n",
                                       api_fixture=True).returncode, 0)
        self.assertFalse((self.root / "log").exists())
        result = self.download(control=API_CONTROL, api_fixture=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "log").read_text().splitlines(), [API])
        output = (self.root / "github-output").read_text().removeprefix("api_package=").strip()
        package = Path(output)
        self.assertEqual(package.parent.parent, self.root)
        self.assertTrue(package.parent.name.startswith("rpt-api-fixture."))
        self.assertEqual(package.read_bytes(), next(self.repo.glob(f"{API}_*.deb")).read_bytes())
        self.assertFalse(any(self.output.rglob(f"{API}_*.deb")))

    def test_test_image_stages_signed_api_without_host_install(self):
        self.paths[API] = "usr/bin/rpt-advanced-api"
        self.fixture(API, API_FLOOR)
        result = self.download(
            control="Package: rpt-advanced\nDepends: libc6\n", api_runtime=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.output / "api").exists())
        result = self.download(control=API_CONTROL.split("\n\n")[0], api_runtime=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        official = next(self.repo.glob(f"{API}_*.deb"))
        package = self.output / "api" / official.name
        self.assertTrue(package.is_file(), "missing signed API in image build context")
        self.assertEqual(package.read_bytes(), official.read_bytes())
        self.assertFalse((self.root / "github-output").exists())
        self.assertFalse(any(self.output.glob(f"{API}_*.deb")))

    def gateway_packages(self):
        for name, version in GATEWAYS.items():
            self.paths[name] = f"usr/libexec/{name}"
            self.fixture(name, version, extra=gateway_units(name))
        return "Package: rpt-advanced\nDepends: libc6, " + ", ".join(
            f"{name} (>= {version})" for name, version in GATEWAYS.items()
        ) + "\n"

    def echo_packages(self):
        worker = "rpt-advanced-echolink-gateway"
        lib = f"usr/lib/{self.triplet}"
        runtimes = {
            "librptadvecholink1": f"{lib}/librptadv_echolink.so.1",
            "librptadv-gateway-pcm1": f"{lib}/librptadv_gateway_pcm.so.1",
            "librptadv-codec-gsm1": f"{lib}/librptadv_codec_gsm.so.1",
            "librptadv-codec-speex1": f"{lib}/librptadv_codec_speex.so.1",
            JITTER: f"{lib}/rpt_advanced/librptadv_jitter_adapter.so.1",
            "librptadv-control-standalone-adapter1": f"{lib}/rpt_advanced/librptadv_control_standalone_adapter.so.1",
        }
        self.paths[worker] = f"usr/libexec/{worker}"
        self.fixture(worker, GATEWAYS[worker], extra=gateway_units(worker))
        self.paths.update(runtimes)
        for name in runtimes:
            self.fixture(name, "1.0.0-1")
        return (worker, *runtimes)

    def test_echo_fixture_uses_signed_closure_only_for_selected_controller(self):
        names = self.echo_packages()
        control = f"Package: rpt-advanced\nDepends: libc6,\n {names[0]} (>= {GATEWAYS[names[0]]})\n"
        fixture = self.output / "echo-fixture"
        for other, enabled in [(control.replace("rpt-advanced\n", "other\n"), True), (control, False)]:
            result = self.download(control=other, api_fixture=enabled, jitter=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(fixture.exists())
        self.assertFalse((self.root / "log").exists())
        result = self.download(control=self.gateway_packages(), api_fixture=True, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual((self.root / "log").read_text().splitlines(), names)
        self.assertEqual(list(self.output.iterdir()), [fixture])
        self.assertEqual(len(list(fixture.glob("*.deb"))), len(names))
        self.assertEqual(len((fixture / "SHA256SUMS").read_text().splitlines()), len(names))
        subprocess.run(["sha256sum", "--strict", "--quiet", "-c", "SHA256SUMS"], cwd=fixture, check=True)
        for name in names:
            archive = next(self.repo.glob(f"{name}_*.deb"))
            self.assertEqual((fixture / archive.name).read_bytes(), archive.read_bytes())

    def test_echo_fixture_rejects_incomplete_or_mismatched_inputs_before_handoff(self):
        worker, library, pcm, *rest = self.echo_packages()
        clause = f"{worker} (>= {GATEWAYS[worker]})"
        control = f"Package: rpt-advanced\nDepends: libc6, {clause}\n"

        def rejected(text=control, missing=""):
            result = self.download(control=text, missing=missing, api_fixture=True, jitter=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((self.output / "echo-fixture").exists())

        rejected(missing=rest[0])
        rejected(control.replace("alpha2", "alpha3"))
        rejected(control.replace(clause, clause + " | other"))
        rejected(control.replace(clause, f"{clause}, {clause}"))
        for name, options in [(library, {"arch": "all"}), (pcm, {"omit": True}),
                              (JITTER, {"duplicate": True}), (worker, {"extra": gateway_units(worker)[:1]})]:
            with self.subTest(package=name):
                self.fixture(name, "2.0.0-1", **options)
                rejected()
                self.fixture(name, "1.0.0-1")

    def test_gateway_image_only_stages_declared_signed_workers(self):
        control = self.gateway_packages()
        directory = self.output / "gateways"
        # Only direct dependencies of the selected controller activate the split.
        other = control.replace("Package: rpt-advanced", "Package: unrelated")
        result = self.download("production", other, api_runtime=True, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(directory.exists())
        self.assertFalse((self.root / "log").exists())
        result = self.download(control=control, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(directory.exists())
        result = self.download("production", control, api_runtime=True, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.output.iterdir()), [directory])
        self.assertCountEqual((self.root / "log").read_text().splitlines(), GATEWAYS)
        self.assertEqual(len(list(directory.iterdir())), len(GATEWAYS))
        for name in GATEWAYS:
            archive = next(self.repo.glob(f"{name}_*.deb"))
            self.assertEqual((directory / archive.name).read_bytes(), archive.read_bytes())

    def test_gateway_image_does_not_stage_quality_fixture_dependencies(self):
        control = self.gateway_packages().replace(", ", ",\n ")
        result = self.download("production", control, api_runtime=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual((self.root / "log").read_text().splitlines(), GATEWAYS)
        self.assertEqual({p.name for p in self.output.iterdir() if p.is_dir()}, {"gateways"})

    def test_gateway_image_rejects_partial_and_ambiguous_dependencies(self):
        control = self.gateway_packages()
        dependency = "rpt-advanced-asl-gateway (>= 0.1.0~alpha5-1)"
        for bad in ("libc6", dependency + " | other", dependency + ", " + dependency,
                    dependency.replace(">=", "<<")):
            with self.subTest(bad=bad):
                result = self.download(control=control.replace(dependency, bad), api_runtime=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.output / "gateways").exists())
        self.assertFalse((self.root / "log").exists())

    def test_gateway_image_rejects_unpublished_stale_or_invalid_worker(self):
        control = self.gateway_packages()
        name = "rpt-advanced-asl-gateway"
        units = gateway_units(name)
        self.assertNotEqual(self.download(control=control, api_runtime=True, missing=name).returncode, 0)
        for change in ({"arch": "all"}, {"omit": True}, {"extra": units[1:]},
                       {"extra": units[:-1]}, {"duplicate": True}):
            with self.subTest(change=change):
                options = {"extra": units, **change}
                self.fixture(name, GATEWAYS[name], extra=units)
                self.fixture(name, "0.1.0~alpha6-1", **options)
                self.assertNotEqual(self.download(control=control, api_runtime=True).returncode, 0)
                self.assertFalse((self.output / "gateways").exists())
        self.fixture(name, GATEWAYS[name], extra=units)
        result = self.download(control=control.replace("alpha5", "alpha6"), api_runtime=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / "gateways").exists())

    def test_test_image_rejects_api_older_than_controller_requires(self):
        self.paths[API] = "usr/bin/rpt-advanced-api"
        self.fixture(API, "0.1.0~alpha2-1")
        self.assertNotEqual(self.download(control=API_CONTROL, api_runtime=True).returncode, 0)
        self.assertFalse((self.output / "api").exists())

    def test_api_fixture_rejects_ambiguous_control_and_bad_native_packages(self):
        self.paths[API] = "usr/bin/rpt-advanced-api"
        other_arch = "arm64" if self.arch == "amd64" else "amd64"
        for version, options in (
            ("0.1.0~alpha2-1", {}),
            (API_FLOOR, {"arch": other_arch}),
            (API_FLOOR, {"omit": True}),
        ):
            with self.subTest(version=version, options=options):
                self.fixture(API, version, **options)
                self.assertNotEqual(self.download(control=API_CONTROL, api_fixture=True).returncode, 0)
        self.fixture(API, API_FLOOR)
        first, second = API_CONTROL.split("\n\n")
        for control in (second, first + "\n\n" + second.replace("alpha3", "alpha2"),
                        API_CONTROL.replace("(>= ", "(<< "),
                        API_CONTROL.replace(f"{API} (>= {API_FLOOR})", f"{API} (>= {API_FLOOR}) | libc6")):
            with self.subTest(control=control):
                self.assertNotEqual(self.download(control=control, api_fixture=True).returncode, 0)
        self.assertFalse((self.root / "github-output").exists())

    def test_fixture_install_uses_production_account_and_no_removals(self):
        install = ACTION.split("    - name: Install signed controller fixture API\n", 1)[1]
        program = textwrap.dedent(install.split("      run: |\n", 1)[1])
        mocks = r"""
getent() {
  test "$*" = "passwd rpt-advanced" && test "$EXISTING_ACCOUNT" = true
}
adduser() {
  printf 'adduser %s\n' "$*" >> "$GITHUB_WORKSPACE/install-log"
}
apt-get() {
  printf 'apt-get %s\n' "$*" >> "$GITHUB_WORKSPACE/install-log"
  touch "$GITHUB_WORKSPACE/api-executable"
  chmod +x "$GITHUB_WORKSPACE/api-executable"
}
"""
        for existing in (False, True):
            with self.subTest(existing=existing):
                fixture_dir = self.root / "rpt-api-fixture"
                fixture_dir.mkdir()
                fixture = fixture_dir / "rpt-advanced-api.deb"
                fixture.touch()
                log = self.root / "install-log"
                log.write_text("")
                result = subprocess.run(
                    ["bash", "-c", mocks + program.replace(
                        "/usr/bin/rpt-advanced-api", '"$GITHUB_WORKSPACE/api-executable"')],
                    env=dict(os.environ, API_PACKAGE=str(fixture),
                             GITHUB_WORKSPACE=str(self.root), EXISTING_ACCOUNT=str(existing).lower()),
                    text=True, capture_output=True, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = log.read_text().splitlines()
                if not existing:
                    self.assertEqual(lines.pop(0), "adduser --system --group --home /var/lib/rpt-advanced "
                                     "--no-create-home --shell /usr/sbin/nologin rpt-advanced")
                self.assertEqual(lines, [f"apt-get install --no-remove --no-install-recommends -y {fixture}"])
                self.assertFalse(fixture_dir.exists())

    def test_only_verify_and_coverage_opt_into_api_fixture(self):
        quality = (ROOT / ".github/workflows/quality.yml").read_text()
        self.assertEqual(quality.count("          api-fixture:"), 2)
        self.assertIn("api-fixture: ${{ matrix.task == 'verify' }}", quality)
        self.assertIn("api-fixture: 'true'", quality.split("  coverage:", 1)[1])
        others = (ROOT / ".github/workflows").glob("*.yml")
        self.assertFalse(any("api-fixture:" in other.read_text() for other in others
                             if other.name != "quality.yml"))

    def provider(self, name, version=FIRST):
        runtime = f"librptadv{name}1"
        sdk = f"librptadv{name}-dev"
        self.paths[runtime] = f"usr/lib/{self.triplet}/librptadv{name}.so.1"
        self.paths[sdk] = f"usr/include/rptadv{name}/rptadv{name}.h"
        self.fixture(runtime, version)
        self.fixture(sdk, version)
        return f" librptadv{name}-dev (>= {version}),\n"

    def test_status_and_authoring_use_declared_signed_pairs_only(self):
        control = self.provider("status") + self.provider("controllerapi")
        result = self.download(layout="production", control=control)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            {p.name.split("_")[0] for p in self.output.iterdir()},
            {JITTER, "librptadvstatus1", "librptadvstatus-dev",
             "librptadvcontrollerapi1", "librptadvcontrollerapi-dev"},
        )

    def test_declared_provider_rejects_missing_wrong_and_mismatched_sdk(self):
        control = self.provider("status")
        name = "librptadvstatus-dev"
        self.assertNotEqual(self.download(control=control, missing=name).returncode, 0)
        for version, kwargs in (
            (FIRST, {"arch": "all"}),
            (FIRST, {"omit": True}),
            ("0.1.0~alpha2-1", {}),
        ):
            self.fixture(name, version, **kwargs)
            with self.subTest(version=version, kwargs=kwargs):
                self.assertNotEqual(self.download(control=control).returncode, 0)
        control = self.provider("status", "0.1.0~alpha0-1")
        self.assertNotEqual(self.download(control=control.replace("alpha0", "alpha1")).returncode, 0)

    def test_media_build_inputs_stay_out_of_clean_runtime(self):
        control = self.provider("media")
        adapters = {"librptadvmedia-dev"}
        for kind in ("file", "speech"):
            base = f"librptadv-{kind}-adapter"
            lib = f"usr/lib/{self.triplet}/rpt_advanced/librptadv_{kind}_adapter.so.2"
            self.paths[base + "2"] = lib
            self.paths[base + "-dev"] = f"usr/include/rpt_advanced/{kind}/rptadv_{kind}_adapter.h"
            for suffix in ("2", "-dev"):
                self.fixture(base + suffix, "0.1.0~alpha30-1")
                adapters.add(base + suffix)
        result = self.download(control=control)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            {p.name.split("_")[0] for p in self.output.glob("*.deb")},
            {JITTER, "librptadvmedia1"},
        )
        self.assertEqual(
            {p.name.split("_")[0] for p in (self.output / "media-sdk").glob("*.deb")},
            adapters,
        )
        self.assertIn('packages+=("$directory/media-sdk"/*.deb)', INSTALL)
        self.assertIn("/tmp/dependencies/media-sdk/*.deb", (ROOT / "containers/quality.Dockerfile").read_text())
        docker = (ROOT / "containers/test.Dockerfile").read_text()
        clean, build = docker.split(" AS build\n")
        self.assertNotIn("media-sdk", clean)
        self.assertIn("/tmp/dependencies/media-sdk/*.deb", build)

        # Product can still import the facade at build time. Reuse the signed
        # pair and keep its build-only adapters away from the worker.
        self.media_inputs()
        self.output = self.root / "paired"
        self.output.mkdir()
        (self.root / "log").write_text("")
        control = ("Source: fixture\nBuild-Depends: librptadv-audio-crosspoint-dev (>= 0.1.1),\n"
                   + self.provider("media", "2.0.0-1")
                   + "\nPackage: rpt-advanced\nDepends: rpt-advanced-media (>= 1.2.3)\n")
        result = self.download(control=control, api_runtime=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        requested = (self.root / "log").read_text().splitlines()
        for name in (MEDIA, CROSSPOINT, CROSSPOINT_DEV, FACADE):
            self.assertEqual(requested.count(name), 1)
        self.assertEqual({p.name.split("_")[0] for p in (self.output / "media-sdk").glob("*.deb")}, adapters)

    def test_legacy_source_does_not_request_a_management_package(self):
        result = self.download(control="Package: rpt-advanced\nDepends: libc6\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "log").exists())
        self.assertFalse((self.output / "management").exists())

    def test_nested_source_uses_signed_packages_and_existing_bootstrap(self):
        result = self.download("production")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(
            (self.root / "log").read_text().splitlines(), [MANAGEMENT, PRODUCT, CLI]
        )
        self.assertCountEqual(
            [p.name.split("_")[0] for p in (self.output / "management").glob("*.deb")],
            [MANAGEMENT, PRODUCT, CLI],
        )
        self.assertEqual(len(list(self.output.glob("*.deb"))), 1)

    def test_english_catalog_uses_signed_apt_once_across_dependency_stanzas(self):
        result = self.download("production", control=SPLIT + ENGLISH * 2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(
            (self.root / "log").read_text().splitlines(), [MANAGEMENT, PRODUCT, CLI, LANG]
        )
        archive = next(self.repo.glob(LANG + "_*.deb"))
        self.assertEqual((self.output / archive.name).read_bytes(), archive.read_bytes())

    def test_required_catalog_rejects_absent_or_incompatible_packages(self):
        self.assertEqual(self.download(control=ENGLISH, missing=LANG).returncode, 100)
        for version, arch, multi, omit in (
            ("0.9-1", "all", "foreign", False),
            ("2.0-1", "all", "foreign", False),
            ("1.0.0-1", self.arch, "foreign", False),
            ("1.0.0-1", "all", None, False),
            ("1.0.0-1", "all", "foreign", True),
        ):
            with self.subTest(version=version, arch=arch, multi=multi, omit=omit):
                for previous in self.output.glob(LANG + "_*.deb"):
                    previous.unlink()
                self.fixture(LANG, version, arch=arch, multi=multi, omit=omit)
                self.assertNotEqual(self.download(control=ENGLISH).returncode, 0)

    def test_native_integration_installs_helper_and_released_provider_together(self):
        result = self.download(control=SPLIT + ENGLISH, jitter=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.root / "install"
        fake = r"""
set -eu
apt-get() {
    if [[ $1 == update ]]; then return; fi
    printf '%s\n' "$@" > "$INSTALL_LOG"
}
ldconfig() { :; }
"""
        result = subprocess.run(
            ["bash", "-c", fake + textwrap.dedent(INSTALL)],
            cwd=self.root,
            env=dict(
                os.environ,
                INSTALL_PACKAGES="true",
                directory=str(self.output),
                INSTALL_LOG=str(log),
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(
            [
                Path(line).name.split("_")[0]
                for line in log.read_text().splitlines()
                if line.endswith(".deb")
            ],
            [MANAGEMENT, PRODUCT, CLI, JITTER, LANG],
        )

    def test_a_missing_release_blocks_new_sources_even_when_the_controller_is_available(
        self,
    ):
        result = self.download(missing=MANAGEMENT)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.output / "management").exists())

    def test_stale_mixed_or_ambiguous_artifacts_fail_closed(self):
        for name, version, kwargs in [
            (MANAGEMENT, "0.1.0~alpha0-1", {}),
            (MANAGEMENT, FIRST, {"arch": "all"}),
            (MANAGEMENT, FIRST, {"omit": True}),
            (MANAGEMENT, "0.1.0~alpha2-1", {"duplicate": True}),
            (PRODUCT, "0.1.0~alpha28-1", {}),
            (CLI, "0.1.0~alpha28-1", {}),
            (JITTER, "0.1.0~alpha28-1", {}),
            (PRODUCT, FLOOR, {"omit": True}),
        ]:
            with self.subTest(package=name, version=version, options=kwargs):
                self.fixture(name, version, **kwargs)
                self.assertNotEqual(self.download().returncode, 0)
                self.assertFalse((self.output / "management").exists())
                self.fixture(name, FIRST if name == MANAGEMENT else FLOOR)

    def test_source_checkout_can_raise_the_dependency_floor(self):
        self.assertNotEqual(
            self.download(control=SPLIT.replace("alpha1", "alpha2")).returncode, 0
        )


class InstalledImage(unittest.TestCase):
    def test_only_the_signed_helper_joins_the_source_package_transaction(self):
        image = (ROOT / "containers/test.Dockerfile").read_text()
        marker = "python3 /tmp/stage_test_image_packages.py / /test-packages"
        stage = image.split(marker, 1)[1].split("\n\nFROM ", 1)[0]
        stage = stage.replace("/tmp/dependencies/", "dependencies/")
        stage = stage.replace("/test-packages", "test-packages")
        for split, count in ((False, 0), (True, 0), (True, 1), (True, 2)):
            with (
                self.subTest(split=split, count=count),
                tempfile.TemporaryDirectory() as work,
            ):
                root = Path(work)
                (root / "debian").mkdir()
                (root / "debian/control").write_text(
                    SPLIT if split else "Package: rpt-advanced\n"
                )
                output = root / "test-packages"
                output.mkdir()
                if count:
                    signed = root / "dependencies/management"
                    signed.mkdir(parents=True)
                    for name in (PRODUCT, CLI):
                        (signed / f"{name}_old_amd64.deb").touch()
                        (output / f"{name}_source_amd64.deb").touch()
                    for i in range(count):
                        (signed / f"{MANAGEMENT}_{i}_amd64.deb").touch()
                result = subprocess.run(
                    ["sh", "-ec", "true" + stage],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    result.returncode == 0, not split or count == 1, result.stderr
                )
                self.assertFalse(list(output.glob("*_old_*.deb")))
                self.assertEqual(
                    len(list(output.glob(MANAGEMENT + "_*.deb"))), int(count == 1)
                )

    def test_quality_image_adds_the_helper_and_its_released_runtime_as_one_set(self):
        image = (ROOT / "containers/quality.Dockerfile").read_text()
        self.assertIn("/tmp/dependencies/management/*.deb", image)
        self.assertIn('sip-tester "$@"', image)


if __name__ == "__main__":
    unittest.main()
