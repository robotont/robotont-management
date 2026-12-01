# mDNS and robot addressing: what can fail, and what is robust

Working note, 2026-11-30, after the lab incident with robotont-51 on 2026-11-19 (notes/07 and the
session log): the robot's name did not resolve, the Setup job timed out after the Wi-Fi
handover, and the robot was never enrolled.

## Where mDNS is used today

Only by people, never by a job once a robot is enrolled:

- README: "wait until `robotont-N.local` answers to ping", `ssh peko@robotont-N.local docker login`,
  and the name as an example value for "Robot address".
- "1. Setup Ubuntu" stores whatever was typed as `ansible_host` in `inventory/robots/<name>.yaml`.
  Every later job and the Prometheus targets use that value. The Semaphore container on Linux
  cannot resolve `.local`, so in practice the stored value is an IP address.
- The headless role installs avahi on the robot; the host role turns Wi-Fi power saving off
  (otherwise the Pi misses multicast queries that the access point buffers between beacons).

So the real dependency of the system is not mDNS: it is that the IP address written at
enrolment stays valid. When the DHCP lease changes, every job says "unreachable" and the
dashboard shows the robot offline, with no hint why.

## Why mDNS fails: a checklist by layer

Robot:
- avahi not installed. Raspberry Pi Imager cards install it in cloud-init only when the first boot
  has internet, and never retry. Seen on robotont-51 (no listener on UDP 5353 until the Setup job).
- avahi announces an address only after the interface has one; after a lease change the old
  address stays in caches for up to 2 minutes (TTL), and the handover leaves two addresses for a
  while.
- Name conflicts: two cards with the same hostname make avahi rename one to `robotont-N-2.local`.
- A firewall on the robot that drops UDP 5353 (ufw is off by the host role, for DDS anyway).
- Wi-Fi power saving: multicast is delivered to sleeping clients only at DTIM intervals; queries
  get lost. The host role disables it.

Network:
- Multicast does not cross routers: mDNS works inside one L2 segment only. Separate VLANs,
  subnets, or a robot on its own hotspot are invisible to a laptop on the lab network.
- Access points that isolate clients (phone hotspots, guest and eduroam-style networks, Mikrotik
  `default-forwarding=no`) drop client-to-client traffic, multicast included.
- Some access points filter or rate-limit multicast ("multicast helper" settings, IGMP snooping
  without flooding of 224.0.0.251). Not the case on the lab Mikrotik: tested both directions on
  2026-11-19 with 224.0.0.251:5353, after the robot had finished rebooting.
- A Tailscale or VPN path carries no multicast at all.

Management host:
- Linux: needs `libnss-mdns` and the `mdns4_minimal` entry in `/etc/nsswitch.conf`; Ubuntu Server
  lacks both. systemd-resolved has its own mDNS, off by default per link.
- Docker on Linux: containers have no mDNS, hence the IP in the inventory and "0. Find robots".
- Windows: the Windows side resolves `.local`, but the Ubuntu terminal (WSL 2) runs in its own NAT
  network and does not. The README's `ssh peko@robotont-N.local` does not work there as written.
- macOS: native.

Limits even when it works: one network segment, no stable identity (a name maps to whatever
address the robot has now), no authentication, and nothing a server can rely on.

## What is robust

1. **A stable address per robot, by convention 192.168.200.N.** The hotspot already uses it
   (`robotont_hotspot_address`), and the lab Mikrotik handed robotont-51 exactly .51, which looks
   like a static lease by MAC. Make it explicit: the lab router has one static lease per robot
   (MAC to .N), the enrolment file records the MAC, and the convention is documented. Lease
   changes stop happening. Cost: one router entry per robot, lab-specific.
2. **Make the robot's DHCP identity stable across the handover.** NetworkManager sends a
   different client identifier than the Imager's systemd-networkd, so the router issues a new
   lease at the first Setup run (seen on the bench, .238 to .239, and in the lab, .5 to .51).
   `dhcp-identifier: mac` in the rendered netplan makes NetworkManager use the MAC, which is what
   static leases key on.
