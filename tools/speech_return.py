"""Collect three offline speech guest returns in a trusted, private directory.

The launcher pins run.tsv and objects.tsv before any boot. It captures the
filtered console independently from each bounded, uncompressed guest archive.
No PR module or executable runs in the coordinator. The offline worker checks
actual ELF and LLVM identities before accepting the resulting profiles.
"""

import hashlib
import os
import re
import secrets
import stat
import sys
import tarfile
import tempfile
from pathlib import Path

CASES = {
    "amy": ("MATCHED_FIXED_SPEECH_PID1_LIFECYCLE_PASS", ("client", "companion") * 2),
    "absent": ("SPEECH_POSITIVE_CACHE_ONLY_PID1_PASS", ("client", "companion")),
    "memory": (
        "SPEECH_MEMORY_INTERRUPT_RECOVERY_PASS",
        ("client", "companion", "companion"),
    ),
}
END = "SP_FINISH stage=complete rc=0 cleanup=0"
MIB = 1024 * 1024


def require(condition, what):
    if not condition:
        raise ValueError(what)


def read(path, limit=16384):
    require(path.resolve(strict=True) == path, "aliased input")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "input type")
        require(0 < info.st_size <= limit, "input size")
        data = stream.read(limit + 1)
        require(len(data) == info.st_size, "input changed")
        return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def token(value, size):
    return len(value) == size and re.fullmatch("[0-9a-f]+", value) and int(value, 16)


def request(data):
    require(data.endswith(b"\n") and b"\r" not in data, "run file terminators")
    rows = data.decode("ascii").splitlines()
    require(len(rows) == len(CASES), "case count")
    nonces = {}
    builds = set()
    for expected, line in zip(CASES, rows, strict=True):
        case, nonce, tree, seal, toolchain = line.split("\t")
        require(case == expected and token(nonce, 32), "case identity")
        require(token(tree, 40) and token(seal, 64), "build identity")
        require(toolchain == "nightly-2025-06-24", "toolchain")
        builds.add((tree, seal))
        nonces[case] = nonce
    require(len(set(nonces.values())) == len(CASES) and len(builds) == 1, "mixed run")
    return nonces


def objects(data):
    roles = {}
    ids = set()
    for row in data.decode("ascii").splitlines():
        role, build_id, sha = row.split("\t")
        require(role in ("companion", "client") and role not in roles, "object role")
        require(token(build_id, 40) and token(sha, 64), "object identity")
        roles[role] = sha
        ids.add(build_id)
    require(len(ids) == len(set(roles.values())) == 2, "object pair")
    return roles


def prepare(root: Path, tree: str, inputs: str, objects_sha: str) -> str:
    """Pin three fresh challenges while the build is quiescent, before guest launch."""
    require(token(tree, 40) and token(inputs, 64), "source or input seal")
    pair = read(root / "objects.tsv")
    require(digest(pair) == objects_sha, "object pin")
    objects(pair)
    require(set(root.iterdir()) == {root / "objects.tsv"}, "reused attempt")
    rows = [
        f"{case}\t{secrets.token_hex(16)}\t{tree}\t{inputs}\tnightly-2025-06-24\n"
        for case in CASES
    ]
    data = "".join(rows).encode("ascii")
    request(data)
    with (root / "run.tsv").open("xb") as stream:
        stream.write(data)
    return digest(data)


def verify_events(case, nonce, roles, archive, events):
    """Bind PID1 results to the expected invocation sequence and archive."""
    passed, sequence = CASES[case]
    lines = events.decode("ascii").splitlines()
    messages = [line for line in lines if line.startswith("SP_PROFILE_ROLE ")]
    require(len(messages) == len(sequence), "role count")
    expected = [
        "SP_KVM_ONLY_OK",
        f"PAIRED_NONCE_BEGIN {nonce}",
        "SP_RESOLVED librptadvmedia.so.1",
        "SP_RESOLVED librptadv_file_adapter.so.2",
        "SP_RESOLVED librptadv_speech_adapter.so.2",
        *messages,
        f"SP_PROFILE_ARCHIVE {case} {nonce} {digest(archive)}",
        passed,
        f"PAIRED_NONCE_TERMINAL {nonce}",
        END,
        "POWER_DOWN",
    ]
    markers = (
        "SP_KVM",
        "SP_PROFILE",
        "PAIRED_NONCE",
        "SP_RESOLVED",
        "SP_FINISH",
        "POWER_DOWN",
    )
    passes = {text for text, _ in CASES.values()}
    actual = [s for s in lines if s.startswith(markers) or s in passes]
    require(actual == expected, "guest milestone sequence")

    pids, invocations, clean = set(), set(), set()
    rows = []
    for index, (role, line) in enumerate(zip(sequence, messages, strict=True)):
        _, name, who, number, pid, invocation, status, sha = line.split(" ")
        ordinal = str(sequence[:index].count(role) + 1)
        require((name, who, number) == (case, role, ordinal), "unexpected role")
        require(re.fullmatch("[1-9][0-9]{0,8}", pid) and int(pid) > 1, "service PID")
        require(token(invocation, 32) and sha == roles[role], "invocation or object")
        require(pid not in pids and invocation not in invocations, "duplicate process")
        pids.add(pid)
        invocations.add(invocation)
        killed = (case, role, number) == ("memory", "companion", "1")
        require(status == ("killed" if killed else "clean"), "service exit")
        if not killed:
            clean.add((role, pid))
        rows.append(line.partition(" ")[2].replace(" ", "\t") + "\n")
    return "".join(rows).encode("ascii"), clean


