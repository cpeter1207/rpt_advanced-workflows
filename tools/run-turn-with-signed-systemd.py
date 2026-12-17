"""Exercise the existing exact TURN cases with a real packaged WebRTC worker."""

import importlib.util
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

SERVICE = "rpt-advanced-webrtc-gateway"
SOCKET = f"{SERVICE}.socket"
SOCKET_PATH = Path(f"/run/{SERVICE}.sock")
LOAD = Path("/run/dot-turn-credentials")


def require_systemd():
    if Path("/proc/1/comm").read_text().strip() != "systemd":
        raise RuntimeError("the signed WebRTC fixture requires actual systemd PID 1")
    if set(os.listdir("/sys/class/net")) != {"lo"} or os.geteuid() != 0:
        raise RuntimeError(
            "the signed WebRTC fixture requires a disposable loopback-only guest"
        )


def systemctl(*args, check=True):
    return subprocess.run(["systemctl", *args], check=check, timeout=20)


def product(fixture, turnserver, reviewer, standalone, native):
    original = fixture.serve_coturn

    @contextmanager
    def serve(*args, **kwargs):
        with original(*args, **kwargs) as generated:
            username, password = (
                (generated / "tls.credentials").read_text().splitlines()
            )
            LOAD.mkdir(mode=0o700)
            ca = LOAD / "rpt-advanced.tls.turn-fixture-ca"
            credentials = LOAD / "rpt-advanced.turn.fixture"
            shutil.copyfile(generated / "ca.der", ca)
            credentials.write_text(
                json.dumps(
                    {
                        "server": "127.0.0.1:5349",
                        "transport": "tls",
                        "expires_unix": int(username.split(":", 1)[0]),
                        "username": username,
                        "password": password,
                        "tls_name": "localhost",
                        "tls_issuer": "turn-fixture-ca",
                    }
                )
            )
            for private in (credentials, ca):
                private.chmod(0o400)
            dropin = Path(f"/run/systemd/system/{SERVICE}@.service.d")
            dropin.mkdir(parents=True, exist_ok=False)
            (dropin / "50-ci-turn-fixture.conf").write_text(
                "[Service]\n"
                + "\n".join(
                    f"LoadCredential={path.name}:{path}" for path in (credentials, ca)
                )
                + "\n"
            )
            systemctl("daemon-reload")
            systemctl("start", SOCKET)
            try:
                info = SOCKET_PATH.stat()
                if (
                    not stat.S_ISSOCK(info.st_mode)
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != pwd.getpwnam("rpt-advanced").pw_uid
                ):
                    raise RuntimeError(
                        "unexpected packaged WebRTC socket owner or permissions"
                    )
                sockets = subprocess.check_output(
                    ["ss", "-xlpnH"], text=True, timeout=5
                )
                matching = [
                    line
                    for line in sockets.splitlines()
                    if str(SOCKET_PATH) in line.split()
                ]
                if len(matching) != 1 or '("systemd",pid=1,' not in matching[0]:
                    raise RuntimeError(
                        "packaged WebRTC socket is not owned by systemd PID 1"
                    )
                yield generated
            finally:
                systemctl("stop", SOCKET)

    fixture.serve_coturn = serve
    fixture.product_inside(turnserver, reviewer, standalone, native)


def main(argv):
    require_systemd()
    product_only = argv[:1] == ["--product"]
    if product_only:
        argv = argv[1:]
    fixture_file, turnserver, relay, reviewer, standalone, native = argv
    spec = importlib.util.spec_from_file_location("turn_fixture", fixture_file)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    if product_only:
        product(fixture, turnserver, reviewer, standalone, native)
        return
    # Existing relay coverage retains UDP/TCP names and deadlines, one run each.
    fixture.inside(turnserver, relay)
    profiles = Path(os.environ["RPTADV_TURN_COVERAGE_DIRECTORY"]) / "product"
    profiles.mkdir(mode=0o700)
    subprocess.run(
        [sys.executable, "-B", __file__, "--product", *argv],
        env=os.environ
        | {"LLVM_PROFILE_FILE": str(profiles / "product-turn-%p-%m.profraw")},
        check=True,
        timeout=90,
    )
    print("PRODUCT_REAL_SIGNED_WEBRTC_COTURN_PASS", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
