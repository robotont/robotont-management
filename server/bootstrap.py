#!/usr/bin/env python3
"""Semaphore bootstrap for the Robotont (standard library only).

Creates or updates, idempotently, from environment variables: the project, the key store
(robot SSH key, robot password, a "none" key for the local repository), the repository, the
inventory, the environment that carries the robot password to the playbooks, and the task
templates listed in templates.json (templates not listed there are removed). Runs automatically
from docker compose (service "bootstrap") once Semaphore is healthy. Two more commands:

  bootstrap.py                                   apply the configuration
  bootstrap.py dropdowns                         refresh only the dropdowns of the templates (robots,
                                                 stacks); "0. Scan" and "1. Setup Ubuntu" call this
                                                 inside the Semaphore container
  bootstrap.py run "2. Deploy" --var robot=all   run a template and print its output, for scripted
                                                 tests (--var key=value answers a dialog field)

templates.json entries: name, playbook, description, optional survey_vars in Semaphore's format
(name, title, description, type "" | int | enum | secret | text, required, default_value, values
[{name, value}]). A values entry "@stacks", "@robots" or "@robots_setup" is filled here (the
stack directories, the enrolled robots, the robots a Setup can target; see scripts/robots.py).
The run dialog shows the survey fields only: no Limit, tags or CLI arguments.

Environment: SEMAPHORE_URL, SEMAPHORE_ADMIN, SEMAPHORE_ADMIN_PASSWORD, PROJECT_NAME,
ROBOT_SSH_KEY_FILE (path inside the container), ROBOT_PASSWORD, REPO_PATH, REPO_BRANCH,
INVENTORY_PATH, TEMPLATES_FILE.
"""
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

URL = os.environ.get("SEMAPHORE_URL", "http://semaphore:3000").rstrip("/")
ADMIN = os.environ.get("SEMAPHORE_ADMIN", "admin")
ADMIN_PW = os.environ.get("SEMAPHORE_ADMIN_PASSWORD", "admin")
PROJECT = os.environ.get("PROJECT_NAME", "Robotont fleet")
ROBOT_USER = "peko"                 # the account every robot has (set in Raspberry Pi Imager)
SSH_KEY_FILE = os.environ.get("ROBOT_SSH_KEY_FILE_IN_CONTAINER", "/run/secrets/robot_ssh_key")
ROBOT_PW = os.environ.get("ROBOT_PASSWORD", "")      # peko's password: sudo, and the robots' hotspot
REPO_PATH = os.environ.get("REPO_PATH", "/repositories/robotont-management")
REPO_BRANCH = os.environ.get("REPO_BRANCH", "main")
INVENTORY_PATH = os.environ.get("INVENTORY_PATH", "inventory")
TEMPLATES_FILE = os.environ.get("TEMPLATES_FILE", os.path.join(os.path.dirname(__file__), "templates.json"))
STACKS_DIR = os.environ.get("STACKS_DIR", os.path.join(os.path.dirname(__file__), "..", "robot", "stacks"))
# Extra variables every playbook gets: the one password, under its name and under the name the
# legacy robotont-setup playbook uses for the hotspot.
EXTRA_VARS = {"robot_password": ROBOT_PW, "wifi_pass": ROBOT_PW} if ROBOT_PW else {}

KEY_SSH, KEY_SUDO, KEY_NONE = f"{ROBOT_USER}-ssh", f"{ROBOT_USER}-sudo", "none"
REPO_NAME, INVENTORY_NAME, ENV_NAME = "robotont-management", "robots", "robotont-secrets"


class Api:
    def __init__(self, url):
        self.url = url
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with self.opener.open(req, timeout=60) as r:
                raw = r.read().decode()
                try:
                    return r.status, (json.loads(raw) if raw.strip() else None)
                except json.JSONDecodeError:
                    return r.status, raw          # e.g. /api/ping answers plain "pong"
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")

    def must(self, method, path, body=None, ok=(200, 201, 204)):
        status, result = self.call(method, path, body)
        if status not in ok:
            sys.exit(f"bootstrap: {method} {path} -> HTTP {status}: {result}")
        return result


