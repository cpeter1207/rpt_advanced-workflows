"""Read the direct API runtime dependency of the selected controller source."""
from email.parser import Parser
from pathlib import Path
import re
import sys


HOSTS = {"rpt-advanced", "app-rpt-advanced"}
API = re.compile(r"(?<![\w-])rpt-advanced-api(?![\w-])")
FLOOR = re.compile(r"rpt-advanced-api\s*\(>=\s*([0-9][\w.+:~\-]*)\s*\)", re.ASCII)


def api_floor(control):
    fields = "\n".join(line for line in control.splitlines() if not line.startswith("#"))
    floors = {}
    hosts = set()
    for stanza in re.split(r"\n\s*\n", fields):
        row = Parser().parsestr(stanza)
        host = row.get("Package")
        if host not in HOSTS:
            continue
        if host in hosts:
            raise ValueError(f"{host}: duplicate package entry")
        hosts.add(host)
        for clause in row.get("Depends", "").split(","):
            if not API.search(clause):
                continue
            match = FLOOR.fullmatch(clause.strip())
            if not match or host in floors:
                raise ValueError(f"{host}: expected one direct rpt-advanced-api (>= VERSION) dependency")
            floors[host] = match[1]
    if not floors:
        return ""
    if "rpt-advanced" not in hosts or set(floors) != hosts or len(set(floors.values())) != 1:
        raise ValueError("Controller API dependency floors must match across the selected hosts")
    return next(iter(floors.values()))


if __name__ == "__main__":
    try:
        print(api_floor(Path(sys.argv[1]).read_text()))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
