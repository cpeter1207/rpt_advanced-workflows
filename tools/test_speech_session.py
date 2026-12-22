"""Transport and ordering checks. No Docker daemon, guest or production suite."""

import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import speech_machine as vm
import speech_return as sr
import speech_session as session
import test_speech_return as receipts


class MachineTests(unittest.TestCase):
    def test_first_guest_record_starts_after_unterminated_console_output(self):
        # PID 1 can leave terminal control bytes without a line ending.
        script = Path(__file__).with_name("speech-guest.sh").read_text()
        self.assertIn(r"printf '\nSP_KVM_ONLY_OK\n'", script.splitlines())
        prefix = b"\x1b[?25h\x1b[0m"
        marker = b"SP_KVM_ONLY_OK\r\n"
        finish = sr.END.encode() + b"\r\n[   8.0393] reboot: Power down\r\n"
        self.assertNotIn(b"SP_KVM_ONLY_OK", vm.console(prefix + marker + finish))
        self.assertEqual(
            vm.console(prefix + b"\r\n" + marker + finish),
            b"SP_KVM_ONLY_OK\n" + sr.END.encode() + b"\nPOWER_DOWN\n",
        )

    def test_snapshot_uses_the_copied_ca_bundle_before_first_update(self):
        recipe = Path(__file__).with_name("speech-root.Dockerfile").read_text()
        setup, _ = recipe.split("apt-get -o Acquire::GzipIndexes=false update --error-on=any", 1)
        bundle = "/etc/ssl/certs/ca-certificates.crt"
        self.assertIn(f"COPY --from=certs {bundle} {bundle}", setup)
        self.assertIn(f'Acquire::https::CAInfo "{bundle}";', setup)
        self.assertIn("archive=https://snapshot.debian.org/archive", setup)
        self.assertNotIn("Verify-Peer", recipe)
        self.assertNotIn("Verify-Host", recipe)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_fresh_kvm_snapshot_with_separate_untrusted_return(self):
        args = vm.command(self.root, "a" * 64)
        self.assertEqual(args[args.index("-accel") + 1], "kvm")
        self.assertEqual(args[args.index("-nic") + 1], "none")
        self.assertEqual(args.count("-drive"), 3)
        self.assertIn("snapshot=on", " ".join(args))
        self.assertIn("readonly=on", " ".join(args))
        self.assertIn("speech_payload=" + "a" * 64, args[-1])
        self.assertNotIn("tcg", str(args))
        self.assertNotIn("virtfs", str(args))

    def test_profile_disk_framing(self):
        frame = b"10240\n".ljust(512, b"\0")
        content = bytes(10240)
        self.assertEqual(vm.unframe(io.BytesIO(frame + content)), content)
        for data in (
            b"",
            b"-1\n".ljust(512, b"\0"),
            b"130000512\n".ljust(512, b"\0"),
            frame[:-1] + b"a" + content,
            frame + content[:-1],
        ):
            with self.subTest(n=len(data)), self.assertRaises(ValueError):
                vm.unframe(io.BytesIO(data))

    def test_kernel_shutdown_required_after_completion(self):
        start = b"SP_KVM_ONLY_OK\r\n"
        end = sr.END.encode() + b"\r\n"
        off = b"[   8.0393] reboot: Power down\r\n"
        self.assertEqual(
            vm.console(start + end + off),
            b"SP_KVM_ONLY_OK\n" + sr.END.encode() + b"\nPOWER_DOWN\n",
        )
        for data in (
            start + end,
            start + end + b"POWER_DOWN\n",
            off + end,
            end + off * 2,
        ):
            with self.assertRaises(ValueError):
                vm.console(data)

    def test_exact_flat_case_payload_and_memory_archive(self):
        pair = self.root / "pair"
        pair.mkdir()
        speech = self.root / "speech"
        speech.mkdir()
        (speech / "profiles.sh").write_bytes(b"profiles")
        for name in vm.PAIR:
            (pair / name).write_bytes(name.encode())
        (pair / "unrequested").write_bytes(b"no")
        sand = self.root / "attempt"
        sand.mkdir()
        (self.root / "speech.deb").write_bytes(b"signed")
        for case in sr.CASES:
            (speech / case).mkdir()
            for name in vm.UNITS:
                (speech / case / name).write_text(case)
            output = sand / case
            output.mkdir()
            nonce = "e" * 32
            seal = vm.payload(self.root, self.root, output, case, nonce)
            with tarfile.open(output / "payload.tar") as tar:
                self.assertEqual(len(tar.getnames()), len(set(tar.getnames())))
                for item in tar:
                    self.assertTrue(item.isfile() and "/" not in item.name)
                    self.assertEqual((item.uid, item.gid, item.mode), (0, 0, 0o444))
                self.assertNotIn("unrequested", tar.getnames())
                self.assertEqual("dep-04.deb" in tar.getnames(), case == "memory")
                self.assertEqual("deps.list" in tar.getnames(), case == "memory")
                self.assertEqual(
                    tar.extractfile("nonce").read().strip(), nonce.encode()
                )
                self.assertEqual(tar.extractfile("supervisor.sh").read(), case.encode())
                self.assertEqual(
                    sr.digest(tar.extractfile("payload.sha256").read()), seal
                )


