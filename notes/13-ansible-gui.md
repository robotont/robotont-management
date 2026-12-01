# ansible-gui: the fleet page

2026-11-30. After the Rundeck trial (notes/12) Leonid asked for a tool of our own that keeps only
what we use. `server/gui/` is it: `app.py` (standard library, about 250 lines) and `index.html`
(one page, vanilla JavaScript). It runs as the compose service `gui` in the Semaphore image, so
it has the same Ansible as Semaphore; port 3002; root inside like the bootstrap, for the 0600 key.

## What it does

- `GET /api/robots`: `scripts/robots.py select setup all` (enrolled plus discovered) joined with
  Prometheus (`up`, `robotont_stack_info`, `robotont_last_seen_timestamp_seconds`) when
  Prometheus answers. `GET /api/stacks`: the stack directories.
- `POST /api/run {job, robots, options, password_override}`: one `ansible-playbook` on the
  repository's playbook with `-e` as JSON: `robot` is the ticked names joined by commas (the
  playbooks accept "all", one name or a comma list since today), the options are whitelisted per
  job (`JOBS` in app.py). The become password comes from `ROBOT_PASSWORD` written to a 0600 file
  at start; an override is a temporary file for that run, deleted afterwards.
- Runs live under `server/state/gui-runs/<id>.json` and `.log` (last 50). The page polls the
  log every second while a run is running, and the robot table every 30 s. `POST
  /api/runs/<id>/stop` terminates a run.
- After a run, files the service wrote into the repository (enrolment files, state) are given
  back to the repository's owner.

## The page's vocabulary (CI/CD conventions, Leonid's request of 2026-11-30)

Live state is animated, static state has a time. A running run shows a spinner badge, the
header counts running runs, the Scan button becomes "scanning"; a finished run shows passed or
failed with "finished hh:mm:ss · duration"; the robot table says "scan results from <time>",
online with a pulsing dot (Prometheus is live), offline with a still one, "last seen" as
relative time. Every job row has a Run button (disabled until a robot is ticked, or while that
job runs) and its last run's badge, which opens the log. Timestamps are ISO 8601 with offset.

## Not included, on purpose

Users and logins (bind to localhost, or `SEMAPHORE_BIND`), projects, key stores, schedules,
inventories, environments. Semaphore keeps running next to it for the same jobs; one of the two
can go later.

## Verified

See the notes/07 test log of 2026-11-30: Deploy, Setup, Run image and Switch on robotont-7 and
robotont-8 together through the page's API, the live log in the browser pane.
