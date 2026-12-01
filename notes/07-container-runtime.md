# 07. Stacks (Docker on the robots)

## Why

What runs on a robot is a *stack*: the plain driver, a demo for a presentation
(`university-celebration-day-demo-2026`), a development setup (`leonid-development-camera`), a
student environment. Stacks are switched from Semaphore without reinstalling anything, and a
robot needs no ROS on the host: everything ROS lives in images that CI builds and the robots
pull. Several containers may hold several pieces of hardware, and monitoring shows which. The
firmware's OLED menu for selecting containers (branch `v3.0-devel-jyrgen`, not merged) proves the
intent; the switch itself is done from Semaphore.

Decisions taken with the user: 2026-09-23 students enter through sshd in the student container
on port 2222, the study-room default is `student`; 2026-09-27 the term is *stack*, robots are
Docker-only (the upstream host-ROS setup stays as "Setup ROS (legacy)"), the docker files live
under `/srv/robotont`, images are built by GitHub Actions and pulled from GHCR (public).

## How it works

```
/etc/robotont/stack  ──►  robotont.service  ──►  robotont-stack run
   (one word, e.g.                (systemd,               │
    driver)                        User=peko)             ├─ compose.yaml: docker compose -p robotont up   (foreground)
                                                          └─ run.sh:       host bringup (stack "host", legacy)
/etc/robotont/robotont.env ─── identity and options (Ansible-managed), read by both
/srv/robotont/stacks/<name>/ ─── deployed from robot/stacks in this repository
/srv/robotont/images/, releases/ ─── the Dockerfiles and pinned releases (fallback build only)
```

- **One stack at a time.** The compose project name is always `robotont`, so `up
  --remove-orphans` removes the previous stack's containers, and fixed container names
  (`robotont-driver`) make two drivers impossible. A stack may contain several containers.
- **Switching** is `robotont-stack switch <name>`: validate, write the word, restart the unit.
  Semaphore runs it through `playbooks/switch_stack.yml` (task "3. Switch stack": Robot
  number, Stack; the dropdown lists the directories under `robot/stacks`). Deploys never
  reset the selection; it is operational state, written only on the first deploy
  (`robotont_default_stack: driver`).
- **Deploying** is `playbooks/deploy.yml` (task "2. Deploy"): copy `robot/` to `/srv/robotont`,
  write the env file, `robotont-stack pull` (every image every stack references), then
  the unit. When an image of the active stack changed, the unit is restarted and compose
  recreates that container. Without registry access the `robotont-ros` image is built on the
  robot as a fallback (15 to 40 minutes).
- **Restarts.** Containers use `restart: unless-stopped`, so a crashing driver is back in seconds
  and other containers (student shells) are untouched. systemd restarts the compose process itself.
  `journalctl -u robotont -f` shows every container's output; the daemon logs to journald too.
- **Devices.** Hardware containers bind-mount `/dev` read-only and get narrow `device_cgroup_rules`
  (ttyACM, ttyUSB, input, USB bus, video4linux). The host udev symlinks are therefore visible and a
  replugged mainboard is picked up without a container restart. No `privileged`.
- **Networking.** `network_mode: host` on every ROS container: DDS discovery with laptops works as
  before, and `ROS_DOMAIN_ID` comes from the env file. Transport is UDP only
  (`FASTDDS_BUILTIN_TRANSPORTS=UDPv4` in every container): Fast DDS shared memory does not work
  between the containers' root and the host's peko even with `ipc: host` (discovery succeeds, data
  never arrives; found on robotont-123, test log). `ipc: host` stays for anything else that needs
  `/dev/shm`.
- **Device declarations.** Each service labels the hardware it opens (`robotont.devices`, vocabulary
  `mainboard lidar gamepad realsense camera`). `robotont-stack check` refuses two claims on an
  exclusive device; `robotont-metrics` turns claims into metrics.

## Files

| Repository path | On the robot | Purpose |
|---|---|---|
| `robot/stacks/_common/services.yaml` | `/srv/robotont/stacks/_common/` | shared service definitions (`ros-app`, `hardware`, `driver`, `student`, `student-hw`) |
| `robot/stacks/<name>/compose.yaml` or `run.sh` | `/srv/robotont/stacks/<name>/` | one stack each; see [notes/stacks.md](../notes/stacks.md) |
| `robot/images/compose.build.yaml`, `robotont-ros/Dockerfile` | `/srv/robotont/images/` | image definitions: built by CI, on the robot only as fallback |
| `robot/releases/<release>.repos` | `/srv/robotont/releases/` | pinned sources the image is built from |
| `robot/bin/robotont-stack`, `robotont-metrics`, `robotont-status` | `/usr/local/bin/` | switch, run and pull; metrics and status |
| `.github/workflows/images.yml` | | builds `robotont-ros` per release on native runners and pushes to GHCR |
| `roles/robotont_host` | hostname, `/etc/udev/rules.d/99-robotont.rules`, groups, NetworkManager profiles | what robotont-setup did on the host besides ROS; part of "1. Setup Ubuntu" |
| `roles/docker` | | Docker Engine and Compose plugin from Docker's apt repository, `daemon.json` (journald logging, live-restore, metrics on 127.0.0.1:9323), `peko` in group `docker`; part of "1. Setup Ubuntu" |
| `roles/robotont_stacks` | `/srv/robotont`, `/etc/robotont/`, `/etc/systemd/system/robotont.service`, `/etc/sudoers.d/robotont-stack`, metrics timer | the runtime itself, including the image pull |
| `playbooks/deploy.yml` | | Semaphore "2. Deploy" (Robot number) |
| `playbooks/switch_stack.yml` | | Semaphore "3. Switch stack" (Robot number, Stack) |
| `playbooks/status.yml` | | read-only report: active stack, containers, declared devices |

