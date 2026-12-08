# Robotont Management

Robotont Management sets up and runs a fleet of Robotont robots from one computer. You install
Ubuntu on a robot once. After that, you set the robot up, give it its software, choose what it
runs, and watch its state from a web page. No manual work on the robot is needed.

It is built for the Robotont 3 (Intel NUC) and the Robotont 3 Lite (Raspberry Pi 5) of the
University of Tartu. It works from a Windows, macOS or Linux computer.

## What you can do

- Set up new robots in about five minutes, all at once: network, devices, Docker. The robot
  number comes from the hostname on the card; nothing to type.
- Deploy the robot software as Docker images, built automatically by GitHub.
- Switch what a robot runs: the standard driver, a demo, a test, or any container image you name.
- See every robot on one dashboard: online or not, last seen, what it runs, its devices, its health.
- Bring an older robot, set up by hand or by the old scripts, under the same management.

## How it works

<img src=".images/architecture.png" width="1000" title="Architecture">

1. **Robotont.** Each robot runs Ubuntu Server and Docker. The robot software runs in
   containers. In this project, a *stack* is a set of containers that run together, for
   example the driver alone, or the driver plus a demo. Exactly one stack is active on a
   robot at a time. The images come from the GitHub Container Registry; the robot never builds
   them. Two small exporters report the state of the robot every 15 seconds.
2. **Management host.** Any computer on the same network as the robots. It runs three services
   in Docker: Semaphore, the web page with the jobs you run against a robot; Prometheus, which
   collects the state of every robot; and Grafana, the dashboard. All three start with one
   command and configure themselves.
3. **Repository.** The Ansible playbooks behind the jobs, the stack definitions and the image
   recipes. The list of robots is the result of the last "0. Scan": the robots that answered on
   the network, with their current addresses. Each robot keeps its own type and camera flag in a
   small file written by "1. Setup Ubuntu". The dashboard keeps every robot ever set up.

## Prerequisites

The management computer needs Docker with Compose and git. Nothing else: Ansible runs inside a
container. Pick your platform.

### Linux (Ubuntu 24.04)

```
sudo apt update
sudo apt install -y git docker.io docker-compose-v2 avahi-daemon libnss-mdns
sudo usermod -aG docker $USER
```

Log out and in again, then check:

```
docker compose version
```

`avahi-daemon` and `libnss-mdns` are optional: they let your computer resolve the robots' names
(`robotont-N.local`) for your own `ssh`. The jobs work with addresses and do not need them.

### macOS

1. Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and start it.
2. Install git: open Terminal and run `git --version`; macOS offers to install the command line tools.
3. Check in Terminal:

```
docker compose version
```

Robot names resolve on macOS without extra software.

### Windows 10 or 11

1. Open PowerShell as administrator and run `wsl --install`. Restart the computer and create the
   Linux user when the Ubuntu window asks for it.
2. Install Docker Desktop from https://www.docker.com/products/docker-desktop/. In its settings,
   under Resources, WSL integration, enable the Ubuntu distribution.
3. Open the Ubuntu terminal (search for "Ubuntu" in the Start menu) and run:

```
sudo apt update
sudo apt install -y git
docker compose version
```

Work inside the Ubuntu terminal from now on, including the `git clone` below, and keep the
repository in the Linux home directory, not under `/mnt/c`. Robot names resolve on Windows
without extra software.

### Manual steps

These are the only steps done by hand. Everything after them is a job in Semaphore.

- **Prepare the SD card** with Raspberry Pi Imager:
  - operating system: Ubuntu Server 24.04 LTS (64-bit);
  - hostname: `robotont-N`, where N is the robot number (1 to 254);
  - user: `peko`, with the password you choose (`peko:<password>`);
  - SSH: enabled, with public key authentication and your public key;
  - Wi-Fi: the lab network, if there is one.
- **Boot the robot on the lab network.** It needs no internet for that; the jobs need internet
  on the robot later, for the packages and the images.
- **Write the secrets file** `server/.env` on the management computer: the `peko` password
  (one line), and the path to your private SSH key if it is not `~/.ssh/id_ed25519`. The same
  password protects each robot's own hotspot, so use 8 characters or more. The file is never
  committed.
- **Log the robot in to the image registry**, as long as the image package on GitHub is private:
  `ssh peko@<address> docker login ghcr.io`, with a read-only token. Once per robot, after
  "1. Setup Ubuntu".
- **Use a shared network.** The lab Wi-Fi or a router with DHCP is the normal case. A cable from
  the robot into your computer works on a bench if you enable connection sharing on the computer.
  A phone hotspot does not work: it isolates its clients from each other.

Semaphore and Grafana open with `admin` / `admin`. They are reachable only from the management
computer unless you set `SEMAPHORE_BIND=0.0.0.0` in `server/.env`. The `peko` password is the
only secret, and only the maintainer needs it.

## Start

