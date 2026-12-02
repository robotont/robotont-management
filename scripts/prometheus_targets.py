#!/usr/bin/env python3
"""The Prometheus scrape targets: server/prometheus/targets/robots.json (file_sd_configs), the
record of every robot ever set up. "1. Setup Ubuntu" adds a robot, "0. Scan" updates the
addresses (scripts/robots.py), `forget` removes one. Not derived from the inventory on purpose:
a robot the scan no longer finds stays here, offline on the dashboard, until it is removed.
Standard library only; runs inside the Semaphore container and on the host.

    prometheus_targets.py ensure                       create an empty file when there is none
    prometheus_targets.py add NAME ADDRESS GENERATION  add or update one robot (3lite or 3)
    prometheus_targets.py remove NAME
    prometheus_targets.py list                         name and address per line
"""
import fcntl
import json
import os
import re
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGETS_FILE = os.path.join(ROOT, "server", "prometheus", "targets", "robots.json")
PORT = 9100


def load():
    try:
        with open(TARGETS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


class locked:
    """One writer at a time (two jobs may run at once): a lock file next to the targets."""
    def __enter__(self):
        os.makedirs(os.path.dirname(TARGETS_FILE), exist_ok=True)
        old = os.umask(0)       # every uid (host user, container user, root) must be able to lock
        try:
            self.fd = os.open(TARGETS_FILE + ".lock", os.O_CREAT | os.O_RDWR, 0o666)
        finally:
            os.umask(old)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
    def __exit__(self, *exc):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def save(targets):
    """Replace the file (it may belong to another uid; the directory is writable; the temporary
    name is unique so that a dead writer of another uid leaves no trap)."""
    targets = sorted(targets, key=lambda t: int(t["labels"].get("robotont_id", 0) or 0))
    content = json.dumps(targets, indent=2) + "\n"
    os.makedirs(os.path.dirname(TARGETS_FILE), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(TARGETS_FILE), prefix="robots.json.")
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.chmod(tmp, 0o644)
    os.replace(tmp, TARGETS_FILE)


def addresses():
    """name -> address of every target."""
    return {t["labels"]["robot"]: t["targets"][0].rsplit(":", 1)[0] for t in load() if t.get("labels", {}).get("robot")}


def add(name, address, generation):
    with locked():
        targets = [t for t in load() if t["labels"].get("robot") != name]
        targets.append({"targets": [f"{address}:{PORT}"],
                        "labels": {"robot": name, "robotont_id": re.sub(r"^robotont-", "", name), "generation": generation}})
        save(targets)
    return f"  {name}: scraped at {address}"


def remove(name):
    with locked():
        targets = load()
        kept = [t for t in targets if t["labels"].get("robot") != name]
        if len(kept) != len(targets):
            save(kept)
            return f"  {name}: removed from the Prometheus targets"
    return f"  {name}: not a Prometheus target"


def update_addresses(found):
    """found: name -> address from a scan. Returns the names whose address changed."""
    with locked():
        targets, moved = load(), []
        for t in targets:
            name = t["labels"].get("robot")
            if name in found and t["targets"][0] != f"{found[name]}:{PORT}":
                t["targets"] = [f"{found[name]}:{PORT}"]
                moved.append(name)
        if moved:
            save(targets)
    return moved


def main(argv):
    if argv == ["ensure"]:
        if not os.path.exists(TARGETS_FILE):
            save([])
        print(f"prometheus targets: {len(load())} robot(s) ({TARGETS_FILE})")
    elif argv[:1] == ["add"] and len(argv) == 4:
        print(add(argv[1], argv[2], argv[3]))
    elif argv[:1] == ["remove"] and len(argv) == 2:
        print(remove(argv[1]))
    elif argv == ["list"]:
        print("\n".join(f"{n} {a}" for n, a in addresses().items()))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
