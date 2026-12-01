# ansible-gui: the fleet page

**Deprecated and deleted on 2026-12-01.** Leonid decided to support Semaphore only: the jobs got
the same features there (one robot list from the scan, Setup with a type select, Deploy with the
internet switch, Run image without options, a "Robots" field for several robots by number) and
`server/gui/` with its compose service was removed the same day. This note stays as the record
of what was tried. Semaphore's one gap, ticking robots in a list, is covered by the numbers field.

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

## Design review of 2026-12-01

Reviewed against CI/CD conventions on the fresh test fleet. Three defects fixed the same day:

- After Scan or Run the page scrolls to the Runs card, so the live run and its log are in view
  (they were below the fold; the only visible feedback was the button's spinner). The log pane
  has a minimum height, so the scroll has room and the layout does not jump when the log fills.
- Run knows which ticked robots a job can use. Deploy, Switch stack and Run image need an
  enrolled robot (`needs: "enrolled"` in `JOBS`); the button reads "Run on 2 of 5" when some of
  the ticked robots are new, is disabled with the reason when none qualifies, and the run gets
  only the eligible names. Before, the run started and failed with "not in the inventory".
- Prometheus columns (online, stack, last seen) are filled for enrolled robots only. The
  `robotont_last_seen_timestamp_seconds` recording rule keeps a name's last value for ever, so a
  forgotten and re-created robot showed "21 h ago" minutes after its first boot.

Still open from the review, by weight: the job fields are help text in disguise (run with
defaults, options behind a disclosure); the scan log is mostly red "UNREACHABLE" for non-robot
hosts and the run row says "robots –" for a scan (put "5 found, 5 new" first); "setup" and
"status" could be one state column (new, online, offline); four time formats on one page; Scan
could be a secondary button; "forget" as a row link plus a browser confirm; focusable run rows,
spinner names, reduced motion.

## Options cut on 2026-12-01

- Deploy: one "internet access" tick (`robotont_internet`, default on) replaces the pull and build
  selects; it sets `robotont_pull_images` and `robotont_build_fallback` together (the role keeps
  both for the command line). Off = nothing pulled, nothing built, the images on the robot are
  used. Semaphore has the same as a yes/no dropdown.
- Run image: no hardware input; every image gets `/dev` and the device rules of the driver stack
  (Leonid's decision: one setting, a conflict between stacks on one device is a monitoring matter).
- Field layout: one four-column grid for every job, one height for text boxes and selects,
  optional fields last with a short label and "optional" as placeholder.
