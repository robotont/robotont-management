#!/usr/bin/env python3
"""Dynamic inventory: the robots found by the last "0. Scan" (server/state/robots.json), as the
group "scanned" with their addresses and numbers. Ansible reads this script together with the
files of this directory (groups.yaml, group_vars/), so every job can target any scanned robot
by name. The type and the camera flag are read from the robot itself (/etc/robotont/facts.json,
playbooks/select.yml). Standard library only; see scripts/robots.py.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import robots  # noqa: E402

if __name__ == "__main__":
    print("{}" if sys.argv[1:2] == ["--host"] else json.dumps(robots.inventory(), indent=2))
