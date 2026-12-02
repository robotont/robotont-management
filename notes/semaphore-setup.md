# Semaphore setup

Semaphore is the operator interface for setting robots up and deploying stacks. It is not a monitoring tool: robot
health goes to Prometheus and Grafana later ([05](05-implementation-plan.md)). The server side is
configured automatically; the only input is `server/.env` with the robot-side values (SSH key
path, sudo password, Wi-Fi). Security model: the instance runs on the maintainer's machine or
inside the UT private network, so the admin credentials are fixed (`admin` / `admin`) and the key
store is not encrypted at rest.

## Start

```
cp server/.env.example server/.env      # fill in: ROBOT_SSH_KEY_FILE, ROBOT_SUDO_PASSWORD, Wi-Fi values
docker compose -f server/compose.yaml up -d
open http://localhost:3000              # admin / admin
```

`up -d` also starts Prometheus (`:9090`) and Grafana (`:3001`, `admin` / `admin`), see
[10-monitoring.md](10-monitoring.md). It starts Semaphore (`semaphoreui/semaphore:v2.19.14`, pinned; embedded SQLite database) and
then the one-shot service `bootstrap`, which waits for the API and creates or updates, from
`server/.env` and `server/templates.json`:

| Object | Name | Content |
|---|---|---|
| Project | Robotont fleet | |
| Key | `peko-ssh` | the private key from `ROBOT_SSH_KEY_FILE`, login `ROBOT_USER` |
| Key | `peko-sudo` | login `root` (the user to become), password `ROBOT_SUDO_PASSWORD` |
| Key | `none` | for the local repository |
| Repository | robotont-management | local path `/repositories/robotont-management` (this working tree, bind-mounted, submodules included), branch `main` |
| Inventory | robots | type File, the directory `inventory/` (groups, the dynamic `scanned.py`, group_vars), user credentials `peko-ssh`, sudo credentials `peko-sudo` |
| Environment | robotont-secrets | extra variable `robot_password` (server/.env ROBOT_PASSWORD); task environment variables SEMAPHORE_URL, SEMAPHORE_ADMIN, SEMAPHORE_ADMIN_PASSWORD, so that "0. Scan" can refresh the dropdowns through the API from inside the task |
| Templates | the tasks below | from `server/templates.json`; the Stack dropdown from `robot/stacks`; templates not listed there are removed |

Until 2026-12-01 the bootstrap also patched the upstream submodules for "Setup ROS (legacy)";
that job, the submodules under `external/` and `patches/` were removed with it (the `host`
stack still runs a robot that was provisioned that way).

Re-run `docker compose -f server/compose.yaml up -d` after editing `.env` or `templates.json`:
the bootstrap is idempotent and updates in place (`docker logs robotont-semaphore-bootstrap`).

## The tasks

Numbered in the order they are needed. Each run dialog asks only for what the task needs; there
is no Limit, tag or CLI argument field.

| Task | Dialog fields | What it does | Time |
|---|---|---|---|
| 0. Find robots | Network (dropdown), Other network | only when `robotont-N.local` does not resolve: probes the network for SSH hosts, logs in with the fleet key, lists every `robotont-N` with its address. Changes nothing | 30 s |
| 1. Setup Ubuntu | Robot, Robots, Type | once per robot: SSH and sudo check; on Lite robots the Ubuntu Server prerequisites (updates suite, NetworkManager, BlueZ, avahi, network handover and one reboot); hostname, udev symlinks, device groups, hotspot and lab Wi-Fi profiles; Docker Engine; node_exporter; writes `inventory/robots/robotont-N.yaml` and refreshes the Prometheus targets | about 5 min on a fresh Lite robot; seconds when re-run |
| 2. Deploy | Robot number | the stacks of this repository ([07](07-container-runtime.md)): `/srv/robotont`, image pulls from GHCR, `robotont.service`, metrics timer; the first deploy selects the `driver` stack, later deploys restart it when its image changed | 1 to 6 min; 15 to 40 min when the image must be built on the robot |
| 3. Switch stack | Robot number, Stack | activates a stack on one robot | 1 min |
| 4. Run image | Robot number, Image, Name, Command, Hardware access | runs any container image on one robot as a stack: generates `/srv/robotont/stacks/<name>/compose.yaml` on the robot (host network, ROS environment, optional `/dev` access), pulls the image as `peko`, activates it. Needs 2. Deploy on that robot. Nothing is written to the repository | 1 to 3 min plus the pull |

Fields:

- **Network**: a dropdown filled by the bootstrap on every `up -d`: the IPv4 networks of the
  Docker host's interfaces (`server/networks.json`, written by the compose service
  `host-networks` with host networking; `scripts/host_networks.py` skips loopback, Docker,
  bridge, veth, Tailscale and Docker Desktop's VM network, and shrinks anything larger than
  /22 to the /24 of the address) plus the /24 of every known robot. On Docker Desktop the
  host networking shows the VM, so only the robots' networks appear there.