## Images

| Image | From | Content |
|---|---|---|
| `ghcr.io/robotont/robotont-ros:<release>` | `ros:jazzy-ros-base` | two layers: the apt dependencies rosdep resolves for the release (skipping `rviz2`, `camera_ros`) plus `ros-jazzy-realsense2-camera`, `depthimage-to-laserscan`, `joy`, `teleop-twist-joy`, `demo-nodes-cpp`; then the release sources and `colcon build --merge-install` into `/opt/robotont/install`; entrypoint sources both overlays |
| `ghcr.io/robotont/robotont-student:<release>` | `robotont-ros` | Phase D3, see [robot/images/robotont-student/README.md](../robot/images/robotont-student/README.md) |

The tag is the release name (`robotont_release` in `group_vars`, `ROBOTONT_RELEASE` in the env
file): `2026.09` for NUC robots (amd64), `2026.09-lite` for Lite robots (arm64, and since
2026-12-01 also amd64 for the x86 test fleet: one multi-architecture tag). The workflow
builds each on a native runner (`ubuntu-24.04`, `ubuntu-24.04-arm`) on every push to `main` that
touches `robot/images/` or `robot/releases/`, with a registry build cache
(`robotont-ros:cache-<release>`). The dependency layer is derived from a package list the first
build stage writes with `rosdep --simulate`, so it is cached across releases while the
dependencies are unchanged; a release bump pushes and pulls only the small last layer.

Lite robots use `2026.09-lite.repos`, read back from the first provisioned Pi with `vcs export --exact`
(the `jazzy` heads of the Lite package list). The NUC release (`2026.09`) pins the `jazzy-devel`
heads from the robotont-setup package list, so container behaviour equals what the NUC robots ran
on the host, including the known bringup quirks (the driver opens the code default
`/dev/ttyACM0`; the RealSense path is on by default). Moving to the `jazzy` heads waits for the
upstream fixes listed in [05](05-implementation-plan.md) section 4.

A robot without registry access builds the image itself from the same files (`robotont-stack`
reports `missing`, the role builds). Such an image differs from the CI one only in build date.

## Runbook

**New robot**: "1. Setup Ubuntu" (address, number, type, camera), then "2. Deploy" (number). The
robot comes up in the `driver` stack. Command line:

```
ansible-playbook playbooks/setup_ubuntu.yml -K -e robot_address=robotont-123.local -e robotont_id=123 -e robot_type=3lite -e robotont_camera=false
ansible-playbook playbooks/deploy.yml -K -e robotont_id=123
```

**Switch** stacks, and back:

```
ansible-playbook playbooks/switch_stack.yml -K -e robotont_id=123 -e stack=test-talker
ansible-playbook playbooks/status.yml -K
ansible-playbook playbooks/switch_stack.yml -K -e robotont_id=123 -e stack=driver
```

On the robot itself (as peko): `robotont-stack switch driver`, `robotont-stack status`,
`journalctl -u robotont -f`.

**Add a stack**: copy `robot/stacks/demo-example` to `robot/stacks/<name>` (`[a-z0-9-]`,
up to 63 characters), edit the services (same image with another `command:`, or a new image added
to `compose.build.yaml` and the workflow), declare `robotont.devices`, write a `README.md`.
Validate locally, commit, run "2. Deploy" on the robot, then switch. `docker compose -f
server/compose.yaml up -d` refreshes the Stack dropdown in Semaphore.

```
docker compose -p robotont --env-file test/robotont.env -f robot/stacks/<name>/compose.yaml config
ROBOTONT_ROOT=robot ROBOTONT_ENV_FILE=test/robotont.env robot/bin/robotont-stack check <name>
```

**Run any image** without touching the repository: "4. Run image" (Robot number, Image, Name,
Command, Hardware access) generates `/srv/robotont/stacks/<name>/compose.yaml` on the robot
from `roles/robotont_stacks/templates/image-stack.compose.yaml.j2` (one service that
extends `ros-app` or `hardware`), pulls the image as peko and activates it. Deploy leaves such
directories alone and keeps pulling their images. Good for demos, a quick exporter, a test
build from a personal registry. Anything with volumes, several services or devices beyond the
shared definitions is a repository stack.

```
ansible-playbook playbooks/run_image.yml -K -e robotont_id=123 -e image=traefik/whoami:v1.11.0
ansible-playbook playbooks/run_image.yml -K -e robotont_id=123 -e image=ghcr.io/robotont/robotont-ros:2026.09-lite \
  -e stack=talker-image -e hardware=yes -e command='ros2 run demo_nodes_cpp talker'
```

**Change the release**: add `robot/releases/<new>.repos` (pinned SHAs, `vcs export --exact` from a
known-good stack), add the release to the workflow matrix, set `robotont_release` in
`group_vars`, push (CI builds), then "2. Deploy" on each robot: the pull brings the new layer and
the active stack is restarted on it.

**Adopted robots** (ROS installed on the host by the legacy setup): "1. Setup Ubuntu" and
"2. Deploy" work unchanged; the first deploy selects `driver`, and `host` remains available as a
stack for as long as the host ROS is there.

## Semaphore tasks

