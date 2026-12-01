#!/usr/bin/env python3
"""Smoke test: start the app on an empty database (no worker, no browser, no network) and check
that every page opens, the JSON API answers, and the read-only guard holds.

Run: python3 tests/smoke.py        exit code 1 on any failure (takes a few seconds)
"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VIEWS = ["", "?view=sessions", "?view=board", "?view=taste", "?view=projects", "?view=export",
         "?view=library", "?view=rejected", "?view=sources"]


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start(tmp, trusted):
    port = free_port()
    env = dict(os.environ, LPS_PORT=str(port), LPS_HOST="127.0.0.1", LPS_WORKER="0", LPS_HARVEST="0",
               LPS_DATA_DIR=os.path.join(tmp, "data"), LPS_EXPORTS_DIR=os.path.join(tmp, "exports"),
               LPS_TRUSTED_NETWORKS=trusted, LPS_CONFIG=os.path.join(tmp, "none.json"))
    log = open(os.path.join(tmp, f"server-{port}.log"), "w")
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/api/status", timeout=1); break
        except OSError:
            time.sleep(0.2)
    return p, base, log.name


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return _post(req)


def _post(req):
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, None


def main():
    fails = []
    check = lambda ok, what: fails.append(what) if not ok else None
    with tempfile.TemporaryDirectory() as tmp:
        # 1) as a trusted visitor
        p, base, logf = start(tmp, "127.0.0.0/8")
        try:
            for v in VIEWS:
                code, body = get(base + "/" + v)
                check(code == 200 and "<html" in body, f"page {v or '/'} -> {code}")
            code, _ = get(base + "/static/board.css")
            check(code == 200, "static/board.css")
            code, js = post(base + "/api/feed", {"exclude": []})
            check(code == 200, f"POST /api/feed -> {code}")
            code, js = post(base + "/api/usecases", {})
            check(code in (200, 400), f"POST /api/usecases -> {code}")
            code, body = get(base + "/api/projects.json")
            check(code == 200 and '"projects"' in body, "projects.json export")
            code, body = get(base + "/")
            check("Log Pose" in body or "<title>" in body, "app name in page")
        finally:
            p.terminate(); p.wait(5)
        text = open(logf).read()
        check("Traceback" not in text, "a traceback in the server log:\n" + text[-1500:])
        # 2) as an outsider: read-only
        p, base, logf = start(tmp, "10.255.255.0/24")
        try:
            code, body = get(base + "/")
            check(code == 200 and "read-only" in body, "read-only banner for outsiders")
            code, _ = post(base + "/api/react", {"item_id": 1, "verdict": "like"})
            check(code == 403, f"outsider POST /api/react should be 403, got {code}")
            code, _ = get(base + "/api/projects.json")
            check(code == 403, f"outsider projects.json should be 403, got {code}")
        finally:
            p.terminate(); p.wait(5)
    for f in fails:
        print("FAIL", f)
    print(f"smoke: {'all checks pass' if not fails else f'{len(fails)} failure(s)'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
