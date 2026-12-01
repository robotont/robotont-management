# Monitoring: node_exporter, Prometheus, Grafana

Milestone 3 of [05](05-implementation-plan.md), implemented 2026-11-04. Every robot runs
node_exporter; the Prometheus and Grafana next to Semaphore in `server/compose.yaml` scrape the
set-up robots and show one dashboard. Nothing is sent anywhere: alerts are visible, not
delivered (later step). `playbooks/status.yml` stays the command-line report.

## What runs where

| Where | What | Installed by |
|---|---|---|
| robot | `prometheus-node-exporter` (Ubuntu package, `:9100`, all interfaces; the firewall is off for DDS anyway) with the textfile collector on `/var/lib/prometheus/node-exporter` | `roles/monitoring`, part of "1. Setup Ubuntu" (re-run it on robots set up before 2026-11-04) |
| robot | `robotont-metrics.timer` writes `robotont.prom` (stack, release, service, containers, devices) every 15 s into that directory | "2. Deploy" ([07](07-container-runtime.md), Monitoring hooks) |
| server | Prometheus `prom/prometheus:v3.15.1`, port `9090`, 30 days retention, config `server/prometheus/prometheus.yml`, rules `server/prometheus/rules.yml` | `docker compose -f server/compose.yaml up -d` |
| server | Grafana `grafana/grafana:13.2.5`, port `3001`, `admin` / `admin`, anonymous viewers allowed; datasource and dashboard provisioned from `server/grafana/` | same |

All three servers bind to `SEMAPHORE_BIND` (`127.0.0.1` by default; `0.0.0.0` in `server/.env`
to serve the lab network).

## The robots Prometheus scrapes: every robot ever set up

`server/prometheus/targets/robots.json` (gitignored, Prometheus `file_sd_configs`, labels
`robot`, `robotont_id`, `generation`) is a record of its own, kept by
`scripts/prometheus_targets.py`, not derived from the inventory (decided 2026-12-01: the
inventory is the last scan and may lose a robot that is off; the dashboard must keep showing it
as offline). "1. Setup Ubuntu" adds the robot (`add NAME ADDRESS GENERATION`), "0. Scan"
updates the address of a robot that moved, `remove NAME` drops it, the bootstrap only makes sure
the file exists. Prometheus re-reads the file within 30 s. So:

- a new robot is scraped a minute after its setup, no restart needed;
- a robot that disappears from the scans stays on the dashboard, offline, until
  `python3 scripts/prometheus_targets.py remove robotont-N` (or `fleet.sh down` for a VM);
- the address is the scan address, an IP: on a Linux host the container cannot resolve `.local`.

## The dashboard "Robotont fleet"

`server/grafana/dashboards/robotont-fleet.json`, the Grafana home page. Built for the operator's
questions, in this order:

- **Top**: robots online.
- **Robots**: one row per robot ever set up, online or not: state, **last seen** (relative time,
  kept while the robot is offline), **ready** (reachable, service active, mainboard present),
  stack and release, since when the stack is selected, when it was last deployed, service,
  mainboard, lidar and gamepad present, container restarts, CPU temperature, root disk, uptime,
  address. Offline rows show only state, last seen and address.
- **Alerts firing**.
- **One block per robot** (variable `Robot`, all by default): status, uptime, and the
  container list in the style of `docker ps`: name, state, started, restarts, image, devices.
  Built from `robotont_container_info` (labels name, image, state, devices),
  `robotont_container_started_timestamp_seconds` and `robotont_container_restarts_total`,
  joined on the container name; below it four graphs: CPU, memory, temperature, root disk.

Simplified on 2026-11-05 at Leonid's request (before: six counters, an offline list, and per
robot 15 stats and 6 graphs).

Where the values come from: `up` (Prometheus), `node_*` (node_exporter), `robotont_*` written by
`robotont-metrics` on the robot ([07](07-container-runtime.md), Monitoring hooks: now including
`robotont_deploy_timestamp_seconds` and `robotont_stack_since_timestamp_seconds`, the
modification times of a marker touched by every Deploy and of the stack state file), and two recording rules in
`server/prometheus/rules.yml`: `robotont_last_seen_timestamp_seconds` (the last successful
scrape, re-emitted while the robot is down, so it survives an outage of the robot but not an
outage of Prometheus longer than 5 minutes) and `robotont_ready`.

Not available yet, because nothing exports it: battery voltage and odometry (ROS topics of the
driver), the firmware version (the `firmware` label is empty until `/etc/robotont/firmware-version`
is written). A small exporter inside the driver stack would be the way to add them.

Edit the dashboard in Grafana as admin, then export the JSON back into the repository
(provisioned dashboards are not saved from the UI).

## Alerts (`server/prometheus/rules.yml`)

| Alert | Fires when | Severity |
|---|---|---|
| `RobotDown` | `up{job="robots"} == 0` for 2 min (off, no network, node_exporter stopped) | warning |
| `RobotontServiceInactive` | `robotont_service_active == 0` for 2 min | warning |
| `RobotontDeviceMissing` | a container of the active stack claims a device (`robotont_container_device`) that is not enumerated (`robotont_device_present == 0`) for 1 min | info |
| `RobotontDeviceConflict` | two running containers claim an exclusive device | warning |

Seen in Prometheus (`/alerts`) and in the dashboard's alert table. Alertmanager and
notifications are a later step. On a bench robot without mainboard and lidar,
`RobotontDeviceMissing` fires for the `driver` stack, which is the intended signal.

## Checks

```
curl -s http://<robot>:9100/metrics | grep robotont_        # node_exporter and the textfile
curl -s http://localhost:9090/api/v1/targets | jq '.data.activeTargets[] | {robot: .labels.robot, health}'
curl -s http://localhost:9090/api/v1/alerts | jq '.data.alerts[] | {alertname: .labels.alertname, state}'
open http://localhost:3001                                   # the dashboard (anonymous viewer)
```

Bench note (Linux laptop with the robot on a shared Ethernet port): Prometheus scrapes from the
compose network, so the same firewall rule as for Semaphore applies ("Linux host" in
[semaphore-setup.md](semaphore-setup.md)); a target `down` with "connection refused" right after
a robot reboot is that rule, not the robot.

## Not done

Alert delivery (Alertmanager), Docker daemon metrics (`127.0.0.1:9323` on the robots, not
scraped), retention beyond 30 days or remote storage, Grafana users beyond admin and anonymous
viewer, verification on a NUC (same role, different temperature sensor names: the table shows
`node_thermal_zone_temp` and falls back to `node_hwmon_temp_celsius`).
