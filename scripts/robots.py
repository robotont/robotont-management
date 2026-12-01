#!/usr/bin/env python3
"""The robot list: enrolled robots (inventory/robots/*.yaml) and robots found by "0. Scan"
(server/state/robots.json). Standard library only; runs inside the Semaphore container and on the host.

    robots.py networks                 networks to scan: this machine's (server/state/networks.json),
                                       plus the /24 of every enrolled and every discovered robot
    robots.py own-addresses            this machine's addresses, left out of the scan
    robots.py scanned FILE             record the scan result (JSON list of {name, address}):
                                       rewrites server/state/robots.json, updates the address of an
                                       enrolled robot that moved, re-renders the Prometheus targets,
                                       prints the list
    robots.py select setup|enrolled SELECTION
                                       JSON list of the robots a job runs on: SELECTION is "new"
                                       (found by the scan, not enrolled), "all", a robot name, or
                                       names separated by commas
    robots.py choices setup|enrolled   JSON dropdown entries for Semaphore ([{name, value}])
    robots.py forget NAME              remove a robot: enrolment file, scan entry, Prometheus targets
"""
import glob
import ipaddress
import json
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROBOTS_DIR = os.path.join(ROOT, "inventory", "robots")
DISCOVERED_FILE = os.path.join(ROOT, "server", "state", "robots.json")
NETWORKS_FILE = os.path.join(ROOT, "server", "state", "networks.json")
NAME = re.compile(r"^robotont-([1-9][0-9]{0,2})$")
GENERATION = {"robotont_rpi": "3lite", "robotont_nuc": "3"}


def robot_number(name):
    m = NAME.match(name)
    return int(m.group(1)) if m and int(m.group(1)) <= 254 else None


def enrolled():
    """name -> {address, generation, camera, file} from the enrolment files."""
    robots = {}
    for path in sorted(glob.glob(os.path.join(ROBOTS_DIR, "*.yaml"))):
        text = open(path).read()
        name = os.path.basename(path).rsplit(".", 1)[0]
        address = re.search(r"ansible_host:\s*(\S+)", text)
        group = re.search(r"^(robotont_\w+):", text, re.M)
        camera = re.search(r"robotont_camera:\s*(\w+)", text)
        if address and robot_number(name):
            robots[name] = {"address": address.group(1), "generation": GENERATION.get(group.group(1) if group else "", "?"),
                            "camera": (camera.group(1).lower() == "true") if camera else False, "file": path}
    return robots


def discovered():
    """name -> {address, seen} from the last scan."""
    try:
        with open(DISCOVERED_FILE) as f:
            return {k: v for k, v in json.load(f).items() if robot_number(k)}
    except (OSError, ValueError):
        return {}


def own_addresses():
    """This machine's own addresses (server/state/networks.json): not robots, never probed."""
    try:
        with open(NETWORKS_FILE) as f:
            return [item["address"] for item in json.load(f)]
    except (OSError, ValueError, KeyError):
        return []


def networks():
    nets = []
    try:
        with open(NETWORKS_FILE) as f:
            nets += [item["network"] for item in json.load(f)]
    except (OSError, ValueError, KeyError):
        pass
    for robot in list(enrolled().values()) + list(discovered().values()):
        try:
            nets.append(str(ipaddress.ip_interface(robot["address"] + "/24").network))
        except ValueError:
            continue
    out = []
    for n in nets:
        if n not in out:
            out.append(n)
    return out


