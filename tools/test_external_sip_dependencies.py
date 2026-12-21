"""Exercise actual package-pair metadata checking with offline fixtures."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = "librptadv-sip-adapter2"
SDK = "librptadv-sip-adapter-dev"
VERSION = "0.1.0~alpha1-1"
ELF = "usr/lib/x86_64-linux-gnu/librptadv_sip_adapter.so.2"
HEADER = "usr/include/rptadv-sip-adapter/rptadv_sip_adapter.h"
SOFIA = "libsofia-sip-ua0"
SOFIA_ELF = "usr/lib/libsofia-sip-ua.so.0"
GUARD = "steps.shared-dependencies.outputs.external-sip != 'true'"


def package(root, name, path, version=VERSION, arch="amd64"):
    source = root / name
    (source / "DEBIAN").mkdir(parents=True)
    (source / "DEBIAN/control").write_text(
        f"Package: {name}\nVersion: {version}\nArchitecture: {arch}\n"
        "Maintainer: Fixture <fixture@example.invalid>\nDescription: Offline SIP fixture\n"
    )
    payload = source / path
    payload.parent.mkdir(parents=True)
    payload.write_bytes(b"offline fixture")
    archive = root / f"{name}_{version}_{arch}.deb"
    subprocess.run(["dpkg-deb", "--build", source, archive], check=True, capture_output=True)


def gate(root, control):
    action = (ROOT / ".github/actions/install-shared-dependencies/action.yml").read_text()
    helper = "        verify_native() {\n" + action.split(
        "        verify_native() {\n", 1
    )[1].split("        if [[ -f", 1)[0]
    guard_start = action.rindex('        if [[ -f "$GITHUB_WORKSPACE/$control" ]]', 0,
                               action.index("          sip_floor="))
    guard = action[guard_start:].split("        # Keep signed helper", 1)[0]
    assert "APT::Get::AllowUnauthenticated=false" in action
    (root / "debian").mkdir()
    (root / "debian/control").write_text(control)
    shell = (
        "control=debian/control; arch=amd64; multiarch=x86_64-linux-gnu\n"
        'signed_download() { printf "%s\\n" "$@" >> "$REQUESTS"; }\n'
        + textwrap.dedent(helper) + textwrap.dedent(guard)
    )
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", shell],
        cwd=root, capture_output=True, text=True, check=False,
        env={**os.environ, "GITHUB_WORKSPACE": str(root),
             "GITHUB_OUTPUT": str(root / "output"), "REQUESTS": str(root / "requests")},
    )


class ExternalSipTests(unittest.TestCase):
    def test_legacy_does_not_request_pair(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            result = gate(root, f"Source: legacy\nBuild-Depends: libsofia-sip-ua-dev\n\n"
                                f"Package: foo\nDepends: foo,\n {SDK} (>= {VERSION})\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((root / "requests").exists())
            self.assertFalse((root / "output").exists())

    def test_only_matching_native_pair_sets_output(self):
        for path, version, arch in ((HEADER, VERSION, "amd64"), (HEADER, "0.1.1", "amd64"),
                                    (HEADER, VERSION, "all"), ("usr/include/foreign.h", VERSION, "amd64")):
            with self.subTest(path=path, version=version, arch=arch), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                package(root, RUNTIME, ELF)
                package(root, SDK, path, version, arch)
                package(root, SOFIA, SOFIA_ELF, "1.13.19-0")
                result = gate(root, f"Source: candidate\nBuild-Depends: cargo,\n {SDK} (>= {VERSION}) <!nocheck>\n")
                expected = (path, version, arch) == (HEADER, VERSION, "amd64")
                self.assertEqual((root / "requests").read_text().splitlines(),
                                 [RUNTIME, SDK, SOFIA] if expected else [RUNTIME, SDK])
                self.assertEqual(result.returncode == 0, expected, result.stderr)
                self.assertEqual((root / "output").exists(), expected)
                if expected:
                    self.assertEqual((root / "output").read_text(), "external_sip=true\n")

    def test_external_sip_requires_sofia_runtime_only(self):
        for version in (None, "1.13.18-0"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                package(root, RUNTIME, ELF)
                package(root, SDK, HEADER)
                if version:
                    package(root, SOFIA, SOFIA_ELF, version)
                result = gate(root, f"Source: candidate\nBuild-Depends: {SDK} (>= {VERSION}) <!nocheck>\n")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((root / "requests").read_text().splitlines(), [RUNTIME, SDK, SOFIA])
                self.assertFalse((root / "output").exists())

    def test_gateway_and_crosspoint_pairs_without_sip(self):
        pairs = (("librptadv-gateway-pcm", "0.1.0~alpha2-1", "librptadv_gateway_pcm",
                  "rptadv_gateway_pcm_v1.h"),
                 ("librptadv-audio-crosspoint", "0.1.1-1", "librptadv_audio_crosspoint",
                  "rptadv_audio_crosspoint_v1.h"))
        for bad in (False, True):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                for name, version, elf, header in pairs:
                    package(root, name + "1", f"usr/lib/x86_64-linux-gnu/{elf}.so.1", version)
                    package(root, name + "-dev", f"usr/include/{header}", version,
                            "arm64" if bad and "crosspoint" in name else "amd64")
                result = gate(root, "Source: candidate\nBuild-Depends: cargo,\n"
                              + ",\n".join(f" {name}-dev (>= {version})"
                                           for name, version, _, _ in pairs) + "\n")
                self.assertEqual(result.returncode == 0, not bad, result.stderr)
                self.assertEqual((root / "requests").read_text().splitlines(), [
                    package_name for name, _, _, _ in pairs
                    for package_name in (name + "1", name + "-dev")
                ])
                self.assertFalse((root / "output").exists())

    def test_sofia_steps_remain_guarded(self):
        for name, total in (("preflight", 1), ("quality", 3), ("documentation", 1), ("release", 2)):
            text = (ROOT / f".github/workflows/{name}.yml").read_text()
            self.assertEqual(text.count(GUARD), total, name)
        release = (ROOT / ".github/workflows/release.yml").read_text()
        self.assertIn("if: needs.packages.outputs.external-sip != 'true'", release)

    def test_image_uses_signed_sofia_or_builds_the_legacy_pair(self):
        image = (ROOT / "containers/test.Dockerfile").read_text()
        stage = image.split(" AS sofia\n", 1)[1].split("\n\nFROM ", 1)[0]
        command = stage.split("\nRUN ", 1)[1].removeprefix(
            "--mount=from=dependencies,target=/tmp/dependencies,ro \\\n"
        )
        runtime = f"{SOFIA}_1.13.19-0_amd64.deb"
        sdk = f"{SDK}_{VERSION}_amd64.deb"
        development = "libsofia-sip-ua-dev_1.13.19-0_amd64.deb"
        local_pair = {runtime: "local", development: "local"}
        # Use the same filename to catch replacement of the authenticated bytes.
        program = (
            f'python3() {{ mkdir "$2" && echo local > "$2/{runtime}" && '
            f'echo local > "$2/{development}"; }}\n'
            + command.replace("apt-get ", ": ").replace("/tmp/dependencies/", "dependencies/")
            .replace("/sofia-packages", "sofia-packages")
        )
        for inputs, expected in (
            ((), local_pair),
            ((sdk, runtime), {runtime: "signed"}),
            ((sdk,), None),
            ((runtime,), None),
            ((sdk, runtime, f"{SOFIA}_1.13.20-0_amd64.deb"), None),
        ):
            with self.subTest(inputs=inputs), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                deps = root / "dependencies"
                deps.mkdir()
                for name in inputs:
                    (deps / name).write_text("signed")
                result = subprocess.run(["sh", "-ec", program], cwd=root,
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode == 0, expected is not None, result.stderr)
                if expected:
                    output = root / "sofia-packages"
                    self.assertEqual({p.name: p.read_text().strip() for p in output.glob("*.deb")},
                                     expected)

    def test_release_package_assets_follow_the_two_profiles(self):
        release = (ROOT / ".github/workflows/release.yml").read_text()
        steps = release.split("      - name: Build Debian packages\n", 1)[1]
        shell = textwrap.dedent(steps.split("        run: |\n", 1)[1].split("      - uses:", 1)[0])
        for external in ("true", ""):
            with self.subTest(external=external), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                workspace = root / "source"
                workspace.mkdir()
                sofia = workspace / "sofia-packages"
                if not external:
                    sofia.mkdir()
                    (sofia / "legacy.deb").touch()
                build = root / "dpkg-buildpackage"
                build.write_text("#!/bin/sh\ntouch ../controller.deb\n")
                build.chmod(0o755)
                subprocess.run(
                    ["sh", "-ec", shell], cwd=workspace, check=True,
                    env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "EXTERNAL_SIP": external},
                )
                files = {path.name for path in (workspace / "release-packages").iterdir()}
                self.assertEqual(files, {"controller.deb"} if external else {"controller.deb", "legacy.deb"})

if __name__ == "__main__":
    unittest.main()