"2. Deploy" (Robot number), "3. Switch stack" (Robot number, Stack) and "4. Run image"
(Robot number, Image, Name, Command, Hardware access). All run on exactly one robot; there is no
fleet-wide switch. Command-line only: `-e robotont_rebuild=true`
forces a build on the robot (to test a Dockerfile change before pushing), `-e
robotont_pull_images=false` skips the pull on a robot without internet.

## Monitoring hooks

`robotont-metrics.timer` (15 s) writes `/var/lib/prometheus/node-exporter/robotont.prom`
(picked up by node_exporter in Milestone 3) and `/run/robotont/status.json` (shown by
`robotont-status`, also inside containers):

```
robotont_stack_info{stack,release} 1
robotont_info{release,firmware} 1
robotont_service_active 0|1
robotont_docker_available 0|1
robotont_container_info{stack,service,name,image,state,devices} 1
robotont_container_started_timestamp_seconds{stack,service,name}   (0 unless running)
robotont_container_state{stack,service,name,state} 1
robotont_container_up{stack,service,name,image} 0|1
robotont_container_restarts_total{stack,service,name}
robotont_container_device{stack,service,name,device} 1
robotont_device_present{device} 0|1
robotont_device_conflict{device} 0|1
robotont_deploy_timestamp_seconds            mtime of /etc/robotont/deployed, touched by every 2. Deploy
robotont_stack_since_timestamp_seconds   mtime of /etc/robotont/stack (last switch)
robotont_metrics_timestamp_seconds
```

Grafana can show per robot which stack runs and which devices are claimed or missing; alerts
later in PromQL (claimed but absent, exclusive device claimed twice, restart loops).

## Student environment (Phase D3, designed)

- Stack `student` = the driver container plus `robotont-student` with sshd on port 2222;
  `ssh -p 2222 peko@robotont-N` lands in the ROS environment with the stack. VS Code users add
  one Remote-SSH entry. Host port 22 stays for operators; `robotont-shell` (docker exec) is the fallback.
- The whole container home is a bind mount of `/home/peko/student`, so the work, shell history
  and the VS Code server survive stack switches and image updates. `apt` installs inside the
  container do not; anything a course needs goes into the image.
- Stack `student-hw` gives the student container the hardware instead of running the driver:
  students start the driver themselves. Exactly one of the two runs at a time.
- Limits (`cpus`, `mem_limit`, `pids_limit`, colcon parallel workers) keep a student build from
  starving the driver.

## What must be verified on hardware

- Mainboard replug: the driver in the container reconnects without a restart.
- Odometry and driving from the container (the board on robotont-123 sent no odometry on 2026-09-27).
- Gamepad hot-plug in the container (`joy` uses SDL2; `SDL_JOYSTICK_DISABLE_UDEV=1` may be needed).
- RealSense through `/dev/bus/usb` and video4linux cgroup rules (NUC robots).
- DDS discovery from a laptop with the containerised bringup.
- The whole path on a NUC robot: `roles/robotont_host` writes NetworkManager profiles there too,
  next to the netplan-rendered ones a legacy setup left; untested.

## Phases

- **D1** done 2026-09-27: runtime, `driver`, `test-talker`, `demo-example`, deploy and switch, verified on a Lite robot.
- **D2**: real demo stacks in daily use.
- **D3**: student image and stacks, `robotont-shell`, motd, `reset_student_env.yml`, student guide.
- **D4** files done 2026-09-27: GHCR workflow, pull-based deploy; first CI run pending a push.
- **D5** (optional): OLED bridge daemon after the firmware merge, or a second USB CDC interface in
  the firmware for the menu channel (cleaner; raise with Veiko).
- **D6** done 2026-09-27: robots are Docker-only ("1. Setup Ubuntu" covers the host side); the
  upstream host-ROS setup remains as "Setup ROS (legacy)".

## Test log

Procedure: [08-hardware-test-guide.md](08-hardware-test-guide.md), Part B.

