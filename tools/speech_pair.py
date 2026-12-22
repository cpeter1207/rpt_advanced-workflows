"""Seal fixed speech guest inputs before boot, only with the builder stopped.

Use the trusted tools directory for imports. Never execute a project module or
use a path supplied by a digest list. The guest and worker check ELF build IDs.
"""

import hashlib
import re
import stat
import tempfile
import zlib
from pathlib import Path

from speech_return import CASES, MIB, digest, objects, read, require, token

ROOT_FILES = (
    "Cargo.toml",
    "Cargo.lock",
    "Makefile",
    "build.rs",
    "containers/media-packages.tsv",
    "containers/quality.Dockerfile",
)
WORKER_FILES = (
    "Cargo.toml",
    "Cargo.lock",
    "Makefile",
    "build.rs",
    "rust-toolchain.toml",
)
WORKER_DIRS = ("src", "rust", "tests", "tools", "systemd", "examples/checked_speech")
CASE_FILES = ("supervisor.sh", "rpt-advanced.service", "rpt-advanced-speech.service")
PAIR_FILES = ("client.gz", "companion.gz", "file.gz", "objects.tsv", "providers.sha256")
PROVIDERS = (
    "/usr/lib/x86_64-linux-gnu/librptadvmedia.so.1",
    "/usr/lib/x86_64-linux-gnu/rpt_advanced/librptadv_speech_adapter.so.2",
    "/usr/lib/x86_64-linux-gnu/libsystemd.so.0",
    "Cargo.lock",
)
FIXTURE = ("file.so", "speech.so", "worker/Cargo.lock", "file/Cargo.lock")


def directory(path):
    """Check components from the root before looking through any of them."""
    require(path.is_absolute() and path != Path("/") and ".." not in path.parts, "path")
    for parent in (*reversed(path.parents), path):
        require(stat.S_ISDIR(parent.lstat().st_mode), "directory type")
    return path


def fixed(path, limit=16384):
    directory(path.parent)
    require(stat.S_ISREG(path.lstat().st_mode), "regular input")
    return read(path, limit)


def manifest(table):
    return "".join(f"{sha}  {name}\n" for name, sha in table.items()).encode("ascii")


def fields(data, names):
    """Accept only the canonical names, order and line endings."""
    rows = data.decode("ascii").splitlines()
    table = {name: row[:64] for name, row in zip(names, rows, strict=True)}
    require(all(token(sha, 64) for sha in table.values()), "invalid digest")
    require(data == manifest(table), "unexpected digest list")
    return table


def source(workspace):
    """Mirror worker/Makefile coverage-inputs without running checkout code."""
    directory(workspace)
    files = {}
    budget = 2048

    def capture(path, depth=0):
        nonlocal budget
        budget -= 1
        require(budget >= 0 and depth <= 12, "source bounds")
        require(re.fullmatch(r"[a-zA-Z0-9_.+-]+", path.name), "source name")
        directory(path.parent)
        if stat.S_ISDIR(path.lstat().st_mode):
            for item in path.iterdir():
                capture(item, depth + 1)
        else:
            require(path.suffix != ".pyc", "generated source")
            files[path.relative_to(workspace).as_posix()] = digest(fixed(path, MIB))

    for name in ROOT_FILES:
        files[name] = digest(fixed(workspace / name, MIB))
    for name in WORKER_FILES:
        files["worker/" + name] = digest(fixed(workspace / "worker" / name, MIB))
    for name in WORKER_DIRS:
        capture(directory(workspace / "worker" / name))
    for name in ("quality-fixtures/speech", "quality-fixtures/file"):
        capture(directory(workspace / name))
    worker = {}
    for name, sha in files.items():
        if name.startswith("worker/"):
            worker[name[7:]] = sha
        elif name.startswith("quality-fixtures/speech/"):
            worker["../" + name] = sha
    inputs = manifest(dict(sorted(worker.items())))
    return files, inputs, digest(manifest(dict(sorted(files.items()))))


def snapshot(workspace: Path) -> str:
    """Record the pristine checkout seal in the trusted launcher."""
    return source(workspace)[2]


def binary_digest(data):
    """Bound expansion, reject concatenation and hash just one AMD64 object."""
    stream = zlib.decompressobj(31)
    result = hashlib.sha256()
    size = 0
    try:
        while data:
            chunk = stream.decompress(data, MIB)
            if size == 0:
                require(chunk[:7] == b"\x7fELF\x02\x01\x01", "ELF identity")
                require(chunk[18:20] == b"\x3e\x00", "ELF machine")
            size += len(chunk)
            require(size <= 512 * MIB and not stream.unused_data, "object size")
            result.update(chunk)
            data = stream.unconsumed_tail
    except zlib.error as exc:
        raise ValueError("invalid compressed object") from exc
    require(stream.eof, "truncated object")
    return result.hexdigest()


def stage(workspace: Path, expected: str, destination: Path) -> str:
    """Publish only verified inputs into a fresh private path and return the seal."""
    directory(destination.parent)
    require(not destination.is_relative_to(workspace), "in-workspace destination")
    require(not destination.is_symlink() and not destination.exists(), "existing stage")
    files, inputs, seal = source(workspace)
    require(seal == expected, "changed source")
    checked = directory(workspace / "build/checked-speech")
    require({p.name for p in checked.iterdir()} == {"pair", "inputs.sha256"}, "reuse")
    pair = directory(checked / "pair")
    require({p.name for p in pair.iterdir()} == {*PAIR_FILES, "pair.sha256"}, "pair")
    require(fixed(checked / "inputs.sha256", MIB) == inputs, "worker inputs")
    fixture = fixed(workspace / "build/coverage/fixture-digests.txt")
    pins = fields(fixture, FIXTURE)
    require(pins["worker/Cargo.lock"] == files["worker/Cargo.lock"], "worker lock")
    require(
        pins["file/Cargo.lock"] == files["quality-fixtures/file/fixture.lock"],
        "File lock",
    )
    providers = fixed(pair / "providers.sha256")
    native = fields(providers, PROVIDERS)
    require(native[PROVIDERS[1]] == pins["speech.so"], "speech provider")
    require(native["Cargo.lock"] == pins["worker/Cargo.lock"], "provider lock")
    table = fixed(pair / "objects.tsv")
    roles = objects(table)
    require(table.endswith(b"\n") and b"\r" not in table, "object terminators")
    roles["file"] = pins["file.so"]
    sums = fields(fixed(pair / "pair.sha256"), PAIR_FILES)

    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        root = Path(scratch) / "payload"
        identities = {}

        def save(name, data):
            out = root / name
            out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with out.open("xb") as output:
                output.write(data)
            identities[name] = digest(data)

        save("inputs.sha256", inputs)
        save("fixture-digests.txt", fixture)
        save("pair/file.sha256", manifest({"file.so": pins["file.so"]}))
        for name in PAIR_FILES:
            if name.endswith(".gz"):
                data = fixed(pair / name, 128 * MIB)
                require(binary_digest(data) == roles[name[:-3]], "object digest")
            else:
                data = table if name == "objects.tsv" else providers
            require(digest(data) == sums[name], "pair digest")
            save("pair/" + name, data)
        save("pair/pair.sha256", manifest(sums))
        cases = [f"{case}/{f}" for case in CASES for f in CASE_FILES]
        for name in ["profiles.sh", *cases]:
            key = "quality-fixtures/speech/" + name
            data = fixed(workspace / key)
            require(files[key] == digest(data), "changed supervisor input")
            save("speech/" + name, data)
        root.rename(destination)
    return digest(seal.encode("ascii") + manifest(dict(sorted(identities.items()))))
