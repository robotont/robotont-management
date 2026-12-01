#!/usr/bin/env python3
"""ansible-gui: the one page the fleet needs. Standard library only; runs in the Semaphore image
(which has Ansible) as the compose service "gui" next to Semaphore, port 3002.

A robot table (the scan state plus the inventory, with the online state from Prometheus when it is
reachable), checkboxes, a Scan button, the four actions on the ticked robots, a "forget" per robot
(enrolment file, scan entry and Prometheus target removed), and the runs with their live log. Every action is one ansible-playbook on the repository's playbooks, exactly as
Semaphore runs them. Runs are kept under server/state/gui-runs (the last 50).

Environment: ROBOT_PASSWORD (sudo, written to a 0600 file for Ansible), ROBOT_SSH_KEY_FILE path
inside the container (default /run/secrets/robot_ssh_key), REPO_PATH, PROMETHEUS_URL, GUI_PORT.
"""
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = os.environ.get("REPO_PATH") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
STATE = os.path.join(REPO, "server", "state")
RUNS_DIR = os.path.join(STATE, "gui-runs")
KEY_FILE = os.environ.get("ROBOT_SSH_KEY_FILE_IN_CONTAINER", "/run/secrets/robot_ssh_key")
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
PORT = int(os.environ.get("GUI_PORT", "3002"))
KEEP_RUNS = 50
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

# The jobs: playbook, whether robots are selected, and the options the page may pass (whitelist).
JOBS = {
    "scan": {"title": "0. Scan", "playbook": "scan.yml", "robots": False, "options": ["network"]},
    "setup": {"title": "1. Setup Ubuntu", "playbook": "setup_ubuntu.yml", "robots": True, "options": ["robotont_type"]},
    "deploy": {"title": "2. Deploy", "playbook": "deploy.yml", "robots": True,
               "options": ["robotont_pull_images", "robotont_build_fallback"]},
    "switch": {"title": "3. Switch stack", "playbook": "switch_stack.yml", "robots": True, "options": ["stack"]},
    "run_image": {"title": "4. Run image", "playbook": "run_image.yml", "robots": True,
                  "options": ["image", "stack", "command", "hardware"]},
}

_lock = threading.Lock()
_running = {}          # run id -> Popen
_password_file = None


def now():
    """ISO 8601 with the timezone offset, so that the browser parses it correctly whatever its zone."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def own(path):
    """Give a file written here (as root) to the repository's owner, so git and the host user keep working."""
    try:
        st = os.stat(REPO)
        os.chown(path, st.st_uid, st.st_gid)
    except OSError:
        pass


def write_private(path, content):
    with open(path, "w") as f:
        f.write(content)
    os.chmod(path, 0o600)


def helper(*args):
    """scripts/robots.py <args> -> parsed JSON or text lines."""
    result = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "robots.py"), *args],
                            capture_output=True, text=True, cwd=REPO)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"robots.py {' '.join(args)} failed")
    return result.stdout


def prometheus(query):
    try:
        url = PROMETHEUS + "/api/v1/query?" + urllib.parse.urlencode({"query": query})
        with urllib.request.urlopen(url, timeout=3) as r:
            data = json.load(r)
        return {item["metric"].get("robot"): item for item in data["data"]["result"]}
    except Exception:
        return {}


def robots():
    """The robot table: name, address, state, generation, seen, plus online, stack and last seen from Prometheus."""
    rows = json.loads(helper("select", "setup", "all"))
    seen = {}
    try:
        seen = json.load(open(os.path.join(STATE, "robots.json")))
    except (OSError, ValueError):
        pass
    up, info, last = prometheus('up{job="robots"}'), prometheus("robotont_stack_info"), prometheus("robotont_last_seen_timestamp_seconds")
    for r in rows:
        r["seen"] = seen.get(r["name"], {}).get("seen", "")
        r["online"] = (up.get(r["name"], {}).get("value", [None, None])[1] == "1") if r["name"] in up else None
        r["stack"] = info.get(r["name"], {}).get("metric", {}).get("stack", "")
        ts = last.get(r["name"], {}).get("value", [None, None])[1]
        r["last_seen"] = datetime.datetime.fromtimestamp(float(ts)).astimezone().isoformat(timespec="seconds") if ts else ""
    return rows


def stacks():
    root = os.path.join(REPO, "robot", "stacks")
    return sorted(d for d in os.listdir(root) if not d.startswith("_") and os.path.isdir(os.path.join(root, d)))


def run_path(run_id, ext):
    return os.path.join(RUNS_DIR, f"{run_id}.{ext}")


def load_run(run_id):
    with open(run_path(run_id, "json")) as f:
        return json.load(f)


def save_run(meta):
    write_private(run_path(meta["id"], "json"), json.dumps(meta))
    os.chmod(run_path(meta["id"], "json"), 0o644)


def list_runs():
    runs = []
    for path in sorted(glob.glob(os.path.join(RUNS_DIR, "*.json")), reverse=True)[:KEEP_RUNS]:
        try:
            with open(path) as f:
                runs.append(json.load(f))
        except (OSError, ValueError):
            continue
    return runs


def prune_runs():
    for path in sorted(glob.glob(os.path.join(RUNS_DIR, "*.json")), reverse=True)[KEEP_RUNS:]:
        for p in (path, path[:-5] + ".log"):
            try:
                os.remove(p)
            except OSError:
                pass


