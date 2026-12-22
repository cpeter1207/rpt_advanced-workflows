"""Synthetic, offline handoff fixtures. No toolchain or guest is executed."""

import gzip
import tempfile
import unittest
from pathlib import Path

import speech_pair as pair
from speech_return import CASES, digest


def sums(entries):
    return "".join(f"{sha}  {name}\n" for name, sha in entries.items()).encode()


class PairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.ws = root / "source"
        self.dst = root / "sealed"
        self.speech = self.ws / "quality-fixtures/speech"
        self.checked = self.ws / "build/checked-speech"
        self.pair = self.checked / "pair"
        self.fixture = self.ws / "build/coverage/fixture-digests.txt"
        self.worker = {}

        def add(name):
            path = self.ws / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            if name.startswith(("worker/", "quality-fixtures/speech/")):
                relative = name[7:] if name.startswith("worker/") else "../" + name
                self.worker[relative] = digest(path.read_bytes())

        for name in pair.ROOT_FILES:
            add(name)
        for name in pair.WORKER_FILES:
            add("worker/" + name)
        for name in pair.WORKER_DIRS:
            add("worker/" + name + "/source.rs")
        add("quality-fixtures/file/fixture.lock")
        for name in ("profiles.sh", "build-checked.sh", "verify-pair.sh"):
            add("quality-fixtures/speech/" + name)
        for case in CASES:
            for name in pair.CASE_FILES:
                add(f"quality-fixtures/speech/{case}/{name}")
        self.expected = pair.snapshot(self.ws)
        self.pair.mkdir(parents=True)
        self.fixture.parent.mkdir()
        self.inputs = self.checked / "inputs.sha256"
        self.inputs.write_bytes(sums(dict(sorted(self.worker.items()))))
        objects = b""
        for role in ("companion", "client", "file"):
            data = b"\x7fELF\x02\x01\x01" + bytes(11) + b"\x3e\0" + role.encode()
            (self.pair / f"{role}.gz").write_bytes(gzip.compress(data, mtime=0))
            if role != "file":
                sha = digest(data)
                objects += f"{role}\t{sha[:40]}\t{sha}\n".encode()
        (self.pair / "objects.tsv").write_bytes(objects)
        lock = self.worker["Cargo.lock"]
        self.fixture.write_bytes(
            sums(
                {
                    "file.so": digest(data),
                    "speech.so": "2" * 64,
                    "worker/Cargo.lock": lock,
                    "file/Cargo.lock": digest(b"quality-fixtures/file/fixture.lock"),
                }
            )
        )
        self.providers = self.pair / "providers.sha256"
        digests = ["1" * 64, "2" * 64, "3" * 64, lock]
        pins = dict(zip(pair.PROVIDERS, digests, strict=True))
        self.providers.write_bytes(sums(pins))
        self.seal_pair()

    def seal_pair(self):
        entries = {
            key: digest((self.pair / key).read_bytes()) for key in pair.PAIR_FILES
        }
        (self.pair / "pair.sha256").write_bytes(sums(entries))

    def refused(self):
        with self.assertRaises((OSError, ValueError)):
            pair.stage(self.ws, self.expected, self.dst)
        self.assertFalse(self.dst.exists())

    def test_two_stages_agree_and_do_not_export_source(self):
        seal = pair.stage(self.ws, self.expected, self.dst)
        self.assertRegex(seal, "^[0-9a-f]{64}$")
        other = self.dst.with_name("other")
        self.assertEqual(pair.stage(self.ws, self.expected, other), seal)
        self.assertEqual(
            (self.dst / "pair/file.sha256").read_bytes(),
            self.fixture.read_bytes().splitlines(keepends=True)[0],
        )
        self.assertFalse((self.dst / "speech/build-checked.sh").exists())
        for case in CASES:
            for name in pair.CASE_FILES:
                self.assertEqual(
                    (self.dst / "speech" / case / name).read_bytes(),
                    (self.speech / case / name).read_bytes(),
                )
        with self.assertRaises((OSError, ValueError)):
            pair.stage(self.ws, self.expected, self.dst)

    def test_changed_pristine_sources(self):
        fixture = "quality-fixtures/speech/profiles.sh"
        for name in ("Cargo.lock", "worker/Cargo.lock", fixture):
            path = self.ws / name
            original = path.read_bytes()
            path.write_bytes(b"changed")
            self.refused()
            path.write_bytes(original)

    def test_changed_build_records(self):
        for path in (self.inputs, self.fixture, self.pair / "pair.sha256"):
            original = path.read_bytes()
            path.write_bytes(original + b"extra\n")
            self.refused()
            path.write_bytes(original)

    def test_rehashed_substitution(self):
        for key in pair.PAIR_FILES:
            path = self.pair / key
            original = path.read_bytes()
            if key.endswith(".gz"):
                data = gzip.decompress(original) + b"other"
                path.write_bytes(gzip.compress(data, mtime=0))
            elif key == "objects.tsv":
                path.write_bytes(original.splitlines(keepends=True)[0] * 2)
            else:
                path.write_bytes(original.replace(b"2" * 64, b"4" * 64))
            self.seal_pair()
            self.refused()
            path.write_bytes(original)

    def test_alias_extra_and_nonregular_inputs(self):
        path = self.pair / "client.gz"
        other = self.dst.with_name("alias")
        other.hardlink_to(path)
        self.refused()
        other.unlink()
        path.rename(other)
        path.symlink_to(other)
        self.refused()
        path.unlink()
        other.rename(path)
        (self.pair / "unexpected").mkdir()
        self.refused()
        (self.pair / "unexpected").rmdir()
        self.speech.rename(other)
        self.speech.symlink_to(other, target_is_directory=True)
        self.refused()

    def test_reject_preexisting_guest_return_or_workspace_output(self):
        (self.checked / "return").mkdir()
        self.refused()
        (self.checked / "return").rmdir()
        self.dst = self.ws / "out"
        self.refused()

    def test_invalid_object_stream(self):
        data = (self.pair / "file.gz").read_bytes()
        for malformed in (b"broken", data[:-1], data + data, gzip.compress(b"other")):
            with self.assertRaises(ValueError):
                pair.binary_digest(malformed)

    def test_regular_bounded_receipts_without_supplied_paths(self):
        original = self.providers.read_bytes()
        for item in (
            original.replace(b"Cargo.lock", b"../elsewhere"),
            original.replace(b"\n", b"\r\n"),
            b"x" * 16385,
        ):
            self.providers.write_bytes(item)
            self.seal_pair()
            self.refused()
        self.providers.unlink()
        self.providers.mkdir()
        self.refused()


if __name__ == "__main__":
    unittest.main()
