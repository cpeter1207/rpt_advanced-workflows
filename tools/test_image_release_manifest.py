"""Exercise the image release manifest with real, minimal Debian packages."""

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

SUBJECT = (
    Path(__file__).resolve().parents[1] / ".github/actions/image-release-manifest/manifest.py"
)


class ImageManifestTest(unittest.TestCase):
    """Publish exact package fields and real corresponding source digests."""

    def test_real_debian_metadata_and_source_archive(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            staging = folder / "stage"
            staging.mkdir()
            (staging / "DEBIAN").mkdir()
            control = staging / "DEBIAN/control"
            for architecture in ("arm64", "amd64", "all"):
                name = "demo-console" if architecture == "all" else "demo-provider"
                control.write_text(
                    f"Package: {name}\nVersion: 2:1.2.3~alpha4-1\n"
                    f"Architecture: {architecture}\nMaintainer: Example <test@example.invalid>\n"
                    "Description: Asset manifest fixture\n"
                )
                subprocess.run(
                    ["dpkg-deb", "--build", str(staging), str(folder / f"{name}_{architecture}.deb")],
                    check=True,
                    capture_output=True,
                )
            source = folder / "verified-source.tar.xz"
            source.write_bytes(b"source archive fixture")
            (folder / "native-binaries.tar.gz").write_bytes(b"not corresponding source")
            subprocess.run(
                ["python3", str(SUBJECT), str(folder), "example/project", "v1.2.3-alpha4",
                 "--source-archive", source.name],
                check=True,
                capture_output=True,
            )
            manifest = json.loads((folder / "release-manifest.json").read_text())
            self.assertEqual(manifest["repository"], "example/project")
            self.assertEqual(manifest["tag"], "v1.2.3-alpha4")
            packages = manifest["packages"]
            self.assertEqual({v["architecture"] for v in packages}, {"arm64", "all"})
            self.assertTrue(all(v["version"] == "2:1.2.3~alpha4-1" for v in packages))
            self.assertTrue(all(v["source"] == "example/project" for v in packages))
            for package in packages:
                filename = package["url"].split("/")[-1]
                self.assertEqual(package["sha256"], hashlib.sha256((folder / filename).read_bytes()).hexdigest())
            expected = {
                "url":"https://github.com/example/project/releases/download/v1.2.3-alpha4/verified-source.tar.xz",
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            }
            self.assertEqual(manifest["sources"], {"example/project": expected})


if __name__ == "__main__":
    unittest.main()