def start_run(job, selected, options, password_override):
    spec = JOBS[job]
    if spec["robots"] and not selected:
        raise ValueError("tick at least one robot")
    extra = {k: v for k, v in options.items() if k in spec["options"] and str(v).strip() != ""}
    if spec["robots"]:
        extra["robot"] = ",".join(selected)
    # The one robot password reaches the playbooks as robot_password (hotspot) and wifi_pass (the
    # legacy name), as Semaphore's environment does it; an override replaces it for this run.
    password = password_override or os.environ.get("ROBOT_PASSWORD", "")
    if password:
        extra.update(robot_password=password, wifi_pass=password)
    run_id = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-") + job
    password_file = _password_file
    if password_override:
        password_file = os.path.join(tempfile.gettempdir(), f"gui-pw-{run_id}")
        write_private(password_file, password_override)
    cmd = ["ansible-playbook", os.path.join("playbooks", spec["playbook"]), "--private-key", KEY_FILE,
           "-e", json.dumps(extra)]
    if password_file and os.path.exists(password_file):
        cmd += ["--become-password-file", password_file]
    os.makedirs(RUNS_DIR, exist_ok=True)
    meta = {"id": run_id, "job": job, "title": spec["title"], "robots": selected, "options": extra,
            "status": "running", "started": now(), "ended": "", "rc": None}
    save_run(meta)
    log = open(run_path(run_id, "log"), "w")
    env = {**os.environ, "ANSIBLE_NOCOLOR": "1", "ANSIBLE_FORCE_COLOR": "0", "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(cmd, cwd=REPO, stdout=log, stderr=subprocess.STDOUT, env=env)
    with _lock:
        _running[run_id] = proc

    def wait():
        rc = proc.wait()
        log.close()
        meta.update(status="success" if rc == 0 else ("stopped" if rc < 0 else "failed"), ended=now(), rc=rc)
        save_run(meta)
        with _lock:
            _running.pop(run_id, None)
        if password_override:
            try:
                os.remove(password_file)
            except OSError:
                pass
        for path in glob.glob(os.path.join(REPO, "inventory", "robots", "*.yaml")) + glob.glob(os.path.join(STATE, "*.json")):
            own(path)
        prune_runs()
    threading.Thread(target=wait, daemon=True).start()
    return meta


def stop_run(run_id):
    with _lock:
        proc = _running.get(run_id)
    if proc:
        proc.terminate()
        return True
    return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):      # one line per request is enough noise
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        try:
            if url.path == "/":
                with open(PAGE, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif url.path == "/api/robots":
                self.send_json(robots())
            elif url.path == "/api/stacks":
                self.send_json(stacks())
            elif url.path == "/api/jobs":
                self.send_json({k: {"title": v["title"], "robots": v["robots"], "options": v["options"]} for k, v in JOBS.items()})
            elif url.path == "/api/runs":
                self.send_json(list_runs())
            elif url.path.startswith("/api/runs/") and url.path.endswith("/log"):
                run_id = url.path.split("/")[3]
                offset = int(q.get("offset", ["0"])[0])
                try:
                    with open(run_path(run_id, "log"), "rb") as f:
                        f.seek(offset)
                        chunk = f.read()
                except OSError:
                    chunk = b""
                meta = load_run(run_id)
                self.send_json({"text": chunk.decode(errors="replace"), "offset": offset + len(chunk), "status": meta["status"]})
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as exc:           # a broken state file must not take the page down
            self.send_json({"error": str(exc)}, 500)

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if url.path == "/api/run":
                job = body.get("job")
                if job not in JOBS:
                    raise ValueError(f"unknown job {job!r}")
                selected = [r for r in body.get("robots", []) if isinstance(r, str) and r.startswith("robotont-")]
                meta = start_run(job, selected, body.get("options", {}), body.get("password_override") or "")
                self.send_json(meta)
            elif url.path.startswith("/api/runs/") and url.path.endswith("/stop"):
                self.send_json({"stopped": stop_run(url.path.split("/")[3])})
            elif url.path == "/api/forget":
                name = body.get("robot", "")
                if not (isinstance(name, str) and name.startswith("robotont-")):
                    raise ValueError("robot name expected")
                lines = helper("forget", name).strip().splitlines()
                for path in glob.glob(os.path.join(STATE, "*.json")) + glob.glob(os.path.join(REPO, "server", "prometheus", "targets", "*.json")):
                    own(path)
                # Semaphore's dropdowns follow (the bootstrap talks to SEMAPHORE_URL; absent, it just fails)
                subprocess.run([sys.executable, os.path.join(REPO, "server", "bootstrap.py"), "dropdowns"],
                               capture_output=True, text=True, cwd=REPO, timeout=60)
                self.send_json({"lines": lines})
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 400)


def main():
    global _password_file
    os.makedirs(RUNS_DIR, exist_ok=True)
    password = os.environ.get("ROBOT_PASSWORD", "")
    if password:
        _password_file = os.path.join(tempfile.gettempdir(), "gui-robot-password")
        write_private(_password_file, password)
    for meta in list_runs():               # runs interrupted by a restart are not running any more
        if meta["status"] == "running":
            meta.update(status="stopped", ended=now())
            save_run(meta)
    print(f"ansible-gui: {REPO} on port {PORT}, key {KEY_FILE} ({'present' if os.path.exists(KEY_FILE) else 'MISSING'}),"
          f" password {'set' if password else 'EMPTY'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