- **Other network** (optional): a CIDR typed by hand, at most /22; it overrides the dropdown.
- **Robot address**: IP or DNS name Ansible reaches the robot at. `.local` names work when the
  Docker host resolves mDNS (Docker Desktop on macOS does); on a Linux server without mDNS use an
  IP with a DHCP reservation, a DNS name, or `extra_hosts` in `server/compose.yaml`. When the
  name does not resolve, "0. Find robots" prints the address.
- **Robot number** N (1 to 254): hostname `robotont-N`, `ROS_DOMAIN_ID` N, hotspot `192.168.200.N`.
- **Robot type**: Robotont 3 Lite (Raspberry Pi 5) or Robotont 3 (Intel NUC); selects the group
  and its variables (release, sensors).
- **Camera**: yes when the IMX500 AI camera is fitted (Lite robots); no skips the camera stack.
- **Stack**: the directories under `robot/stacks` (`host` only where ROS is installed on
  the host). The dropdown is filled when the bootstrap runs: after adding a stack, run
  `docker compose -f server/compose.yaml up -d` again.

- **Image**: a reference such as `traefik/whoami:v1.11.0`, `prom/node-exporter:v1.9.1` or
  `ghcr.io/org/app:tag`. A private registry works after `docker login` as `peko` on the robot.
- **Name** (optional): the stack name, `[a-z0-9-]`; empty takes the image name
  (`prom/node-exporter:v1.9.1` becomes `node-exporter`). Names of repository stacks are refused.
- **Command** (optional): replaces the image's command, for example `ros2 run demo_nodes_cpp talker`.
- The container always gets `/dev` read-only and the mainboard, lidar and gamepad device majors
  (the `hardware` definition of `_common/services.yaml`).
  A generated stack is re-activated by running the task again with the same name;
  "3. Switch stack" driver brings the bringup back. Remove one on the robot with
  `sudo rm -r /srv/robotont/stacks/<name>`.

The Wi-Fi values are the same for every robot and come from `.env` through the environment.

Every task runs on exactly the robot named in the dialog. The playbooks target the group
`robots`, which is empty on disk; each task puts the selected robot into it at run time.

## Inventory: the last scan

Decided 2026-12-01 ("wipe is okay, Grafana shows the actual state"): the inventory is the
result of the last "0. Scan" and nothing else. `inventory/scanned.py` is a dynamic inventory
script that reads `server/state/robots.json` and lists every robot that answered, group
`scanned`, with its address and number. A robot that did not answer is gone from the list until
a scan finds it again. There are no enrolment files any more.

What the server does not know, the robot carries: "1. Setup Ubuntu" writes
`/etc/robotont/facts.json` (`generation`, `camera`) on the robot. `playbooks/select.yml`,
imported by every job, turns the inputs into the run-time group `robots`: the dropdown `robot`
("all", the default, or one) or the text `robots` (numbers, lists and ranges such as `7 8 51`
or `7-11`, winning over the dropdown; a reversed range stops the job, a number that is not in
the last scan is skipped with a message, `034` means 34). Then, per robot: the address must
still answer as that robot (`hostname` over SSH; the scan may be old, and after a DHCP
reshuffle a name could point at another robot), the facts file is read and checked (a broken
file stops the job with a clear message), the recorded camera flag becomes `robotont_camera`,
the set-up robots go into their type group (so `inventory/group_vars` apply) and into `ready`,
the group the jobs run on. With `require_setup` (jobs 2 to 4) a named robot without the file
stops the job, and under "all robots" it is skipped with a message.

Setup's own inputs: Type (`auto`, the default: a robot set up before keeps its type, a new one
gets it from the hardware; or Pi/NUC) and Camera (`auto`: keep the recorded flag, probe a new
Lite robot; or yes/no). A robot that came back from the reboot with a new address is recorded
in the list by Setup (`robots.py moved`) and the dropdowns are refreshed, so the next job finds
it. Deploy ends with a check that the images of the active stack are on the robot; if not, the
job fails with the message (the service and the switch tool are already in place, so
"3. Switch stack" to a stack whose images are there works).

