"""Read direct runtime dependencies for the selected controller fixtures."""
import re
import sys
from email.parser import Parser
from pathlib import Path

HOSTS = {"rpt-advanced", "app-rpt-advanced"}
GATEWAYS = {f"rpt-advanced-{name}-gateway" for name in ("asl", "echolink", "phone", "webrtc")}


def host_dependencies(control):
    """Read folded Depends fields without including build or other package requirements."""
    fields = "\n".join(line for line in control.splitlines() if not line.startswith("#"))
    hosts = {}
    for stanza in re.split(r"\n\s*\n", fields):
        row = Parser().parsestr(stanza)
        host = row.get("Package")
        if host not in HOSTS:
            continue
        if host in hosts or len(row.get_all("Depends", [])) > 1:
            raise ValueError(f"{host}: duplicate package or Depends entry")
        hosts[host] = row.get("Depends", "").split(",")
    return hosts


def direct_floor(clauses, package):
    """Require one explicit minimum with no alternatives when the package is used."""
    floor = None
    for clause in clauses:
        if not re.search(rf"(?<![\w-]){package}(?![\w-])", clause):
            continue
        match = re.fullmatch(rf"{package}\s*\(>=\s*([0-9][\w.+:~\-]*)\s*\)", clause.strip(), re.ASCII)
        if not match or floor is not None:
            raise ValueError(f"expected one direct {package} (>= VERSION) dependency")
        floor = match[1]
    return floor


def api_floor(control):
    hosts = host_dependencies(control)
    floors = {direct_floor(clauses, "rpt-advanced-api") for clauses in hosts.values()}
    if not floors or floors == {None}:
        return ""
    if "rpt-advanced" not in hosts or len(floors) != 1:
        raise ValueError("Controller API dependency floors must match across the selected hosts")
    return floors.pop()


def echo_floor(control):
    """Only the Standalone host supplies the direct EchoLink reviewer."""
    return direct_floor(host_dependencies(control).get("rpt-advanced", []), "rpt-advanced-echolink-gateway") or ""


def media_floor(control):
    """Only the Standalone host can select the paired media and speech workers."""
    clauses = host_dependencies(control).get("rpt-advanced", [])
    return direct_floor(clauses, "rpt-advanced-media") or ""


def media_facade_floor(depends):
    """Read the required facade minimum from the signed worker's Depends field."""
    floor = direct_floor(depends.split(","), "librptadvmedia1")
    if not floor:
        raise ValueError("missing signed media worker facade dependency")
    return floor


def gateway_floors(control):
    """Older controllers declare no workers. The new Standalone image requires all four."""
    clauses = host_dependencies(control).get("rpt-advanced", [])
    floors = {name: direct_floor(clauses, name) for name in sorted(GATEWAYS)}
    if not any(floors.values()):
        return ""
    if not all(floors.values()):
        raise ValueError("Incomplete Standalone gateway dependencies")
    return "\n".join(f"{name} {version}" for name, version in floors.items())


if __name__ == "__main__":
    try:
        readers = {(): api_floor, ("--gateways",): gateway_floors, ("--echo",): echo_floor,
                   ("--media",): media_floor, ("--media-facade",): media_facade_floor}
        read_floors = readers.get(tuple(sys.argv[2:]))
        if read_floors is None:
            raise ValueError("unknown fixture selector")
        print(read_floors(Path(sys.argv[1]).read_text()))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
