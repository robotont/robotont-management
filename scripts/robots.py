#!/usr/bin/env python3
"""The robot list. The robots found by the last "0. Scan" (server/state/robots.json) ARE the
inventory (inventory/scanned.py reads this file): a robot the scan does not find is not offered
to the jobs. The dashboard keeps every robot ever set up (scripts/prometheus_targets.py). The
type and the camera flag live on the robot itself (/etc/robotont/facts.json, written by
"1. Setup Ubuntu"). Standard library only; runs inside the Semaphore container and on the host.

    robots.py networks          networks to scan: this machine's (server/state/networks.json), plus
                                the /24 of every robot of the last scan and of the Prometheus targets
    robots.py own-addresses     this machine's addresses, left out of the scan
    robots.py scanned FILE      record a scan result (JSON list of {name, address}): rewrites
                                server/state/robots.json, updates the Prometheus target addresses,
                                prints the list and the robots that are gone since the last scan
    robots.py choices           JSON dropdown entries for Semaphore: "all robots", then every robot
    robots.py inventory         Ansible dynamic inventory: every scanned robot, group "scanned"
    robots.py forget NAME       remove a robot from the scan result and the Prometheus targets
"""
import ipaddress
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prometheus_targets  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DISCOVERED_FILE = os.path.join(ROOT, "server", "state", "robots.json")
NETWORKS_FILE = os.path.join(ROOT, "server", "state", "networks.json")
NAME = re.compile(r"^robotont-([1-9][0-9]{0,2})$")


def robot_number(name):
    m = NAME.match(name)
    return int(m.group(1)) if m and int(m.group(1)) <= 254 else None


def by_number(names):
    return sorted(names, key=lambda n: robot_number(n) or 999)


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
    for address in [r["address"] for r in discovered().values()] + list(prometheus_targets.addresses().values()):
        try:
            nets.append(str(ipaddress.ip_interface(address + "/24").network))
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
    """Record a scan result: the list is replaced. Returns report lines."""
    import time
    now = time.strftime("%Y-%m-%d %H:%M")
    before = discovered()
    entries = {item["name"]: {"address": item["address"], "seen": now}
               for item in sorted(found, key=lambda i: robot_number(i["name"]) or 999) if robot_number(item["name"])}
    write_atomic(DISCOVERED_FILE, json.dumps(entries, indent=2) + "\n")
    moved = prometheus_targets.update_addresses({n: e["address"] for n, e in entries.items()})
    scraped = prometheus_targets.addresses()
    lines = []
    for name, entry in entries.items():
        state = "set up" if name in scraped else "new: run 1. Setup Ubuntu"
        if name in moved:
            state += f", moved from {before.get(name, {}).get('address', scraped.get(name, '?'))}"
        lines.append(f"  {name:<14} {entry['address']:<16} {state}")
    for name in by_number(set(before) - set(entries)):
        lines.append(f"  {name:<14} {'':<16} gone since the last scan (no longer offered to the jobs"
                     + ("; still on the dashboard)" if name in scraped else ")"))
    return lines


def forget(name):
    """Remove a robot from the scan result and from the Prometheus targets."""
    if not robot_number(name):
        raise SystemExit(f"not a robot name: {name}")
    lines = []
    found = discovered()
    if name in found:
        del found[name]
        write_atomic(DISCOVERED_FILE, json.dumps(found, indent=2) + "\n")
        lines.append(f"  {name}: removed from the scan result (a new scan lists it again)")
    lines.append(prometheus_targets.remove(name))
    return lines


def choices():
    """Dropdown entries, the same for every job: "all robots", then one entry per scanned robot."""
    found = discovered()
    if not found:
        return [{"name": "no robot in the last scan: run 0. Scan", "value": "none"}]
    return [{"name": "all robots", "value": "all"}] + [
        {"name": f"{n}  ({found[n]['address']})", "value": n} for n in by_number(found)]


def inventory():
    """Ansible dynamic inventory: every scanned robot, with its address and number."""
    found = discovered()
    hosts = {n: {"ansible_host": r["address"], "robotont_id": robot_number(n)} for n, r in found.items()}
    return {"scanned": {"hosts": by_number(hosts)}, "_meta": {"hostvars": hosts}}



def main(argv):
    if argv == ["networks"]:
        print("\n".join(networks()))
    elif argv == ["own-addresses"]:
        print("\n".join(own_addresses()))
    elif argv[:1] == ["scanned"] and len(argv) == 2:
        with open(argv[1]) as f:
            found = json.load(f)
        print("\n".join(scanned(found)) or "  no robot found")
    elif argv == ["choices"] or (argv[:1] == ["choices"] and len(argv) == 2):
        print(json.dumps(choices(), indent=2))
    elif argv == ["inventory"]:
        print(json.dumps(inventory(), indent=2))
    elif argv[:1] == ["forget"] and len(argv) == 2:
        print("\n".join(forget(argv[1])))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
