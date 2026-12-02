# 07. Stacks (Docker on the robots)

## Why

What runs on a robot is a *stack*: the plain driver, a demo for a presentation
(`university-celebration-day-demo-2026`), a development setup (`leonid-development-camera`), a
student environment. Stacks are switched from Semaphore without reinstalling anything, and a
robot needs no ROS on the host: everything ROS lives in images that CI builds and the robots
pull. Several containers may hold several pieces of hardware, and monitoring shows which. The
firmware's OLED menu for selecting containers (branch `v3.0-devel-jyrgen`, not merged) proves the
intent; the switch itself is done from Semaphore.

Decisions taken with the user: students enter through sshd in the student container on port
2222, the study-room default is `student`; the term is *stack*; robots are Docker-only; the
docker files live under `/srv/robotont`; images are built by GitHub Actions and pulled from
GHCR (public).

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
  never arrives; found on the bench robot). `ipc: host` stays for anything else that needs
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
file): `2026.09` for NUC robots (amd64), `2026.09-lite` for Lite robots (arm64, and amd64 for
the x86 test fleet: one multi-architecture tag). The workflow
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

## Student environment (designed, not built)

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
- Odometry and driving from the container (the bench board has not sent odometry so far).
- Gamepad hot-plug in the container (`joy` uses SDL2; `SDL_JOYSTICK_DISABLE_UDEV=1` may be needed).
- RealSense through `/dev/bus/usb` and video4linux cgroup rules (NUC robots).
- DDS discovery from a laptop with the containerised bringup.
- The whole path on a NUC robot: `roles/robotont_host` writes NetworkManager profiles there too,
  next to the netplan-rendered ones a legacy setup left; untested.
