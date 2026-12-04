#!/usr/bin/env python3
"""The releases: one file robot/releases/<release>.repos each, the pinned package commits of a
release (vcstool format). The file name is the release, also the image tag of
ghcr.io/robotont/robotont-ros. A header line "# base: <image>" names the base image the robot
image is built from (default ros:jazzy-ros-base). Standard library only; used by the Semaphore
bootstrap (the Release dropdown), by "2. Deploy" and by the image workflow.

    releases.py list            one release per line
    releases.py base RELEASE    the base image of the release
    releases.py matrix          JSON for the image workflow: every release for amd64 and arm64
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RELEASES_DIR = os.path.join(ROOT, "robot", "releases")
DEFAULT_BASE = "ros:jazzy-ros-base"
RUNNERS = {"amd64": "ubuntu-24.04", "arm64": "ubuntu-24.04-arm"}


def releases():
    return sorted(os.path.basename(p)[:-len(".repos")] for p in glob.glob(os.path.join(RELEASES_DIR, "*.repos")))


def base_image(release):
    path = os.path.join(RELEASES_DIR, release + ".repos")
    if not os.path.exists(path):
        raise SystemExit(f"no such release: {release} (known: {', '.join(releases())})")
    with open(path) as f:
        for line in f:
            m = re.match(r"^#\s*base:\s*(\S+)", line)
            if m:
                return m.group(1)
    return DEFAULT_BASE


def matrix():
    return [{"release": r, "base": base_image(r), "arch": a, "runner": RUNNERS[a]} for r in releases() for a in RUNNERS]


def main(argv):
    if argv == ["list"]:
        print("\n".join(releases()))
    elif argv[:1] == ["base"] and len(argv) == 2:
        print(base_image(argv[1]))
    elif argv == ["matrix"]:
        print(json.dumps(matrix()))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
