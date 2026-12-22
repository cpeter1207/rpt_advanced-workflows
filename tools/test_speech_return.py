"""Synthetic PID1 receipts and USTAR payloads. No guest or LLVM required."""

import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

import speech_return

PASSES = {
    "amy": "MATCHED_FIXED_SPEECH_PID1_LIFECYCLE_PASS",
    "absent": "SPEECH_POSITIVE_CACHE_ONLY_PID1_PASS",
    "memory": "SPEECH_MEMORY_INTERRUPT_RECOVERY_PASS",
}
OBJECTS = {"companion": "c" * 64, "client": "d" * 64}


def sha(data):
    return hashlib.sha256(data).hexdigest()


class SpeechReturnTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.dest = base / "source", base / "return"
        self.root.mkdir(mode=0o700)
        self.objects = self.root / "objects.tsv"
        self.objects.write_text(
            "".join(
                f"{role}\t{digest[:40]}\t{digest}\n" for role, digest in OBJECTS.items()
            )
        )
        self.objects_pin = sha(self.objects.read_bytes())
        self.run_file = self.root / "run.tsv"
        self.files = {}
        requests = []
        for i, case in enumerate(PASSES, 1):
            nonce = f"{i:032x}"
            requests.append(
                f"{case}\t{nonce}\t{'a' * 40}\t{'b' * 64}\tnightly-2025-06-24\n"
            )
            self.guest(case, i, nonce)
        self.run_file.write_text("".join(requests))
        self.run_pin = sha(self.run_file.read_bytes())

    def guest(self, case, index, nonce):
        folder = self.root / case
        folder.mkdir(mode=0o700)
        events = [
            "SP_KVM_ONLY_OK",
            f"PAIRED_NONCE_BEGIN {nonce}",
            "SP_RESOLVED librptadvmedia.so.1",
            "SP_RESOLVED librptadv_file_adapter.so.2",
            "SP_RESOLVED librptadv_speech_adapter.so.2",
        ]
        rows, raw = [], {}
        for ordinal in (1, 2):
            for role in ("client", "companion"):
                twice = case == "amy" or (case == "memory" and role == "companion")
                if ordinal == 2 and not twice:
                    continue
                pid = index * 100 + ordinal * 10 + int(role == "client")
                killed = (case, role, ordinal) == ("memory", "companion", 1)
                status = "killed" if killed else "clean"
                digest = OBJECTS[role]
                row = f"{case} {role} {ordinal} {pid} {pid:032x} {status} {digest}"
                events.append("SP_PROFILE_ROLE " + row)
                rows.append(row.replace(" ", "\t") + "\n")
                if status == "clean":
                    module = 987 if role == "client" else 654
                    name = f"{case}-{role}-{pid}-{module}_0.profraw"
                    raw[name] = f"fixture:{name}".encode()
        self.files[case] = {"receipts.tsv": "".join(rows).encode()}
        self.files[case].update(sorted(raw.items()))
        digest = self.archive(case)
        events += [
            f"SP_PROFILE_ARCHIVE {case} {nonce} {digest}",
            PASSES[case],
            f"PAIRED_NONCE_TERMINAL {nonce}",
            "SP_FINISH stage=complete rc=0 cleanup=0",
            "POWER_DOWN",
        ]
        (folder / "events").write_text("\n".join(events) + "\n")

    def archive(self, case, extra=None, kind=tarfile.REGTYPE):
        path = self.root / case / "speech-fixture.tar"
        before = sha(path.read_bytes()) if path.exists() else None
        members = list(self.files[case].items())
        if extra:
            members.append((extra, b"extra"))
        with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as tar:
            for i, (name, data) in enumerate(members):
                item = tarfile.TarInfo(name)
                item.uid = item.gid = 0
                item.mode = 0o600
                item.size = len(data)
                if extra and i == len(members) - 1 and kind != tarfile.REGTYPE:
                    item.type, item.linkname, item.size = kind, "receipts.tsv", 0
                tar.addfile(item, io.BytesIO(data))
        after = sha(path.read_bytes())
        if before:
            self.replace(path.parent / "events", before, after)
        return after

    def replace(self, path, old, new):
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))

    def collect(self):
        return speech_return.collect(
            self.root, self.dest, self.run_pin, self.objects_pin
        )

    def refused(self):
        with self.assertRaises((ValueError, OSError)):
            self.collect()
        self.assertFalse(self.dest.exists())

    def test_matches_worker_manifest_and_refuses_reuse(self):
        digest = self.collect()
        expected = {"run.tsv": self.run_file.read_bytes()}
        for case, files in self.files.items():
            expected.update({f"{case}/{name}": data for name, data in files.items()})
        manifest = "".join(f"{sha(expected[p])}  {p}\n" for p in sorted(expected))
        expected["SHA256SUMS"] = manifest.encode()
        self.assertEqual(digest, sha(manifest.encode()))
        self.assertEqual(len(expected), 13)
        with self.assertRaises((ValueError, OSError)):
            self.collect()
        actual = {
            str(p.relative_to(self.dest)): p.read_bytes()
            for p in self.dest.rglob("*")
            if p.is_file()
        }
        self.assertEqual(actual, expected)

    def test_wrong_pins(self):
        request = self.run_pin
        self.run_pin = "0" * 64
        self.refused()
        self.run_pin, self.objects_pin = request, "0" * 64
        self.refused()

    def test_replayed_and_duplicate_nonce(self):
        self.replace(self.root / "absent/events", f"{2:032x}", f"{1:032x}")
        self.refused()
        self.replace(self.run_file, f"{2:032x}", f"{1:032x}")
        self.run_pin = sha(self.run_file.read_bytes())
        self.refused()

    def test_wrong_binary_even_with_matching_archive_and_events(self):
        self.replace(self.objects, OBJECTS["client"], "e" * 64)
        self.objects_pin = sha(self.objects.read_bytes())
        self.refused()

    def test_archive_disagrees_with_role_event(self):
        self.replace(self.root / "memory/events", f"{311:032x}", f"{411:032x}")
        self.refused()

    def test_run_file_requires_worker_line_endings(self):
        raw = self.run_file.read_bytes()
        for data in (raw.rstrip(b"\n"), raw.replace(b"\n", b"\r\n")):
            with self.subTest(tail=data[-3:]):
                self.run_file.write_bytes(data)
                self.run_pin = sha(data)
                self.refused()

    def test_prepare_pins_one_fresh_request_per_guest(self):
        attempt = self.root.parent / "second"
        attempt.mkdir()
        (attempt / "objects.tsv").write_bytes(self.objects.read_bytes())
        args = (attempt, "a" * 40, "b" * 64, self.objects_pin)
        pin = speech_return.prepare(*args)
        data = (attempt / "run.tsv").read_bytes()
        self.assertEqual(pin, sha(data))
        nonces = speech_return.request(data)
        self.assertEqual(list(nonces), list(PASSES))
        self.assertEqual(len(set(nonces.values())), 3)
        self.assertTrue(data.endswith(b"\n"))
        self.assertNotIn(b"\r", data)
        with self.assertRaises((ValueError, OSError)):
            speech_return.prepare(*args)
        self.assertEqual(data, (attempt / "run.tsv").read_bytes())

    def test_rejects_wrong_objects_before_writing_request(self):
        folder = self.root.parent / "mismatch"
        folder.mkdir()
        (folder / "objects.tsv").write_bytes(self.objects.read_bytes())
        with self.assertRaises(ValueError):
            speech_return.prepare(folder, "a" * 40, "b" * 64, "f" * 64)
        self.assertFalse((folder / "run.tsv").exists())

    def test_mixed_build_with_valid_nonces(self):
        rows = self.run_file.read_text().splitlines(keepends=True)
        for width, mark in ((40, "a"), (64, "b")):
            with self.subTest(width=width):
                last = rows[-1].replace(mark * width, "f" * width)
                self.run_file.write_text("".join([*rows[:-1], last]))
                self.run_pin = sha(self.run_file.read_bytes())
                self.refused()

    def test_changed_archive(self):
        path = self.root / "amy/speech-fixture.tar"
        path.write_bytes(path.read_bytes().replace(b"fixture:", b"changed:"))
        self.refused()

    def test_missing_or_out_of_order_proof(self):
        events = self.root / "amy/events"
        rows = events.read_text().splitlines()
        for i in range(len(rows)):
            with self.subTest(missing=i):
                events.write_text("\n".join(rows[:i] + rows[i + 1 :]) + "\n")
                self.refused()
        rows[-5], rows[-4] = rows[-4], rows[-5]
        events.write_text("\n".join(rows) + "\n")
        self.refused()

    def test_duplicate_invocation(self):
        case = "amy"
        files = self.files[case]
        old, new = f"{121:032x}", f"{111:032x}"
        data = files["receipts.tsv"]
        files["receipts.tsv"] = data.replace(old.encode(), new.encode())
        self.archive(case)
        self.replace(self.root / case / "events", old, new)
        self.refused()

    def test_killed_companion_and_untracked_helper(self):
        for pid in (310, 319):
            with self.subTest(pid=pid):
                self.archive("memory", f"memory-companion-{pid}-654_0.profraw")
                self.refused()

    def test_duplicate_and_non_regular_entries(self):
        name = "absent-client-211-987_0.profraw"
        self.archive("absent", name)
        self.refused()
        del self.files["absent"][name]
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
            with self.subTest(kind=kind):
                self.archive("absent", name, kind)
                self.refused()

    def test_missing_profile(self):
        del self.files["absent"]["absent-client-211-987_0.profraw"]
        self.archive("absent")
        self.refused()


if __name__ == "__main__":
    unittest.main()