def wait_for_api(api, seconds=120):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if api.call("GET", "/api/ping")[0] == 200:
                return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(2)
    sys.exit(f"bootstrap: Semaphore at {URL} did not answer within {seconds} s")


def login(api):
    api.must("POST", "/api/auth/login", {"auth": ADMIN, "password": ADMIN_PW})


def by_name(items, name):
    return next((i for i in (items or []) if i.get("name") == name), None)


def ensure(api, kind, list_path, name, body, create_path=None, item_path=None):
    """Create or update the object called `name`. Returns its id."""
    existing = by_name(api.must("GET", list_path), name)
    if existing:
        path = (item_path or list_path) + f"/{existing['id']}"
        api.must("PUT", path, {**body, "id": existing["id"]})
        print(f"  {kind:<12} {name!r}: updated (id {existing['id']})")
        return existing["id"]
    created = api.must("POST", create_path or list_path, body)
    if not isinstance(created, dict) or "id" not in created:
        created = by_name(api.must("GET", list_path), name)
    print(f"  {kind:<12} {name!r}: created (id {created['id']})")
    return created["id"]


def robot_choices(kind):
    """Dropdown entries from scripts/robots.py: "enrolled" (jobs 2 to 4) or "setup" (1. Setup Ubuntu)."""
    import subprocess
    script = os.path.join(REPO_PATH, "scripts", "robots.py")
    result = subprocess.run(["python3", script, "choices", kind], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  robots       cannot list ({result.stderr.strip()})")
        return [{"name": "robot list unavailable", "value": "none"}]
    return json.loads(result.stdout)


def load_templates():
    """templates.json with every "@..." dropdown filled in."""
    with open(TEMPLATES_FILE) as f:
        templates = json.load(f)
    # "@stacks" = the directories under robot/stacks (one per stack).
    stacks = sorted(d for d in os.listdir(STACKS_DIR)
                    if not d.startswith("_") and os.path.isdir(os.path.join(STACKS_DIR, d))
                    and (os.path.exists(os.path.join(STACKS_DIR, d, "compose.yaml"))
                         or os.path.exists(os.path.join(STACKS_DIR, d, "run.sh"))))
    fills = {"@stacks": [{"name": w, "value": w} for w in stacks],
             "@robots": robot_choices("enrolled"), "@robots_setup": robot_choices("setup")}
    for key, values in fills.items():
        print(f"  {key[1:]:<12} {', '.join(v['name'] for v in values)}")
    for t in templates:
        for var in t.get("survey_vars", []):
            if isinstance(var.get("values"), str) and var["values"] in fills:
                var["values"] = fills[var["values"]]
    return templates


def refresh_dropdowns(api):
    """Rewrite the survey fields of the existing templates (the dropdowns), nothing else."""
    pid = by_name(api.must("GET", "/api/projects"), PROJECT)["id"]
    existing = api.must("GET", f"/api/project/{pid}/templates")
    for t in load_templates():
        current = by_name(existing, t["name"])
        if not current:
            continue
        api.must("PUT", f"/api/project/{pid}/templates/{current['id']}", {**current, "survey_vars": t.get("survey_vars", [])})
        print(f"  template     {t['name']!r}: dropdowns refreshed")


def configure(api):
    print(f"bootstrap: configuring {URL} as {ADMIN}")
    pid = ensure(api, "project", "/api/projects", PROJECT, {"name": PROJECT, "alert": False},
                 item_path="/api/project")
    keys = f"/api/project/{pid}/keys"

    ensure(api, "key", keys, KEY_NONE, {"name": KEY_NONE, "type": "none", "project_id": pid})
    ssh_key = None
    if os.path.exists(SSH_KEY_FILE):
        with open(SSH_KEY_FILE) as f:
            ssh_key = f.read()
        ssh_id = ensure(api, "key", keys, KEY_SSH, {
            "name": KEY_SSH, "type": "ssh", "project_id": pid, "override_secret": True,
            "ssh": {"login": ROBOT_USER, "passphrase": "", "private_key": ssh_key}})
    else:
        print(f"  key          {KEY_SSH!r}: skipped, {SSH_KEY_FILE} not mounted")
        ssh_id = None
    sudo_id = None
    if ROBOT_PW:
        sudo_id = ensure(api, "key", keys, KEY_SUDO, {
            "name": KEY_SUDO, "type": "login_password", "project_id": pid, "override_secret": True,
            "login_password": {"login": "root", "password": ROBOT_PW}})   # login = user to become
    else:
        print(f"  key          {KEY_SUDO!r}: skipped, ROBOT_PASSWORD empty")
    none_id = by_name(api.must("GET", keys), KEY_NONE)["id"]

    repo_id = ensure(api, "repository", f"/api/project/{pid}/repositories", REPO_NAME, {
        "name": REPO_NAME, "project_id": pid, "git_url": REPO_PATH, "git_branch": REPO_BRANCH,
        "ssh_key_id": none_id})

    inv_body = {"name": INVENTORY_NAME, "project_id": pid, "type": "file", "inventory": INVENTORY_PATH,
                "repository_id": repo_id, "ssh_key_id": ssh_id or none_id}
    if sudo_id:
        inv_body["become_key_id"] = sudo_id
    inv_id = ensure(api, "inventory", f"/api/project/{pid}/inventory", INVENTORY_NAME, inv_body)

    env_id = ensure(api, "environment", f"/api/project/{pid}/environment", ENV_NAME, {
        "name": ENV_NAME, "project_id": pid, "json": json.dumps(EXTRA_VARS), "env": "{}"})
    print(f"  environment  variables: {', '.join(EXTRA_VARS) or 'none set (ROBOT_PASSWORD empty)'}")

    templates = load_templates()
    for t in templates:
        ensure(api, "template", f"/api/project/{pid}/templates", t["name"], {
            "project_id": pid, "name": t["name"], "app": "ansible", "playbook": t["playbook"],
            "inventory_id": inv_id, "repository_id": repo_id, "environment_id": env_id,
            "arguments": "[]", "allow_override_args_in_task": False,
            "description": t.get("description", ""), "type": "",
            "survey_vars": t.get("survey_vars", []),
            "task_params": {
                "allow_debug": False, "allow_override_limit": False, "allow_override_tags": False,
                "allow_override_skip_tags": False, "allow_override_inventory": False,
                "allow_override_skip_galaxy_install": False, "limit": [], "tags": [], "skip_tags": []}})
    wanted = {t["name"] for t in templates}
    for existing in api.must("GET", f"/api/project/{pid}/templates"):
        if existing["name"] not in wanted:
            api.must("DELETE", f"/api/project/{pid}/templates/{existing['id']}")
            print(f"  template     {existing['name']!r}: removed (not in templates.json)")
    print("bootstrap: done")


def run_template(api, name, variables):
    """Start a template the way the run dialog does: the dialog answers go to `environment`."""
    pid = by_name(api.must("GET", "/api/projects"), PROJECT)["id"]
    template = by_name(api.must("GET", f"/api/project/{pid}/templates"), name)
    if not template:
        sys.exit(f"bootstrap: no template called {name!r}")
    body = {"template_id": template["id"], "environment": json.dumps(variables),
            "params": {"limit": [], "tags": [], "skip_tags": [], "debug": False, "dry_run": False, "diff": False}}
    task = api.must("POST", f"/api/project/{pid}/tasks", body)
    tid = task["id"]
    print(f"task {tid} ({name}) started")
    status = None
    while status not in ("success", "error", "stopped"):
        time.sleep(3)
        status = api.must("GET", f"/api/project/{pid}/tasks/{tid}")["status"]
    for line in api.must("GET", f"/api/project/{pid}/tasks/{tid}/output") or []:
        print(line.get("output", ""))
    print(f"task {tid} finished: {status}")
    sys.exit(0 if status == "success" else 1)


def prepare_repository():
    """The Semaphore container (uid 1001) writes three things into the bind-mounted repository: the
    enrolment files (1. Setup Ubuntu), the Prometheus targets and the scan state (server/state).
    On Linux the bind mount keeps the host's ownership, so make just those directories writable for
    everyone. This one-shot runs as root and also gives files written earlier by the container
    back to the repository owner."""
    owner = os.stat(REPO_PATH)
    for rel in (("inventory", "robots"), ("server", "prometheus", "targets"), ("server", "state")):
        path = os.path.join(REPO_PATH, *rel)
        try:
            os.makedirs(path, exist_ok=True)
            os.chmod(path, 0o777)
            # files the container wrote earlier belong to its uid; give them back to the owner
            for name in os.listdir(path):
                os.chown(os.path.join(path, name), owner.st_uid, owner.st_gid)
            print(f"  repository   {'/'.join(rel)}: writable for the Semaphore container")
        except OSError as exc:
            print(f"  repository   {'/'.join(rel)}: cannot change permissions ({exc}); enrolment may fail on Linux")


def apply_patches():
    """Patch the submodule checkouts (patches/<submodule>/*.patch) so that the statically imported
    legacy playbooks are already patched when Semaphore parses them. Idempotent; see
    scripts/apply_patches.sh. Skipped when the repository or git is not available here."""
    script = os.path.join(REPO_PATH, "scripts", "apply_patches.sh")
    if not os.path.exists(script):
        print("  patches      skipped, scripts/apply_patches.sh not found")
        return
    import subprocess
    result = subprocess.run(["sh", script], capture_output=True, text=True)
    for line in (result.stdout + result.stderr).strip().splitlines():
        print("  patches      " + line.replace("apply_patches: ", ""))
    if result.returncode != 0:
        print("  patches      WARNING: not every patch applied; Setup ROS (legacy) may run unpatched")
    # This one-shot runs as root (Linux: the 0600 SSH key) and the Semaphore tasks run as uid 1001:
    # give the submodule files back to the repository's owner so that git keeps working on the host.
    owner = os.stat(REPO_PATH)
    if os.geteuid() == 0:
        subprocess.run(["chown", "-R", f"{owner.st_uid}:{owner.st_gid}", os.path.join(REPO_PATH, "external")])


def prometheus_targets():
    """Render server/prometheus/targets/robots.json from inventory/robots/ (scripts/prometheus_targets.py),
    so that Prometheus scrapes exactly the enrolled robots. "1. Setup Ubuntu" does the same after an
    enrolment; this covers robots removed by deleting their file."""
    script = os.path.join(REPO_PATH, "scripts", "prometheus_targets.py")
    if not os.path.exists(script):
        print("  prometheus   skipped, scripts/prometheus_targets.py not found")
        return
    import subprocess
    result = subprocess.run(["python3", script], capture_output=True, text=True)
    for line in (result.stdout + result.stderr).strip().splitlines():
        print("  prometheus   " + line.replace("prometheus targets: ", ""))
    owner = os.stat(REPO_PATH)
    if os.geteuid() == 0 and result.returncode == 0:
        subprocess.run(["chown", f"{owner.st_uid}:{owner.st_gid}",
                        os.path.join(REPO_PATH, "server", "prometheus", "targets", "robots.json")])


def main(argv):
    api = Api(URL)
    wait_for_api(api)
    login(api)
    if argv[:1] == ["dropdowns"]:
        refresh_dropdowns(api)
        return
    if argv[:1] == ["run"]:
        usage = "usage: bootstrap.py run <template> [--var key=value ...]"
        name = argv[1] if len(argv) > 1 else sys.exit(usage)
        rest, variables = argv[2:], {}
        while rest:
            if rest[0] != "--var" or len(rest) < 2 or "=" not in rest[1]:
                sys.exit(usage)
            key, value = rest[1].split("=", 1)
            variables[key] = value
            rest = rest[2:]
        run_template(api, name, variables)
    else:
        prepare_repository()
    apply_patches()
    prometheus_targets()
    configure(api)


if __name__ == "__main__":
    main(sys.argv[1:])