def profiles(case, archive, receipts, clean):
    """Read USTAR regular records directly, without expanding paths or extensions."""
    offset = 0
    files = {}
    while offset + 512 <= len(archive) and archive[offset : offset + 1] != b"\0":
        require(len(files) <= 4, "member count")
        block = archive[offset : offset + 512]
        require(block[257:265] == b"ustar\x0000", "expected USTAR")
        try:
            item = tarfile.TarInfo.frombuf(block, "ascii", "strict")
        except tarfile.HeaderError as error:
            raise ValueError("invalid USTAR member") from error
        require(item.type == tarfile.REGTYPE and not item.linkname, "regular member")
        require((item.uid, item.gid, item.mode) == (0, 0, 0o600), "member identity")
        require(0 < item.size <= 32 * MIB, "member bounds")
        start = offset + 512
        data = archive[start : start + item.size]
        require(
            len(data) == item.size and item.name not in files, "truncated or duplicate"
        )
        if not files:
            require(
                item.name == "receipts.tsv" and data == receipts, "process receipts"
            )
        else:
            match = re.fullmatch(
                case + r"-(client|companion)-([1-9][0-9]{0,8})-[0-9]{1,20}_0\.profraw",
                item.name,
            )
            require(match and match.groups() in clean, "unattributed profile")
            clean.remove(match.groups())
        files[item.name] = data
        offset = start + (item.size + 511) // 512 * 512
    require(files and not clean, "missing profiles")
    require(len(archive) >= offset + 1024 and not any(archive[offset:]), "archive end")
    return files


def verify_case(folder, case, nonce, roles):
    """Require the exact process receipts and all profiles before another boot."""
    events = read(folder / "events", MIB)
    archive = read(folder / "speech-fixture.tar", 130_000_000)
    records, clean = verify_events(case, nonce, roles, archive, events)
    return profiles(case, archive, records, clean)


def collect(root: Path, destination: Path, request_sha: str, objects_sha: str) -> str:
    """Publish just one verified return to an unused private launcher path."""
    parent = destination.parent
    require(
        parent.resolve(strict=True) == parent and not destination.is_symlink(),
        "destination",
    )
    require(not destination.exists(), "existing return")
    manifest = read(root / "run.tsv")
    pair = read(root / "objects.tsv")
    require(
        digest(manifest) == request_sha and digest(pair) == objects_sha, "input pins"
    )
    roles = objects(pair)
    sums = {"run.tsv": request_sha}
    with tempfile.TemporaryDirectory(dir=parent) as folder:
        out = Path(folder) / "return"
        out.mkdir(mode=0o700)
        (out / "run.tsv").write_bytes(manifest)
        for case, nonce in request(manifest).items():
            (out / case).mkdir(mode=0o700)
            for name, data in verify_case(root / case, case, nonce, roles).items():
                file = out / case / name
                file.write_bytes(data)
                sums[f"{case}/{name}"] = digest(data)
        evidence = "".join(f"{sums[name]}  {name}\n" for name in sorted(sums)).encode(
            "ascii"
        )
        (out / "SHA256SUMS").write_bytes(evidence)
        out.rename(destination)
    return digest(evidence)


if __name__ == "__main__":
    _, operation, source, first, second, objects_pin = sys.argv
    if operation == "prepare":
        print(prepare(Path(source), first, second, objects_pin))
    elif operation == "collect":
        print(collect(Path(source), Path(first), second, objects_pin))
    else:
        raise SystemExit("expected prepare or collect")