| Date | Where | What | Result |
|---|---|---|---|
| 2026-09-23 | Mac | compose config of every preset, `robotont-preset check`, `robotont-metrics --print`, Ansible syntax checks | see the verification notes in the commit |
| 2026-09-27 | robotont-123 (Pi 5, Lite, no mainboard) | B1 `setup_docker.yml -e robotont_id=123` from the Mac | Docker 29 installed, `/opt/robotont` deployed, unit swapped, preset `host`, metrics timer running. Three defects found and fixed in the same session: (1) `presets/host/run.sh` used `set -u` and `/opt/ros/jazzy/setup.bash` references an unset variable, so the service restart-looped until the script was fixed (now `set -eo pipefail`); after the fix the host bringup runs through the new unit with the inventory's arguments (`camera:=false`); (2) the image build in the same run got "permission denied" on the Docker socket because the SSH session predated peko's docker group: the docker role now resets the connection and the build runs as the login user; (3) `robotont-metrics` reported `camera=yes` from `/dev/media*`, which the Pi's codec and ISP expose without a camera; detection now uses the CSI video nodes. Image build re-run: see next row |
| 2026-09-27 | robotont-123 | B1 re-run after the fixes | **green**: `ghcr.io/robotont/robotont-ros:2026.09-lite` built on the Pi in 14 min (rosdep and colcon of the Lite release); a further re-run is idempotent (`already present`, only the presets copy changes) |
| 2026-09-27 | robotont-123 | B2 "Switch preset" test-talker from Semaphore | container up in 10 s, `/chatter` discovered on the host, but **no data arrived**: Fast DDS shared memory between root (container) and peko (host) does not work even with `ipc: host` (inside the container the echo works; a UDP-only host subscriber receives). Fix: `FASTDDS_BUILTIN_TRANSPORTS=UDPv4` in every container. After redeploy and re-switch a plain `ros2 topic echo --once /chatter` on the host prints the message; `status.yml` green with `containers_running: 1/1`; metrics `robotont_container_state{service="talker",state="running"} 1` |
| 2026-09-27 | robotont-123 (no mainboard, no lidar) | B4 "Switch preset" driver | `robotont-driver` running from the built image: driver, teleop, laserscan_to_ranges and robot_state_publisher up, 17 `/rt123/...` topics on the host; the driver retries `/dev/ttyACM0` once per second and the rplidar node dies (no `/dev/lidar`), as on the host; metrics show the three claimed devices absent. Odometry and driving wait for the mainboard |
| 2026-09-27 | robotont-123 | B6 reboot, B7 rollback | after the reboot preset `driver` persisted, container up 24 s after login, `NRestarts=0`, 14 topics; "Switch preset" host from Semaphore: no containers, host bringup through `run.sh` running, 15 topics |
| 2026-09-27 | robotont-123, **fresh card**, mainboard and lidar fitted, user-driven from the Semaphore UI | "3. Setup Docker" (task 33) | first attempt red in the build step: the ISP path to `packages.ros.org` and `auth.docker.io` was down from the robot for a while (TCP timeouts from both interfaces, LAN clean); the runtime part had completed (new unit, preset host, camera respawn gone). Build step now retries three times. Second run **green** in 19 min including the image build |
| 2026-09-27 | robotont-123, fresh card | "4. Switch preset" driver (task 34) | **green**: `robotont-driver` from `robotont-ros:2026.09-lite` (4.5 GB), `/dev/robotont` and `/dev/lidar` visible inside, RPLidar identified, driver opens the mainboard; `status.yml` green with `containers_running: 1/1`; metrics show both devices present and the container running with 0 restarts; a `/rt123/scan` message reaches a host subscriber |
| 2026-09-27 | robotont-123 (lidar fitted, mainboard unplugged after the user's reboot) | Restructure to stacks under `/srv/robotont`, pull-based "2. Deploy", two-layer Dockerfile, CI workflow (files only), "1. Setup Ubuntu" with the new host role | **green** through Semaphore: 1. Setup Ubuntu (host role idempotent on a robot set up by the legacy path: only the profile files and `/etc/hosts` rewritten once; Docker already present); 2. Deploy migrated `/etc/robotont/preset` to `stack`, removed `/opt/robotont`, pull from GHCR denied as expected (no CI push yet) and the local image used; forced rebuild with the two-layer Dockerfile 12 min on the Pi: image 3.9 GB (was 4.5), release in two layers of 140 MB (sources) and 95 MB (install), dependency list of 14 packages from `rosdep --simulate`; 3. Switch stack driver runs the driver on the rebuilt image; second Deploy changes nothing but the files edited in between; `status.yml` green with `stack driver`, 1/1 containers. Defect found: an unquoted YAML condition in the host role (fixed) |
| 2026-11-04 | robotont-123, **fresh 24.04.5 card** (Imager: hostname, user, avahi via cloud-init), no mainboard, no lidar, cable straight into an Ubuntu 24.04 laptop (shared Ethernet, Docker Engine 29, Semaphore from `server/compose.yaml`) | "1. Setup Ubuntu" from Semaphore with the IP (tasks 1 to 4) | 1: red before SSH, the container could not reach the shared interface (notes/08 issue 9); 2: red at `Wait for the host to come back`, the lease moved `.238` to `.239` in the handover (issue 2); 3: red at the Docker install, dpkg lock held by `unattended-upgrade` (issue 8, `lock_timeout: 600` added); 4: **green**, `ok=30 changed=5`, Docker 29.9.3 and Compose 5.7.0, peko in `docker`, enrolment written from the container with `ansible_host: 10.42.0.239` |
| 2026-11-04 | robotont-123 | GHCR pull with a read-only PAT (`docker login ghcr.io` as peko, done by the user), then "2. Deploy" with `robotont_build_fallback=false` (task 5) | pull `ghcr.io/robotont/robotont-ros:2026.09-lite` 3.88 GB, id `e32b3baad4c0`, in a few minutes over the laptop's uplink; Deploy **green** `ok=26 changed=14`: `/srv/robotont`, `robotont.env`, stack `driver`, unit and metrics timer; `robotont-driver` running, driver node and rplidar retry on the missing devices as expected, `robotont.prom` written (`device_present{mainboard} 0`) |
| 2026-11-04 | robotont-123 | B2 "3. Switch stack" test-talker (task 6) | **green**: `robotont-talker` up in 24 s, `ros2 topic echo --once /chatter` inside the container prints `hello from robotont-123` |
| 2026-11-04 | robotont-123 (no mainboard, no lidar) | B4 "3. Switch stack" driver (task 7), B6 reboot (`sudo reboot` by the user) | B4 **green**: `robotont-driver` back in 34 s, `NRestarts=0`; B6 **green**: boot 18:15:20 UTC, `robotont.service` active at 18:15:41, driver container up, same lease `10.42.0.239`, `systemd-networkd` inactive (NetworkManager alone), `robotont-123.local` resolves from the laptop, `robotont_container_up ... 1`. Not tested today (no hardware): B3, B5, B7, B8, odometry, lidar |
| 2026-11-04 | bench network `10.42.0.0/24` (laptop `10.42.0.1`, robotont-123) | new task "0. Find robots" (`playbooks/find_robots.yml`), from a terminal and from Semaphore (task 9) | **green** both ways: probe 2 s, report `robotont-123  at  10.42.0.239` and the laptop under "SSH open but not a robot, or the fleet key was not accepted" (its unreachable line shows red in the log but the task succeeds). First Semaphore attempt found nothing: the bench firewall rule had been lost when the robot's reboot re-activated the laptop's shared profile (documented in semaphore-setup.md with a dispatcher script) |
| 2026-11-04 | robotont-123 (no mainboard, no lidar), from Semaphore via `bootstrap run` | new task "4. Run image" (tasks 11 to 17): `traefik/whoami:v1.11.0`; `prom/node-exporter:v1.9.1`; `ghcr.io/robotont/robotont-ros:2026.09-lite` as `talker-image` with Hardware yes and a `ros2 topic pub` command; name `driver`; image `nosuch/image:1`; "3. Switch stack" driver; "2. Deploy" re-run | **green**: each run about 30 s plus the pull, `/srv/robotont/stacks/<name>/compose.yaml` generated, `curl http://10.42.0.239/` prints `Hostname: robotont-123`, `:9100/metrics` serves `node_uname_info{nodename="robotont-123"}`, the private image pulled through peko's login, `/chatter` carries `run-image`, 5 device cgroup rules and `/dev` mounted with Hardware yes. Reserved name refused on the controller before any change; bad image fails at the pull with the pull output in the message, the generated directory is removed and the previous stack keeps running. Deploy re-run keeps the three generated stacks and pulls their images ("every stack image is present") |
| 2026-11-04 | robotont-123, scenario "robot from the ground up" (fresh card earlier today) | regression and renumbering, all from Semaphore: "1. Setup Ubuntu" re-run; Setup Ubuntu with Robot number 77, Deploy 77, Run image on 77; Setup Ubuntu 123, Deploy 123, Switch driver; `inventory/robots/robotont-77.yaml` deleted | **green**, 4 min in all. Re-run: 31 s, no handover, one change (`/etc/hosts`, rewritten by cloud-init at the last reboot: `roles/robotont_host` now sets `preserve_hostname: true` and `manage_etc_hosts: false`). Renumber: hostname `robotont-77`, `robotont.env` with `ROBOTONT_ID=77`, `ROS_DOMAIN_ID=77`, namespace `rt77`, `/rt77/battery_state` listed inside the driver container, whoami answered `Hostname: robotont-77`; `robotont-77.local` did not resolve right after the rename (avahi re-announces later; not re-checked). Back to 123 the same way |
| 2026-11-04 | robotont-123, scenario "existing robot added to the management": host ROS from Setup ROS (legacy) (see the notes/06 test log), hotspot and client Wi-Fi profiles, legacy unit in `/lib/systemd/system` | adoption from Semaphore, twice (before and after the patched legacy run): "1. Setup Ubuntu", "2. Deploy", "3. Switch stack" host, driver, "4. Run image" whoami, driver | **green** both times, about 3 min each. Setup Ubuntu: no handover, `changed=3` to `4` (cloud-init hostname file, hotspot and client profiles rewritten from `.env`, `/etc/hosts`); Deploy: the legacy unit under `/lib/systemd/system` removed, `driver` kept, `changed=1`; stack `host` runs the host bringup through `run.sh` (driver node from `~peko/ros2_ws`, serial errors from the missing mainboard); back to `driver`; whoami answers from the laptop; `driver` restored. The hotspot `robotont-123` is active on `wlan0` since the adoption (bench password in `.env`). Not tested: reboot survival of the adopted robot (needs a reboot by hand) |
| 2026-11-04 | robotont-123 and the laptop, N2 monitoring ([10](10-monitoring.md)) | "1. Setup Ubuntu" with the new `monitoring` role (task 40); `docker compose up -d` with Prometheus v3.15.1 and Grafana 13.2.5; targets from `scripts/prometheus_targets.py` | **green**: `prometheus-node-exporter` 1.7.0 installed and configured in one run (`changed=3`), `curl :9100/metrics` from the laptop gives 1758 `node_*` lines plus the `robotont_*` textfile; the bootstrap rendered `targets/robots.json` (`10.42.0.239:9100`, labels robot, robotont_id, generation); Prometheus target `up`; Grafana provisioned the datasource and the "Robotont fleet" dashboard (21 panels), which showed in the browser: 1 robot up, 3 alerts firing (`RobotontDeviceMissing` for mainboard, lidar, gamepad: the positive test on a bench without hardware), fleet table, per-robot CPU, memory, disk, temperature (`cpu-thermal` 47 °C), restarts, network. First render showed "Value" for stack and release and a wrong column order; fixed in the JSON (instant queries without table format; original field names in the organize transformation) |
| 2026-11-04 | laptop (no robot) | N4 static checks: `scripts/check.sh`, `.github/workflows/checks.yml`, `.yamllint`, `.ansible-lint`, `.gitattributes` | local run with ansible-core 2.21, ansible-lint 25, yamllint 1.38, shellcheck 0.11 (image): all 16 steps PASS after fixes. Findings fixed without behaviour change: 25 lines over 120 characters wrapped as folded scalars (the bringup-args template and the switch report message verified identical after folding), `become: true` added next to every `become_user`, two task names with Jinja moved to the end, the two `import_playbook` entries named, three intended word splits in `robotont-stack` marked for shellcheck; `command-instead-of-module` skipped with a reason (polling `systemctl is-active`, `git apply`). The enrolment file's header comment is now two lines (Setup Ubuntu will report it changed once per robot) |
| 2026-11-04 | robotont-123 and the laptop | dashboard rebuilt around the robot list ([10](10-monitoring.md)): recording rules `robotont_last_seen_timestamp_seconds` and `robotont_ready`, new metrics `robotont_deploy_timestamp_seconds` (marker touched by Deploy) and `robotont_stack_since_timestamp_seconds`; offline test by stopping `prometheus-node-exporter` on the robot for 2 min through Ansible | **green**: online row with last seen "a few seconds ago", ready "no" (no mainboard), stack since and deployed as relative times; while stopped: 0 online, 1 offline, the row `offline` with last seen frozen at the last scrape ("a minute ago"), the Offline robots list filled, ready 0; after start: online again within a scrape. Two renders fixed on the way: stray `robot N` columns in the offline state (excluded in the organize transformation) and the deploy time read from `robotont.env`, which only changes on a changed deploy (replaced by the marker) |
| 2026-11-05 | laptop and robotont-123 | "0. Find robots" with a Network dropdown: `scripts/host_networks.py` run by the compose service `host-networks` (host networking) writes `server/networks.json`, the bootstrap fills `@networks` from it plus the enrolled robots' /24s, "Other network" free text overrides | **green**: dropdown showed `enp0s31f6: 10.42.0.0/24` and `eth0: 192.168.42.0/24` (the Wi-Fi shares the second network and is deduplicated); dropdown value, free-text override and the terminal `-e network=` all list `robotont-123 at 10.42.0.239`. First override attempt scanned the dropdown's network: an extra var cannot be overridden by `set_fact`, so the playbook now scans `scan_network` computed from both fields |
| 2026-11-05 | laptop and robotont-123 (deployed under the old naming, with a generated `whoami` stack) | "workspace" renamed to "stack" everywhere except the ROS workspace: `robot/stacks/`, `robotont-stack`, `/etc/robotont/stack`, `/srv/robotont/stacks`, `ROBOTONT_STACK`, label `robotont.stack`, metrics `robotont_stack_info` and `robotont_stack_since_timestamp_seconds`, `roles/robotont_stacks`, `playbooks/switch_stack.yml`, template "3. Switch stack" (survey var `stack`, dropdown `@stacks`), dashboard and rules. Migration in the deploy role: state file and tree moved (`mv`, so generated stacks survive), old tool and sudoers file removed after the unit restart | **green**: `up -d` removed the template "3. Switch workspace" and created "3. Switch stack"; "2. Deploy" moved `/etc/robotont/workspace` and `/srv/robotont/workspaces` (the `whoami` and `talker-image` directories came along), installed `robotont-stack`, unit `ExecStart=robotont-stack run`, `driver` running; "3. Switch stack" test-talker, "4. Run image" whoami (answers from the laptop), back to `driver`; `robotont.prom` with the `stack` label, Prometheus `robotont_stack_info{stack="driver"}`, the dashboard JSON free of the old name. Decision by Leonid: "stack" is the Docker word for a set of containers started together and does not collide with a ROS workspace |
| 2026-11-05 | laptop and robotont-123 | dashboard simplified at Leonid's request: top only "Robots online", the robot list unchanged, "Alerts firing", and per robot Status, Uptime and "Containers (docker ps)": name, state (coloured), started, restarts, image, devices. New metrics `robotont_container_info{name,image,state,devices}` and `robotont_container_started_timestamp_seconds` (from `State.StartedAt`, 0 unless running); every container metric now carries the `name` label | **green**: "2. Deploy" installed the new `robotont-metrics`; "3. Switch stack" demo-example gave two rows (`robotont-demo`, `robotont-driver` with its devices) in the panel, Grafana loaded the provisioned file without a restart; back to `driver`. Caveat seen once: a metrics run during the unit restart reports `state="exited"` for 15 s, as `docker ps` would |
| 2026-11-30 | laptop only (no robot reachable: office network, bench cable out) | scan-driven jobs: "0. Scan" (networks from `server/state/networks.json` plus the /24 of every known robot, optional Network field), `scripts/robots.py` (enrolled plus discovered robots, dropdown entries `@robots` and `@robots_setup`, selection "new", "all", name), `bootstrap.py dropdowns` run by the jobs inside the Semaphore container, jobs 1 to 4 and the legacy job on a Robot dropdown, Setup Ubuntu deriving number (hostname), type (architecture, `group_by`) and camera (imx500 probe, enrolment file keeps its value), rediscovery by hostname after the handover reboot (headless role: reboot in a block with a rescue that sets `robotont_lost_address`; `verify.yml`), configuration cut to `ROBOT_PASSWORD` and the key path, lab Wi-Fi profile dropped (the Imager card has it), runtime state under `server/state/` | **green on the server side**: `up -d` filled both robot dropdowns and replaced "0. Find robots"; "0. Scan" on `172.18.0.1/32` found the laptop's sshd as "other", wrote the state, refreshed the dropdowns from inside the container; a fake `robotont-7` in the state file appeared as "new" in the dropdown through the API and "1. Setup Ubuntu" with `new` selected it (number 7) and stopped at SSH as expected; `new` and a unknown name with nothing scanned fail with "No robot matches". **Not tested yet**: the full Setup, Deploy, Switch and Run image on a robot, the rediscovery after the reboot, the camera probe. Files written by the jobs belong to uid 1001 until the next `up -d` chowns them back |
| 2026-11-30 | test fleet: Multipass VMs robotont-7, -8 (x86, Ubuntu Server 24.04 cloud image, cloud-init like an Imager card: hostname, peko with the one password and the key; `test/fleet/fleet.sh up 7 8`) on the laptop | the scan-driven chain from Semaphore: "0. Scan" (Network 10.97.0.0/24, the Multipass bridge), "1. Setup Ubuntu" with `new` and `robotont_type=3lite` (both VMs in parallel), "2. Deploy" `all` without pull or build (no amd64 Lite image), "3. Switch stack" `all` test-talker, "4. Run image" `all` whoami, "3. Switch stack" back | **green** on the VMs: both discovered as new; Setup did the netplan to NetworkManager handover, the reboot, hotspot, Docker 29, node_exporter, enrolment (`robotont_rpi`, camera no) and refreshed the dropdowns, `ok=59 changed=25` each; Deploy `ok=29`; Switch and Run image on both at once, whoami answered with each hostname from the laptop; Prometheus `up` 1 for both, `robotont_container_info` showing `robotont-talker` running. The bench robot robotont-123 (off) made every `all` job red with `unreachable=1`, as intended. Three environment problems on the way, none in the jobs: VirtualBox's `vboxdrv` module breaks KVM ("entry failed", `modprobe -r vboxdrv`), Multipass as a snap cannot read `/tmp` (the cloud-init file now goes under `server/state/`), and `archive.ubuntu.com` was unreachable from the office network (fleet option `FLEET_MIRROR`); the first-boot `apt-get update` of a fresh image also holds the lists lock for minutes, so Setup now waits for the apt locks before its first apt task |
| 2026-11-30 | test fleet: robotont-9 (Multipass VM) with a NetworkManager profile that gives it a new static address at the handover (what the lab router did with a new lease) | the address-change path: "0. Scan" after a first move (.46 to .200), then "1. Setup Ubuntu" on the robot with the handover forced again (renderer file removed) and the address moving to .201 | **green**: the scan reported "moved from 10.97.0.46 (inventory updated)"; Setup lost the robot at the handover wait (120 s), the rescue marked it, `rediscover.yml` probed 10.97.0.0/24, matched the hostname at .201 and continued there, the reboot ran at .201 (second rediscovery round idle), the robot was enrolled at .201, `rescued=1`. The earlier variant with the rescue only around the reboot failed at the handover wait: in the VM the old address disappears at once, in the lab it lingered until the reboot; both are covered now. A DHCP client-id change alone did not move the VM: Multipass's dnsmasq keeps the lease by MAC |
| 2026-11-30 | test fleet: robotont-7 and -8 (Multipass VMs) | ansible-gui (`server/gui`, port 3002): the same four actions on two ticked robots at once through the page's API, "2. Deploy" (pull and build off), "1. Setup Ubuntu" (re-run, `robotont_type=3lite`), "4. Run image" whoami, "3. Switch stack" test-talker; the page itself opened in the browser pane with the robot table (online, stack, last seen from Prometheus) and the live log of the running deploy | **green**: every run `success`, one playbook per run with both robots (`robot=robotont-7,robotont-8`, the playbooks now accept comma lists), whoami answered with each hostname, the log streamed in the page. One fix on the way: the page did not pass the robot password as `robot_password`, so Setup reported "no hotspot"; it now passes it like Semaphore's environment and the re-run says "Hotspot robotont-7 written" |
| 2026-11-30 | lifecycle matrix, phase 1: fresh robots robotont-20 and -21 (new Multipass VMs, stock mirror; `fleet.sh up 20 21`) through the fleet page's API, unattended | "0. Scan" (10.97.0.0/24), "1. Setup Ubuntu" on both at once (`robotont_type=3lite`), "2. Deploy" (pull and build off), "3. Switch stack" test-talker, "4. Run image" whoami, "3. Switch stack" back | **green**: both listed as new after the scan (next to 7, 8, 10, 11, 123); Setup `ok=61 changed=25` and `ok=59 changed=24`, 4 minutes for both together, hotspots written, enrolment files created; Deploy `changed=13` each (the driver stack cannot run on x86 without the image: "service: activating"); switch and whoami answered from both; Prometheus `up` 1 for 7, 8, 20, 21 within a scrape |
| 2026-11-30 | lifecycle matrix, phase 2, on robotont-20 and -21 through the fleet page's API, unattended | (B) already enrolled robot: Setup and Deploy again on 20; (E) offline robot: 20 stopped, scan, Deploy on 20 and 21, 20 started, Deploy on 20; (F) fully set-up robot rebooted: `multipass restart robotont-21` | **green**: (B) Setup `ok=49 changed=0`, no handover, no reboot, 20 s; Deploy `changed=0`, stack kept. (E) the scan listed 20 as "enrolled, not seen by this scan", the table showed it offline after the next scrape; the Deploy run ended `failed` with 20 `unreachable=1` while 21 completed `ok=24`, which is the intended reading of "all"; after the start, Deploy on 20 `success`. (F) after the reboot robotont.service active, the test-talker container up within 20 s, Prometheus `up` 1 again. Not counted: the forget step of this run hit a page service that had not reloaded its code ("not found"); repeated separately |
| 2026-11-30 | lifecycle matrix, phase 2 continued: forget and return, robotont-21, through the page's API | `POST /api/forget` (the "forget" link of the robot row), then "0. Scan", "1. Setup Ubuntu", "2. Deploy" on the robot | **green**: forget removed the enrolment file and the scan entry, re-rendered the Prometheus targets (4 robots) and refreshed Semaphore's dropdowns; the page listed 6 robots; the scan listed robotont-21 as new again (same hostname); Setup `changed=3` (enrolment file, targets, dropdowns), no handover or reboot; Deploy `changed=0`, the test-talker stack still active on the robot. The robot itself is never touched by forget |
| 2026-12-01 | fleet page after the design review, fresh fleet robotont-7 to -11 (new Multipass VMs) in the browser pane | the three fixes: scroll to the run after Scan (viewport 900x450), Run buttons with five new robots ticked and with robotont-123 added, "last seen" of the fresh VMs | **green**: the page lands on the Runs card with the live scan and its log; Deploy, Switch and Run image disabled with five new robots ticked, "Run on 1 of 6" once the enrolled robotont-123 is ticked too, Setup enabled throughout; "last seen" shows "scan 13:00" for the new robots instead of the previous "21 min ago" / "21 h ago" from the recording rule |
| 2026-12-01 | scratch VM robotont-30 through the fleet page's API | the two simplifications: "2. Deploy" with internet access off (`robotont_internet=false`, one switch for pull and build), "4. Run image" whoami without a hardware input (devices always) | **green**: Setup `ok=61 changed=25`; Deploy `changed=13` in 20 s, no pull, no build, `docker images` empty afterwards; Run image `changed=4`, container up with `/dev` mounted and the device cgroup rules (166, 188, 13, 189, 81), whoami answered; VM deleted after |
| 2026-12-01 | Semaphore parity on scratch VMs robotont-31 (set up) and -32 (scanned only), through `bootstrap run` | one robot list for every job from the dynamic inventory `inventory/scanned.py`; Setup with `robotont_type=3lite` (Pi); Deploy on the scanned-only robot, on the set-up robot (internet off), on "all robots"; every job re-run; Switch and Run image on the scanned-only robot | **green**: the scan put 31 and 32 into the dropdown; Setup `ok=61 changed=25`, re-run `ok=49 changed=0`; Deploy 31 `changed=13`, re-run `changed=0`; Deploy on 32 stops at the first task with "not set up yet: run 1. Setup Ubuntu first" (after a fix: `robotont_generation` has a role default, so the check is the group `robotont_scanned`); "all robots" deployed 31, listed 7 to 11 and 32 as skipped, and reported the offline robotont-123 unreachable (run failed, as intended); Switch test-talker `changed=2`, again `changed=0`; Run image whoami, again `changed=0` on the robot (the compose file no longer carries a timestamp, the service restarts only on a change); Switch and Run image on 32 stop with the same message |
| 2026-12-01 | scan as the inventory, on scratch VMs robotont-31 and -32 through `bootstrap run` | Setup on both by the Robots field (`31 32`, type Pi); Deploy by range `31-32` (internet off); Deploy "all robots" with five scanned-only VMs in the list; Deploy with an unknown number `99`; Deploy on a named scanned-only robot; Setup again without a type; Switch by list `31,32`; Run image twice; then robotont-32 stopped, scan again, Deploy "all" | **green**: the field and the range selected the right robots (`ok=65 changed=25` each on Setup, `changed=13` each on Deploy); "all" deployed 31 and 32 with `changed=0` and listed 7 to 11 as skipped (each `ok=3`, left after the facts check); `99` stopped at once with "Not in the last scan: robotont-99"; the named robotont-7 stopped with "not set up yet: run 1. Setup Ubuntu first"; Setup again `ok=54 changed=0`, the type taken from `/etc/robotont/facts.json`; Switch `changed=2` each; Run image again `changed=0`; after the scan without 32 the job list had neither 32 nor the offline robotont-123, Deploy "all" ran on 31 only, and the Prometheus targets still listed 31, 32 and 123 |
| 2026-12-01 | secrets and cruft cut, server restarted with `up -d --remove-orphans` | the legacy "Setup ROS" job with the submodules under `external/`, `patches/` and `apply_patches.sh`; the deprecated page `server/gui` and its compose service; `wifi_pass` as a second name of the robot password; optional `ADMIN_PASSWORD` for Semaphore and Grafana | **green**: the bootstrap removed the template "Setup ROS (legacy)" ("not in templates.json"), the environment carries `robot_password` only, the five jobs are updated, the page container is gone; `scripts/check.sh` passes without the submodules (syntax of every playbook, inventory script, compose config) |
| 2026-12-01 | Leonid's "2. Deploy" on all five test VMs hung 20 minutes at "Look for /etc/robotont/facts.json" | two earlier Deploys with internet access on (image still private then) had started the build fallback on the VMs; stopping the Semaphore task does not stop a build on the robot; the 1 GB VMs thrashed until unreachable; the next job hung on SSH with no timeout | **fixed**: all five VMs force-restarted, build caches cleared. Guards added: the build fallback refuses a robot with less than 2 GB (tested: `robotont_rebuild=true` on a VM stops with "955 MB of memory, too little"), `ansible.cfg` has `timeout = 30` and `task_timeout = 3600`, and select.yml gives the first contact 60 s (tested on a suspended VM: "Timed out after 60 second(s)" instead of a hang). After the GHCR package went public, Deploy on a VM reports "no matching manifest for linux/amd64" for the lite tag instead of "unauthorized": the lite image is arm64 only, as intended; `docker manifest inspect` without a login lists arm64 for 2026.09-lite and amd64 for 2026.09 |
