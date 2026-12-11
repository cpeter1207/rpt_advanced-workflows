"""Inventory the real pre-strip ELF files and packaged tar members."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def elf(path):
    notes = subprocess.check_output(["readelf", "-n", path], text=True)
    build_id = re.search(r"Build ID: ([0-9a-f]+)", notes)
    debuglink = subprocess.check_output(
        ["readelf", "-x", ".gnu_debuglink", path],
        stderr=subprocess.DEVNULL, text=True,
    )
    return {
        "build_id": build_id.group(1) if build_id else None,
        "debuglink": debuglink.splitlines()[2:],
    }


def emit(**entry):
    print(json.dumps(entry, sort_keys=True))


build, packages = map(Path, sys.argv[1:])
for candidate in sorted(build.rglob("*.so.*")):
    if candidate.is_file() and not candidate.is_symlink():
        data = candidate.read_bytes()
        if data.startswith(b"\x7fELF"):
            emit(stage="prestrip", name=str(candidate.relative_to(build)),
                 sha256=digest(data), **elf(candidate))
for archive in sorted(packages.glob("*.deb")):
    for member in ("ctrl", "fsys"):
        with subprocess.Popen(
            ["dpkg-deb", f"--{member}-tarfile", archive], stdout=subprocess.PIPE
        ) as decoder:
            with tarfile.open(fileobj=decoder.stdout, mode="r|") as tar:
                for entry in tar:
                    item = dict(name=entry.name, package=archive.name,
                                stage=member, mode=entry.mode, uid=entry.uid,
                                gid=entry.gid, mtime=entry.mtime, size=entry.size,
                                type=entry.type.decode("ascii"), link=entry.linkname,
                                pax_headers=entry.pax_headers)
                    if entry.isfile():
                        payload = tar.extractfile(entry).read()
                        item["sha256"] = digest(payload)
                        if payload.startswith(b"\x7fELF"):
                            with tempfile.NamedTemporaryFile() as binary:
                                binary.write(payload)
                                binary.flush()
                                item.update(elf(binary.name))
                    emit(**item)
            if decoder.wait():
                raise RuntimeError(f"Cannot decode {archive.name} {member}")
