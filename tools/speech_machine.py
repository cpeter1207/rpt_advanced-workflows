"""Fresh, offline KVM snapshots for the native Debian speech profile checks."""

import hashlib
import io
import os
import platform
import re
import selectors
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

from speech_pair import CASE_FILES, PAIR_FILES, directory, manifest
from speech_return import CASES, END, MIB, digest, read, require, token

PAIR = (*PAIR_FILES, "file.sha256")
UNITS = CASE_FILES
KERNEL = "14159c607ad9762133db41e479dafecde1d6a5fe715a8d65d292a3262e4b6bed"
SPEECH = "0b07727ee3ae4aa4a119cac2bec46cd68762378d095d8a0166e1e807f99af800"
RETURN_SIZE = 130000896
QEMU = "/usr/bin/qemu-system-x86_64"


def preflight(base: Path, pin: str):
    """Check the independent boot seal before spending a build or test attempt."""
    require(platform.machine() == "x86_64" and os.geteuid() != 0, "native amd64 user")
    require(Path("/dev/kvm").is_char_device(), "KVM device unavailable")
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "KVM unavailable")
    require(os.access(QEMU, os.X_OK), "QEMU unavailable")
    directory(base)
    require("," not in str(base), "drive path")
    data = read(base / "boot.sha256")
    require(digest(data) == pin, "changed boot pin")
    identities = {}
    for name in ("root.raw", "vmlinuz", "initrd", "speech.deb"):
        path = base / name
        require(path.is_file() and not path.is_symlink(), "boot file")
        with path.open("rb") as stream:
            identities[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(identities["vmlinuz"] == KERNEL, "guest kernel")
    require(identities["speech.deb"] == SPEECH, "guest speech package")
    require(data == manifest(identities), "changed boot inputs")


def payload(base, staged, out, case, nonce):
    """Copy only the fixed, previously checked files for this case to a raw drive."""
    require(case in CASES and token(nonce, 32), "guest request")
    sums = {}
    with tarfile.open(out / "payload.tar", "x", format=tarfile.USTAR_FORMAT) as tar:

        def add(name, data):
            item = tarfile.TarInfo(name)
            item.size, item.mode = len(data), 0o444
            tar.addfile(item, io.BytesIO(data))
            sums[name] = digest(data)

        for name in PAIR:
            add(name, read(staged / "pair" / name, 128 * MIB))
        for name in UNITS:
            add(name, read(staged / "speech" / case / name, MIB))
        add("profiles.sh", read(staged / "speech/profiles.sh", MIB))
        add("nonce", f"{nonce}\n".encode())
        if case == "memory":
            add("deps.list", b"dep-04.deb\n")
            add("dep-04.deb", read(base / "speech.deb", 128 * MIB))
        add("payload.sha256", manifest(sums))
    return sums["payload.sha256"]


def command(base, seal):
    """Only the OS disk uses a disposable snapshot. No host filesystem is shared."""
    require(token(seal, 64), "payload seal")
    return [
        QEMU,
        "-no-user-config",
        "-nodefaults",
        "-no-reboot",
        "-machine",
        "pc",
        "-accel",
        "kvm",
        "-cpu",
        "host",
        "-smp",
        "2",
        "-m",
        "3072",
        "-nic",
        "none",
        "-monitor",
        "none",
        "-display",
        "none",
        "-serial",
        "stdio",
        "-object",
        "rng-builtin,id=rng",
        "-device",
        "virtio-rng-pci,rng=rng",
        "-drive",
        f"file={base}/root.raw,format=raw,if=none,id=root,snapshot=on",
        "-device",
        "virtio-blk-pci,drive=root",
        "-drive",
        "file=payload.tar,format=raw,if=none,id=payload,readonly=on",
        "-device",
        "virtio-blk-pci,drive=payload",
        "-drive",
        "file=return.raw,format=raw,if=none,id=profiles",
        "-device",
        "virtio-blk-pci,drive=profiles",
        "-kernel",
        str(base / "vmlinuz"),
        "-initrd",
        str(base / "initrd"),
        "-append",
        (
            "root=/dev/vda rootfstype=ext4 rw console=ttyS0,115200n8 panic=1 loglevel=4 "
            "systemd.show_status=0 systemd.mask=serial-getty@ttyS0.service "
            f"systemd.unit=speech-guest.service speech_payload={seal}"
        ),
    ]


def unframe(stream):
    """Read a single bounded USTAR, never mount the guest's writable disk."""
    header = stream.read(512)
    field = header.rstrip(b"\0")
    require(len(header) == 512 and re.fullmatch(rb"[1-9][0-9]{0,8}\n", field), "size")
    size = int(field)
    require(size < 130_000_000 and size % 512 == 0, "archive bounds")
    data = stream.read(size)
    require(len(data) == size, "short return")
    return data


def console(raw):
    """Require actual terminal kernel shutdown, not an echoed success marker."""
    lines = []
    for line in raw.splitlines():
        if re.fullmatch(rb"\[\s*[0-9]+\.[0-9]+\] reboot: Power down", line):
            lines.append(b"POWER_DOWN")
        elif line.startswith((b"SP_", b"PAIRED_NONCE_", b"SPEECH_", b"MATCHED_")):
            lines.append(line)
    require(lines[-2:] == [END.encode(), b"POWER_DOWN"], "guest shutdown")
    require(lines.count(b"POWER_DOWN") == 1, "repeated shutdown")
    return b"\n".join(lines) + b"\n"


def run(args, work):
    limit = time.monotonic() + 330
    raw = bytearray()
    with (
        subprocess.Popen(
            args,
            cwd=work,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(work)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child,
        selectors.DefaultSelector() as poller,
    ):
        try:
            poller.register(child.stdout, selectors.EVENT_READ)
            while True:
                left = limit - time.monotonic()
                require(left > 0 and poller.select(left), "guest timeout")
                chunk = child.stdout.read1(65536)
                if not chunk:
                    break
                raw.extend(chunk)
                require(len(raw) <= MIB, "guest console size")
            require(child.wait(timeout=max(0, limit - time.monotonic())) == 0, "QEMU")
        finally:
            if child.poll() is None:
                child.kill()
    return console(bytes(raw))


def boot(base, inputs, result, case, nonce):
    """A fresh writable volume, request and bounded transcript per invocation."""
    result.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=result) as scratch:
        work = Path(scratch)
        seal = payload(base, inputs, work, case, nonce)
        target = work / "return.raw"
        with target.open("xb") as stream:
            stream.truncate(RETURN_SIZE)
        events = run(command(base, seal), work)
        with target.open("rb") as stream:
            data = unframe(stream)
        (result / "events").write_bytes(events)
        (result / "speech-fixture.tar").write_bytes(data)