The dashboard is the long-term record: `server/prometheus/targets/robots.json` keeps every
robot ever set up (notes/10). The dropdowns (`scripts/robots.py choices`) are "all robots" plus
every scanned robot with its address; "0. Scan" refreshes them through the API, so reload the
page after a scan (the Scan job's description says so).

Two jobs never run at once: the project has `max_parallel_tasks: 1`, so tasks queue. The state
files (`server/state/robots.json`, the Prometheus targets) are written under a file lock with a
unique temporary name, so a run from a terminal and a task in the container cannot corrupt
them either.

## From a terminal

The same tasks without the UI, with the dialog fields as `--var` (also how the setup was verified):

```
docker compose -f server/compose.yaml run --rm -T bootstrap run "0. Scan" --var network=192.168.1.0/24
docker compose -f server/compose.yaml run --rm -T bootstrap run "1. Setup Ubuntu" --var robot=robotont-123 --var robotont_type=3lite
docker compose -f server/compose.yaml run --rm -T bootstrap run "2. Deploy" --var robot=robotont-123 --var robotont_internet=true
docker compose -f server/compose.yaml run --rm -T bootstrap run "3. Switch stack" --var robot=robotont-123 --var stack=driver
docker compose -f server/compose.yaml run --rm -T bootstrap run "4. Run image" --var robot=robotont-123 --var image=traefik/whoami:v1.11.0
```

`playbooks/status.yml` (read-only report of every scanned robot) runs from the command line only:
`ansible-playbook playbooks/status.yml -K`.

## Linux host (Docker Engine, not Docker Desktop)

Verified 2026-11-04 on Ubuntu 24.04 with Docker Engine 29. Three differences from macOS:

- The `bootstrap` service runs as root (`user: "0:0"` in `server/compose.yaml`): a bind mount keeps
  the host owner and `0600` mode of the SSH key, which the image's user (uid 1001) cannot read.
- The container writes the scan state and the Prometheus targets into the bind-mounted
  repository as uid 1001. The bootstrap (root) makes exactly those two directories world-writable (no sticky
  bit: a job replaces a file you own) (`server/state`, `server/prometheus/targets`) on every `up -d`, and
  gives files the container wrote (owned by uid 1001 until then) back to you. Before 2026-11-05 this
  needed a manual ACL (`setfacl -R -m u:1001:rwX .`); it does not any more.
- `robotont-N.local` does not resolve inside the container (no mDNS in Docker's resolver). The
  scan records IP addresses, and a new scan follows an address change. The laptop itself still
  resolves `.local` through avahi (`nss-mdns`), so `ansible-playbook` from a terminal can use the name.

Bench setup, robot on a cable straight into the laptop (NetworkManager connection in `shared`
mode, laptop `10.42.0.1`): NetworkManager inserts `REJECT` rules for forwarded traffic to the
shared interface that does not come from its subnet, above Docker's rules, so the Semaphore
container cannot reach the robot although the laptop can ("Connection refused" in the task log).
Allow it for the session (not persistent; `enp0s31f6` is the shared interface, `br-+` matches
the bridge of every compose network, `docker0` alone is not enough):

```
sudo iptables -I FORWARD 1 -i br-+ -o enp0s31f6 -j ACCEPT
```

NetworkManager re-inserts its rules above everything each time the link comes up, so the rule
is lost whenever the robot reboots or the cable is replugged (seen 2026-11-04: the profile
re-activated six seconds after the robot's reboot and the next task got "Connection refused"
again). For a bench that is used more than once, let NetworkManager re-add it itself:

```
sudo tee /etc/NetworkManager/dispatcher.d/90-robotont-bench >/dev/null <<'EOT'
#!/bin/sh
# robotont bench: let Docker's compose bridges reach the shared Ethernet interface. NetworkManager
# inserts its shared-mode REJECT rules every time the link comes up; this puts ours above them.
[ "$1" = "enp0s31f6" ] && [ "$2" = "up" ] && iptables -I FORWARD 1 -i br-+ -o "$1" -j ACCEPT
exit 0
EOT
sudo chmod 755 /etc/NetworkManager/dispatcher.d/90-robotont-bench
```

## Notes

- Semaphore auto-installs any `requirements.yml` it finds in the repository from Ansible Galaxy
  on every task. The repository therefore keeps none; the image already ships `community.general`,
  which the upstream `ros` role needs.
- Templates are matched by name: renaming one in `templates.json` creates the new one and removes
  the old one. The bootstrap only touches the project named in `PROJECT_NAME` (default "Robotont fleet").
- Switching from the local path to a GitHub clone later: change `git_url`/`REPO_PATH` in
  `server/bootstrap.py` (or the repository in the UI), remove the bind mount, and check that the
  submodules are initialised in Semaphore's checkout. Enrolment files then need a push from the
  Semaphore side or a move of the inventory out of the repository.
- To reach the LAN instead of localhost only, set `SEMAPHORE_BIND=0.0.0.0` in `server/.env`
  (Semaphore, Grafana and Prometheus alike).
- Upgrading Semaphore: change the pinned tag in `server/compose.yaml`; the API used by the
  bootstrap (`/api/projects`, keys, repositories, inventory, environment, templates with
  `survey_vars` and `task_params`, tasks) has been stable across 2.x, but re-run and read the
  bootstrap log after an upgrade.