```
git clone https://github.com/robotont/robotont-management.git
cd robotont-management
cp server/.env.example server/.env        # put the peko password in
docker compose -f server/compose.yaml up -d
```

Open http://localhost:3000 for the jobs and http://localhost:3001 for the dashboard. Run the
same `up -d` command again after you change `server/.env` or add a stack.

## Add a robot

1. Write the card as described above, put it into the robot, and boot it on the lab network.
2. Run "0. Scan". It lists every robot that answers with its address. From now on every job
   offers the robot in its dropdown. Reload the Semaphore page after a scan.
3. Run "1. Setup Ubuntu" on the robot, with its type. The job takes about five minutes, runs on
   all chosen robots at the same time, and reboots each once.
4. Run "2. Deploy" and choose "all robots". The robots pull their images and start the `driver`
   stack. On a slow connection the pull takes a few minutes; the image is about 4 GB.

The robots now appear on the dashboard and stay there, online or offline, until you remove them.

## Jobs

Every job takes the robots from the same dropdown: "all robots" or one robot of the last scan.
For several robots, type their numbers into the "Robots" field: `7 8 51`, a range `7-11`, or
both; the field wins over the dropdown. A robot that did not answer the last scan is not
offered: scan again when it is back. A job on a robot that has not been set up stops at once
with "run 1. Setup Ubuntu first"; "all robots" covers the robots that are set up and skips the
rest. A job runs again safely: when nothing differs, it reports no change.

### 0. Scan

Finds the robots. It probes the networks of your computer and of the known robots for SSH
hosts, asks each for its hostname, and lists every `robotont-N` with its address. A robot that
changed its address is updated in the list of robots. Nothing changes on the robots.

| Input | Meaning | Example |
|---|---|---|
| Network (optional) | Scan only this network, written as CIDR (at most /22); empty scans every network of your computer and of the known robots | `192.168.1.0/24` |

### 1. Setup Ubuntu

Prepares the operating system of the selected robots and puts them on the dashboard. The job
takes about five minutes and reboots each robot once. The robot number is the N of the
hostname, the camera is detected, the password comes from `server/.env`.

| Input | Meaning | Example |
|---|---|---|
| Robot | All robots, or one robot from the last scan | `robotont-51` |
| Robots (optional) | Several robots by number; wins over the dropdown | `7 8 51`, `7-11` |
| Type | `auto-detect` keeps the type of a robot set up before and reads a new robot's hardware; or choose Pi (Raspberry Pi 5, Robotont 3 Lite) or NUC (Intel NUC, Robotont 3) | `auto-detect` |
| Camera | `auto-detect` keeps the flag of a robot set up before and probes a new Lite robot for the IMX500; `yes` or `no` overrides | `auto-detect` |

### 2. Deploy

Installs or updates the robot software: the stacks, the tools and the robot service. On the
first deploy the robot pulls its images (about 4 GB) and starts the `driver` stack.

| Input | Meaning | Example |
|---|---|---|
| Robot | All robots that are set up, or one robot | `all robots` |
| Robots (optional) | Several robots by number; wins over the dropdown | `7 8 51`, `7-11` |
| Release | The robot image to deploy, one of the files under `robot/releases/`; `as deployed` keeps what the robot has | `as deployed` |
| Internet access | `no` for a robot that cannot reach GitHub: nothing is pulled or built, the images already on the robot are used | `yes` |

### 3. Switch stack

Stops the active stack and starts another one. The change survives a reboot.

| Input | Meaning | Example |
|---|---|---|
| Robot | All robots, or one | `robotont-51` |
| Robots (optional) | Several robots by number; wins over the dropdown | `7 8 51`, `7-11` |
| Stack | A stack from the repository; `host` runs the ROS installed on the robot itself (old robots) | `driver`, `demo-example` |

The stack `shell` starts nothing: it is the robot image with an empty workspace to work in, for a
demo or an experiment on the go. Connect from a laptop with `ssh -p 2222 peko@robotont-N.local`
and the robot password, or on the robot with `docker exec -it robotont-shell bash`. The workspace
is `/home/peko/ros2_ws`, the stack files are next to it under `/home/peko/stacks`, and
the home survives restarts and stack switches. The job prints the compose file of the stack it
activates.

### 4. Run image

Runs any container image as a stack with the standard settings: host network, the ROS
environment, and access to the mainboard, lidar and gamepad. Use it for experiments and
quick demos. A stack that needs more, such as several containers or volumes, belongs in the
repository under `robot/stacks/`.

| Input | Meaning | Example |
|---|---|---|
| Robot | All robots, or one | `robotont-51` |
| Robots (optional) | Several robots by number; wins over the dropdown | `7 8 51`, `7-11` |
| Image | The image to run | `traefik/whoami:v1.11.0`, `ghcr.io/org/app:tag` |
| Name | The stack name (lowercase letters, digits, hyphens); empty takes it from the image | `whoami` |
| Command | The command the container runs; empty keeps the image's own | `ros2 run demo_nodes_cpp talker` |

