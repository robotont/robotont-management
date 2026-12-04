#!/bin/bash
# A local fleet of fake robots in Multipass VMs, for testing the jobs without a physical robot.
# Each VM is an Ubuntu Server 24.04 cloud image configured like a card from Raspberry Pi Imager:
# hostname robotont-N, user peko with the password from server/.env and your SSH key. The VMs are
# x86 and have no Wi-Fi or hardware: they test the jobs, not the Pi kernel. Nothing here is
# committed except this script; the VMs live in Multipass, "down" also removes them from the scan
# result and the Prometheus targets.
#
#   test/fleet/fleet.sh up 7 8 9      create (or start) robotont-7, -8, -9
#   test/fleet/fleet.sh list          addresses and state
#   test/fleet/fleet.sh down 7 8 9    delete the VMs (and their scan and dashboard entries)
#   test/fleet/fleet.sh down all      delete every robotont-* VM
#   FLEET_MIRROR=http://ee.archive.ubuntu.com/ubuntu test/fleet/fleet.sh up 7   use another Ubuntu mirror
#
# Install Multipass once: sudo snap install multipass
# Then: "0. Scan" finds the VMs (their network is one of this machine's), "1. Setup Ubuntu" with
# the type Pi (robotont_type=3lite) sets them up as Robotont 3 Lite, for example from the command line:
#   docker compose -f server/compose.yaml run --rm -T bootstrap run "1. Setup Ubuntu" --var robot=robotont-7 --var robotont_type=3lite
# "2. Deploy" pulls the Lite image (built for amd64 too) on a VM with FLEET_MEMORY=2G and starts the
# driver stack without devices; a 1 GB VM gets internet access = no (the build fallback refuses it).
# A robot image is about 4 GB: FLEET_DISK=20G for a VM that will hold more than one release.
set -euo pipefail
cd "$(dirname "$0")/../.."

ENV_FILE=server/.env
CPUS=${FLEET_CPUS:-1}
MEMORY=${FLEET_MEMORY:-1G}
DISK=${FLEET_DISK:-10G}
IMAGE=${FLEET_IMAGE:-24.04}
MIRROR=${FLEET_MIRROR:-}          # for example http://ee.archive.ubuntu.com/ubuntu, when archive.ubuntu.com is unreachable

die() { echo "fleet: $*" >&2; exit 2; }
need() { command -v "$1" > /dev/null || die "$1 is not installed ($2)"; }

read_env() {
  [ -f "$ENV_FILE" ] || die "$ENV_FILE not found (copy server/.env.example)"
  PASSWORD=$(grep -E '^ROBOT_PASSWORD=' "$ENV_FILE" | cut -d= -f2- || true)
  KEY=$(grep -E '^ROBOT_SSH_KEY_FILE=' "$ENV_FILE" | cut -d= -f2- || true)
  KEY=${KEY:-$HOME/.ssh/id_ed25519}
  KEY=${KEY/#\~/$HOME}
  [ -n "$PASSWORD" ] || die "ROBOT_PASSWORD is empty in $ENV_FILE"
  [ -f "$KEY.pub" ] || die "public key $KEY.pub not found"
}

cloud_init() {  # cloud_init <name>: what Raspberry Pi Imager puts on the card, for one VM
  local name=$1 hash
  hash=$(openssl passwd -6 "$PASSWORD")
  cat <<YAML
#cloud-config
hostname: $name
manage_etc_hosts: true
users:
  - default                 # keeps the ubuntu user Multipass itself logs in with
  - name: peko
    groups: [adm, sudo, dialout, plugdev, video]
    shell: /bin/bash
    lock_passwd: false
    passwd: "$hash"
    sudo: ALL=(ALL) ALL
    ssh_authorized_keys:
      - $(cat "$KEY.pub")
ssh_pwauth: true
package_update: false
YAML
  if [ -n "$MIRROR" ]; then
    cat <<YAML
apt:
  primary:
    - arches: [default]
      uri: $MIRROR
  security:
    - arches: [default]
      uri: $MIRROR
YAML
  fi
}

up() {
  need multipass "sudo snap install multipass"; need openssl "apt install openssl"; read_env
  [ $# -ge 1 ] || die "usage: fleet.sh up N [N ...]"
  local n name tmp
  for n in "$@"; do
    if ! { [[ "$n" =~ ^[1-9][0-9]{0,2}$ ]] && [ "$n" -le 254 ]; }; then die "robot number 1 to 254 expected, got '$n'"; fi
    name=robotont-$n
    if multipass info "$name" > /dev/null 2>&1; then
      echo "fleet: $name exists, starting it"; multipass start "$name"; continue
    fi
    # Multipass is a snap and cannot read /tmp: the file goes under the repository (home directory).
    mkdir -p server/state; tmp=server/state/cloud-init-$name.yaml; cloud_init "$name" > "$tmp"
    echo "fleet: launching $name ($CPUS cpu, $MEMORY, $DISK, Ubuntu $IMAGE)"
    # Multipass waits for cloud-init and gives up early on a small VM; the VM keeps booting.
    multipass launch "$IMAGE" --name "$name" --cpus "$CPUS" --memory "$MEMORY" --disk "$DISK" \
      --timeout 600 --cloud-init "$tmp" || echo "fleet: $name: launch reported a timeout; check it with: fleet.sh list"
    rm -f "$tmp"
  done
  list
}

list() {
  need multipass "sudo snap install multipass"
  multipass list --format csv | awk -F, 'NR > 1 && $1 ~ /^robotont-/ {printf "  %-14s %-10s %s\n", $1, $2, $3}'
}

down() {
  need multipass "sudo snap install multipass"
  [ $# -ge 1 ] || die "usage: fleet.sh down N [N ...] | all"
  local names n
  if [ "$1" = all ]; then
    names=$(multipass list --format csv | awk -F, 'NR > 1 && $1 ~ /^robotont-/ {print $1}')
  else
    names=""; for n in "$@"; do names="$names robotont-$n"; done
  fi
  for n in $names; do
    echo "fleet: deleting $n"
    multipass delete --purge "$n" 2>/dev/null || true
    python3 scripts/prometheus_targets.py remove "$n" > /dev/null 2>&1 || true
    # also out of the scan state, so that the robot dropdowns stop offering it
    [ -f server/state/robots.json ] && python3 - "$n" <<'PY'
import json, os, sys
path = "server/state/robots.json"
try:
    robots = json.load(open(path))
except (OSError, ValueError):
    sys.exit(0)
robots.pop(sys.argv[1], None)
with open(path + ".tmp", "w") as f:       # replace, not rewrite: the file may belong to the container's user
    json.dump(robots, f, indent=2)
os.replace(path + ".tmp", path)
PY
  done
  echo "fleet: run docker compose -f server/compose.yaml up -d to refresh the dropdowns"
}

case "${1:-}" in
  up)   shift; up "$@" ;;
  list) list ;;
  down) shift; down "$@" ;;
  *)    sed -n '2,20p' "$0"; exit 2 ;;
esac