def write_atomic(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(content)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def scanned(found):
    """Record a scan result; returns report lines."""
    import time
    known = enrolled()
    now = time.strftime("%Y-%m-%d %H:%M")
    lines, moved = [], 0
    entries = {}
    for item in sorted(found, key=lambda i: robot_number(i["name"]) or 999):
        name, address = item["name"], item["address"]
        if not robot_number(name):
            continue
        entries[name] = {"address": address, "seen": now}
        if name in known:
            if known[name]["address"] != address:
                path = known[name]["file"]
                text = open(path).read()
                write_atomic(path, re.sub(r"(ansible_host:\s*)\S+", r"\g<1>" + address, text))
                lines.append(f"  {name:<14} {address:<16} enrolled, moved from {known[name]['address']} (inventory updated)")
                moved += 1
            else:
                lines.append(f"  {name:<14} {address:<16} enrolled")
        else:
            lines.append(f"  {name:<14} {address:<16} new: run 1. Setup Ubuntu")
    write_atomic(DISCOVERED_FILE, json.dumps(entries, indent=2) + "\n")
    for name, robot in known.items():
        if name not in entries:
            lines.append(f"  {name:<14} {robot['address']:<16} enrolled, not seen by this scan")
    if moved:
        subprocess.run(["python3", os.path.join(ROOT, "scripts", "prometheus_targets.py")], check=False)
    return lines


def forget(name):
    """Remove a robot from the fleet: its enrolment file, its scan entry, the Prometheus targets."""
    if not robot_number(name):
        raise SystemExit(f"not a robot name: {name}")
    lines = []
    path = os.path.join(ROBOTS_DIR, name + ".yaml")
    if os.path.exists(path):
        os.remove(path)
        lines.append(f"  {name}: enrolment file removed")
    found = discovered()
    if name in found:
        del found[name]
        write_atomic(DISCOVERED_FILE, json.dumps(found, indent=2) + "\n")
        lines.append(f"  {name}: removed from the scan result (a new scan lists it again)")
    subprocess.run(["python3", os.path.join(ROOT, "scripts", "prometheus_targets.py")], check=False)
    return lines or [f"  {name}: was not known"]


def select(kind, selection):
    """The robots a job runs on, as [{name, address, enrolled, generation, camera}]."""
    known, found = enrolled(), discovered()
    if kind == "enrolled":
        pool = {n: {**r, "enrolled": True} for n, r in known.items()}
    else:   # setup: everything the scan found; enrolled robots not seen by the scan stay selectable
        pool = {n: {**r, "enrolled": True} for n, r in known.items()}
        for n, r in found.items():
            pool[n] = {"address": r["address"], "enrolled": n in known,
                       "generation": known.get(n, {}).get("generation", "?"), "camera": known.get(n, {}).get("camera", False)}
    if selection == "all":
        names = list(pool)
    elif selection == "new":
        names = [n for n, r in pool.items() if not r["enrolled"]]
    else:
        names = [n for n in selection.split(",") if n in pool]
    return [{"name": n, "address": pool[n]["address"], "enrolled": pool[n]["enrolled"],
             "generation": pool[n]["generation"], "camera": pool[n]["camera"]}
            for n in sorted(names, key=lambda n: robot_number(n) or 999)]


def choices(kind):
    """Dropdown entries. The first entries select several robots; then one entry per robot."""
    known, found = enrolled(), discovered()
    if kind == "enrolled":
        entries = [{"name": "all robots", "value": "all"}]
        for n in sorted(known, key=lambda n: robot_number(n) or 999):
            entries.append({"name": f"{n}  ({known[n]['address']})", "value": n})
        if not known:
            entries = [{"name": "no robot enrolled yet: run 1. Setup Ubuntu", "value": "none"}]
        return entries
    new = [n for n in found if n not in known]
    entries = [{"name": f"all new robots ({len(new)} found by the last scan)", "value": "new"},
               {"name": "all robots", "value": "all"}]
    names = sorted(set(found) | set(known), key=lambda n: robot_number(n) or 999)
    for n in names:
        address = found[n]["address"] if n in found else known[n]["address"]
        state = ("enrolled" if n in known else "new") + ("" if n in found else ", not in the last scan")
        entries.append({"name": f"{n}  ({address}, {state})", "value": n})
    return entries


def main(argv):
    if argv[:1] == ["networks"]:
        print("\n".join(networks()))
    elif argv[:1] == ["own-addresses"]:
        print("\n".join(own_addresses()))
    elif argv[:1] == ["scanned"] and len(argv) == 2:
        with open(argv[1]) as f:
            found = json.load(f)
        print("\n".join(scanned(found)) or "  no robot found")
    elif argv[:1] == ["select"] and len(argv) == 3 and argv[1] in ("setup", "enrolled"):
        print(json.dumps(select(argv[1], argv[2])))
    elif argv[:1] == ["choices"] and len(argv) == 2 and argv[1] in ("setup", "enrolled"):
        print(json.dumps(choices(argv[1]), indent=2))
    elif argv[:1] == ["forget"] and len(argv) == 2:
        print("\n".join(forget(argv[1])))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