The job prints the compose file it wrote, so what runs is never a guess; the file stays on the
robot under `/srv/robotont/stacks/<name>/`.

### Without a job

- **Remove a robot from the dashboard**: `python3 scripts/prometheus_targets.py remove robotont-N`
  on the management host. The jobs stop offering a robot by themselves when a scan does not
  find it; the robot itself is never touched, and the next scan that finds it lists it again.
- **Change the type** of a robot: run "1. Setup Ubuntu" again with the other type.
- **Bring in an old robot** with ROS installed on it: its hostname must be `robotont-N`; then
  "0. Scan", "1. Setup Ubuntu", "2. Deploy". Its ROS stays usable as the stack `host`.
- **Change the camera flag** of a robot: run "1. Setup Ubuntu" with Camera `yes` or `no`,
  then "2. Deploy".

## The VPN

Robots and laptops on different networks reach each other through the fleet VPN: a Headscale
server at `vpn.robotont.eu` (the `robotont-cloud` repository) and the Tailscale client on each
device. No job does this yet; the steps are done by hand.

On the server, as `robotont` (`ssh robotont@robotont.eu`; your ssh key must be added in the
DigitalOcean account first):

1. See the users: `headscale users list`. User 1 is `robotont`, for every device of the fleet.
2. Make a key for the fleet, usable many times, valid 90 days:
   `headscale preauthkeys create --user 1 --reusable --expiration 90d`
3. Or a key for yourself, usable once, valid one hour: `headscale preauthkeys create --user 2 --expiration 1h`.
   The expiration is the key's, not the connection's: a joined device stays joined.

On the robot, as `peko`:

1. Install the client: `curl -fsSL https://tailscale.com/install.sh | sh`
2. Join: `sudo tailscale up --login-server https://vpn.robotont.eu --authkey <key>`
3. Check: `tailscale status`. Devices reach each other by name, `ping robotont-7`.

Keeping order, on the server: `headscale nodes list` shows the devices and
`headscale nodes delete -i <id>` removes one; `headscale preauthkeys list` shows the keys and
`headscale preauthkeys expire --id <id>` turns one off.

## The dashboard

Grafana shows how many robots are online, a list of every robot with its state, and for each
robot its status, uptime, containers like `docker ps`, and graphs of CPU, memory, temperature
and disk. Four alerts are shown on the page, not sent anywhere: robot down, service not active,
a device claimed but not present, and a device claimed twice.

## Writing a stack

A stack is a directory under `robot/stacks/` with a `compose.yaml`. Copy `demo-example`,
rename the directory (lowercase letters, digits and hyphens), replace the extra service, and say
in a label which devices the service opens. A service that names no image runs the robot image
of the deployed release. Run "2. Deploy" on a robot, then "3. Switch stack". The dropdown in
Semaphore lists the directories after the next `up -d`.

A release is a file under `robot/releases/`: the git commits of the ROS packages and, in its
first lines, the base image. To make one, copy a file, change the commits or the base image,
and push: GitHub builds the image for both Intel and ARM in a few minutes, and "2. Deploy"
offers the new release in its dropdown after the next `up -d`.

A package from another repository runs as a container image that its own repository
publishes. `robot/images/README.md` is the guide for its maintainer: four files to add, then
"4. Run image" with the image name.

The robot image also runs on a laptop, for development without a robot: it is public and built
for both Intel and ARM machines.

```
docker run --rm -it ghcr.io/robotont/robotont-ros:2026.09-lite
```

## When something does not work

| Symptom | Likely cause |
|---|---|
| "0. Scan" does not list a robot | The robot is off, on another network, or the public key on its card is not yours. Check `ssh peko@<address>` from your computer. On macOS and Windows the scan cannot see your computer's networks: type the network in the Network field. |
| A job says "unreachable" | The robot is off, or its address changed. Run "0. Scan": it updates the address. On a Linux bench with a shared connection, also check the firewall of the shared connection. |
| "1. Setup Ubuntu" fails at the Docker install | A fresh robot is still installing its own updates. Wait a few minutes and run the job again. |
| "2. Deploy" fails at the pull | The robot has no internet, or the image package is private and the robot is not logged in. |
| The dashboard shows a robot offline | The robot is off or unreachable. The "last seen" column tells you since when. |
| A device shows as missing | The cable or the power of the mainboard or lidar. Plug it back in; the robot picks it up without a restart. |

## Repository layout

```
playbooks/        the jobs: scan, setup_ubuntu, deploy, switch_stack, run_image
roles/            what the jobs do on a robot
inventory/        the list of robots and their defaults
robot/            what is deployed to a robot: stacks, image recipes, release files, tools
server/           Docker Compose for Semaphore, Prometheus and Grafana
scripts/          helpers, including check.sh, the static checks that also run in CI
notes/            working notes of the project, not needed to use it
```