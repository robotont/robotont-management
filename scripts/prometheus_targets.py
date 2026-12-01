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
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGETS_FILE = os.path.join(ROOT, "server", "prometheus", "targets", "robots.json")
PORT = 9100


def load():
    try:
        with open(TARGETS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save(targets):
    """Replace the file (it may belong to another uid; the directory is writable)."""
    targets = sorted(targets, key=lambda t: int(t["labels"].get("robotont_id", 0) or 0))
    content = json.dumps(targets, indent=2) + "\n"
    os.makedirs(os.path.dirname(TARGETS_FILE), exist_ok=True)
    tmp = TARGETS_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write(content)
    os.chmod(tmp, 0o644)
    os.replace(tmp, TARGETS_FILE)


def addresses():
    """name -> address of every target."""
    return {t["labels"]["robot"]: t["targets"][0].rsplit(":", 1)[0] for t in load() if t.get("labels", {}).get("robot")}


def add(name, address, generation):
    targets = [t for t in load() if t["labels"].get("robot") != name]
    targets.append({"targets": [f"{address}:{PORT}"],
                    "labels": {"robot": name, "robotont_id": re.sub(r"^robotont-", "", name), "generation": generation}})
    save(targets)
    return f"  {name}: scraped at {address}"


def remove(name):
    targets = load()
    kept = [t for t in targets if t["labels"].get("robot") != name]
    if len(kept) != len(targets):
        save(kept)
        return f"  {name}: removed from the Prometheus targets"
    return f"  {name}: not a Prometheus target"


def update_addresses(found):
    """found: name -> address from a scan. Returns the names whose address changed."""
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