3. **Rediscovery instead of a fixed address.** Record the robot's SSH host-key fingerprint at
   enrolment. When a job finds `ansible_host` unreachable, scan the robot's /24 for SSH hosts (the
   "0. Find robots" code) and pick the one whose host key matches, then update the enrolment file
   and the Prometheus targets. Also the right fix for the Setup job's wait after the handover
   reboot. Works from the container, needs nothing from the router.
4. **Tailscale.** Gives every robot a stable name (`robotont-51`) and address on any network, with
   no multicast involved, and lets the management host be anywhere. The planned direction; once
   it is in place, mDNS is only a convenience for students on the lab Wi-Fi.

Not worth doing: an mDNS reflector on the router (fixes only the multicast-across-segments case,
leaves everything else), or putting `.local` names in the inventory (the container cannot resolve
them).

## Recommended order

Convention first (1, documentation and router), then the two code changes (2 and 3) in the
headless role and the Setup job, then Tailscale when the time comes. The README's Windows path
needs one sentence: resolve the name in PowerShell (`ping robotont-N.local`) and use the address
in the Ubuntu terminal.

## Implemented on 2026-11-30: the scan-driven workflow

Leonid's target: image the card, press "0. Scan", select robots from a dropdown in every job, no
numbers or addresses to type. Semaphore's dialog has String, Integer, Secret, Enum and Text
fields and no checkboxes, so the Robot dropdown offers "all robots" and each robot (since
2026-12-01 the scan result is the inventory, `inventory/scanned.py`, and a "Robots" text field
takes numbers and ranges); a job inside the Semaphore container refreshes those dropdowns through the API
(`bootstrap.py dropdowns`, admin credentials are in the container's environment).

- `scripts/robots.py`: the robot list (enrolled from `inventory/robots/`, discovered from
  `server/state/robots.json`), the networks to scan, the dropdown entries, the selection.
- `playbooks/scan.yml`: probe, hostname, record (moved addresses update the enrolment file and
  the Prometheus targets), refresh the dropdowns.
- `playbooks/setup_ubuntu.yml`: selection, facts, `group_by` on the architecture (the group
  brings the Lite or NUC variables), the headless role up to the handover wait, then
  `rediscover.yml` (imported), the reboot (`tasks/reboot.yml`), `rediscover.yml` again,
  `verify.yml`, host role, Docker, node_exporter, enrolment, dropdown refresh. Both waits sit in
  a block whose rescue marks a robot that did not come back at its address; the rediscovery
  probes the robot's /24 by hostname and continues at the new address.
- Configuration: `ROBOT_PASSWORD` (sudo and hotspot) and `ROBOT_SSH_KEY_FILE` (default
  `~/.ssh/id_ed25519`). The lab Wi-Fi profile the host role used to write is removed from the
  robot: the Imager card carries the lab Wi-Fi.
- The 192.168.200.N convention and `dhcp-identifier: mac` were not implemented: the scan binds
  names to addresses, and the rediscovery covers the handover reboot.

## The test fleet (2026-11-30)

`test/fleet/fleet.sh` creates fake robots as Multipass VMs (`up 7 8 9`, `list`, `down 7 8 9` or
`down all`, which also removes their enrolment files). Each VM gets the cloud-init an Imager card
would have: hostname robotont-N, user peko with ROBOT_PASSWORD from server/.env and the public
key of ROBOT_SSH_KEY_FILE. The VMs sit on the Multipass bridge (10.97.0.0/24 here), which the
Semaphore container reaches without any firewall rule, and which `0. Scan` lists among the host
networks. Because the VMs are x86, Setup is run with `robotont_type=3lite` to take the Lite path.
Limits: no Wi-Fi (the hotspot profile is written but never activates), no hardware. Since
2026-12-01 the Lite image is also built for amd64, so a VM with 2 GB (`FLEET_MEMORY=2G`) can
pull it and run the `driver` stack without devices; a 1 GB VM must not build (the build
fallback refuses it) and gets Deploy with internet access off, then `test-talker` or "4. Run image".

Found while setting it up: VirtualBox's kernel modules must be unloaded (`sudo modprobe -r
vboxnetadp vboxnetflt vboxdrv`) or KVM refuses every guest; the snap cannot read /tmp;
`FLEET_MIRROR=http://ee.archive.ubuntu.com/ubuntu` when Canonical's archive is unreachable.
