"""Compare actual .deb archive metadata, bytes and selection provenance."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

manifest, packages, out = map(Path, sys.argv[1:])
pins = json.loads(manifest.read_text())
names = [(name, item["repository"], item["sha"]) for item in pins for name in item["packages"]]
candidates = {name: f"git:{repo}@{sha}" for name, repo, sha in names}
if len(candidates) != len(names):
    raise ValueError("duplicate package in exact source manifest")
signed = {Path(line.split(maxsplit=1)[1].strip()).name: line.split()[0]
          for line in (out / "signed-before-candidates.sha256").read_text().splitlines()}
released = {}
for line in (out / "verified-release-assets.tsv").read_text().splitlines():
    filename, repo, tag, checksum = line.split("\t")
    if filename in released:
        raise ValueError(f"duplicate provider release asset: {filename}")
    released[filename] = (repo, tag, checksum)
seen = {}
rows = []
for path in sorted(packages.rglob("*.deb")):
    package, version, arch = (
        subprocess.check_output(
            ["dpkg-deb", "-f", path, field], text=True
        ).strip()
        for field in ("Package", "Version", "Architecture")
    )
    relative = path.relative_to(packages)
    sha = hashlib.file_digest(path.open("rb"), "sha256").hexdigest()
    case = "bootstrap" if relative.parts[0] == "bootstrap" else "selected"
    slot = (case, package, arch)
    if slot in seen:
        raise ValueError(f"ambiguous archive selection: {path} vs {seen[slot][0]}")
    if case == "bootstrap":
        origin = "signed-apt-bootstrap"
    elif package in candidates:
        if path.name in signed:
            raise ValueError(f"candidate overwrote prebuilt signed ABI archive: {path}")
        origin = candidates[package]
    elif path.name in signed:
        if sha != signed[path.name]:
            raise ValueError(f"signed release archive changed in place: {path}")
        origin = "signed-apt-release"
    else:
        repo, tag, expected = released[path.name]
        if sha != expected:
            raise ValueError(f"verified provider release archive changed: {path}")
        origin = f"github-release:{repo}@{tag}"
    seen[slot] = (str(relative), sha)
    rows.append((case, package, version, arch, sha, origin, str(relative)))
actual = {pkg for case, pkg, _ in seen if case == "selected"}
if len(actual) != 56 or len(candidates) != 36 or candidates.keys() - actual:
    raise ValueError(f"missing pinned package: {sorted(candidates.keys() - actual)}")
(out / "archive-inventory.tsv").write_text("".join("\t".join(row) + "\n" for row in sorted(rows)))
overlaps = []
for (case, package, arch), (_, sha) in seen.items():
    if case == "bootstrap" and (top := seen.get(("selected", package, arch))):
        overlaps.append((package, arch, sha, top[1], "identical" if sha == top[1] else "superseded"))
(out / "bootstrap-overlap.tsv").write_text("".join("\t".join(row) + "\n" for row in sorted(overlaps)))
