"""One native media builder, three independent guests and one platform suite."""

import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import speech_machine as vm
import speech_pair as pair
import speech_return as sr


def start(cid):
    """Wait for a clean stop of the exact owned container before sharing files."""
    sr.require(sr.token(cid, 64), "container ID")
    subprocess.run(
        ["docker", "start", "--attach", cid],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=3600,
    )
    state = subprocess.check_output(
        [
            "docker",
            "container",
            "inspect",
            "--format",
            "{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}} {{.RestartCount}}",
            cid,
        ],
        text=True,
        timeout=30,
    )
    sr.require(
        state.strip() == "exited 0 false 0", "media builder did not stop cleanly"
    )


def coordinate(cid, workspace, inbox, base, tree, source):
    """The inbox is mounted read-only. Only the host can admit the second start."""
    print("Building checked speech pair", flush=True)
    start(cid)
    with tempfile.TemporaryDirectory(dir=inbox.parent) as scratch:
        root = Path(scratch)
        stage = root / "stage"
        seal = pair.stage(workspace, source, stage)
        attempt = root / "attempt"
        attempt.mkdir(mode=0o700)
        table = sr.read(stage / "pair/objects.tsv")
        (attempt / "objects.tsv").write_bytes(table)
        objects_pin = sr.digest(table)
        pin = sr.prepare(attempt, tree, seal, objects_pin)
        roles = sr.objects(table)
        for case, nonce in sr.request(sr.read(attempt / "run.tsv")).items():
            print("Checking speech guest", case, flush=True)
            folder = attempt / case
            vm.boot(base, stage, folder, case, nonce)
            # Reject any failed case before starting another. The collector
            # checks all three again before publishing the complete return.
            sr.verify_case(folder, case, nonce, roles)
        sr.require(
            pair.stage(workspace, source, root / "again") == seal, "changed pair"
        )
        result = sr.collect(attempt, inbox / "return", pin, objects_pin)
    (inbox / "request.sha256").write_text(pin + "\n", encoding="ascii")
    (inbox / "return.sha256").write_text(result + "\n", encoding="ascii")
    print(f"Checked speech request {pin}, return {result}", flush=True)
    print("Running platform verification and checking saved coverage", flush=True)
    start(cid)


def main():
    _, cid, root, inbox, base, pin, tree = sys.argv
    workspace = pair.directory(Path(root))
    destination = pair.directory(Path(inbox))
    seed = pair.directory(Path(base))
    sr.require(sr.token(tree, 40) and sr.token(pin, 64), "tree and guest seal")
    for directory in (destination.parent, seed, Path(__file__).resolve().parent):
        sr.require(not directory.is_relative_to(workspace), "workspace overlap")
    sr.require(not any(destination.iterdir()), "nonempty inbox")
    vm.preflight(seed, pin)
    coordinate(cid, workspace, destination, seed, tree, pair.snapshot(workspace))


if __name__ == "__main__":
    main()