class SessionTests(unittest.TestCase):
    def setUp(self):
        ref = receipts.SpeechReturnTests()
        ref.setUp()
        self.addCleanup(ref.doCleanups)
        self.ref = ref
        self.root = ref.root.parent
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.seen = []

    def stage(self, workspace, expected, dest):
        self.seen.append("stage")
        (dest / "pair").mkdir(parents=True)
        (dest / "pair/objects.tsv").write_bytes(
            (self.ref.root / "objects.tsv").read_bytes()
        )
        return "a" * 64

    def boot(self, base, inputs, result, case, nonce):
        self.seen.append(case)
        index = list(sr.CASES).index(case) + 1
        self.ref.root = result.parent
        self.ref.guest(case, index, nonce)

    def start(self, cid):
        self.assertEqual(cid, "c" * 64)
        if not self.seen:
            self.assertFalse((self.inbox / "return").exists())
            self.seen.append("pair")
        else:
            self.assertTrue((self.inbox / "return/SHA256SUMS").is_file())
            self.seen.append("verify")

    def exercise(self):
        with (
            patch.object(session, "start", side_effect=self.start),
            patch.object(session.pair, "stage", side_effect=self.stage),
            patch.object(vm, "boot", side_effect=self.boot),
        ):
            session.coordinate(
                "c" * 64, self.root, self.inbox, self.root, "b" * 40, "source"
            )

    def test_exactly_two_starts_around_three_successful_guests(self):
        self.exercise()
        self.assertEqual(
            self.seen, ["pair", "stage", "amy", "absent", "memory", "stage", "verify"]
        )
        self.assertEqual(len(list((self.inbox / "return").rglob("*.profraw"))), 8)
        self.assertEqual(
            (self.inbox / "request.sha256").read_text().strip(),
            sr.digest((self.inbox / "return/run.tsv").read_bytes()),
        )

    def test_bad_first_guest_never_admits_second_guest_or_suite(self):
        run = self.boot

        def bad(*args):
            run(*args)
            (args[2] / "events").write_bytes(b"POWER_DOWN\n")

        self.boot = bad
        with self.assertRaises(ValueError):
            self.exercise()
        self.assertEqual(self.seen, ["pair", "stage", "amy"])
        self.assertFalse((self.inbox / "return").exists())

    def test_changed_pair_cannot_resume(self):
        stage = self.stage

        def changed(*args):
            value = stage(*args)
            return value if self.seen.count("stage") == 1 else "b" * 64

        self.stage = changed
        with self.assertRaises(ValueError):
            self.exercise()
        self.assertNotIn("verify", self.seen)

    def test_nonterminal_or_failed_build_is_not_admitted(self):
        for state in (
            "running 0 false 0",
            "exited 1 false 0",
            "exited 0 true 0",
            "exited 0 false 1",
        ):
            with (
                patch("subprocess.run"),
                patch("subprocess.check_output", return_value=state),
                self.assertRaises(ValueError),
            ):
                session.start("c" * 64)

    def test_missing_accelerator_stops_before_container(self):
        with (
            patch.object(os, "access", return_value=False),
            self.assertRaises(ValueError),
        ):
            vm.preflight(self.root, "a" * 64)


if __name__ == "__main__":
    unittest.main()
