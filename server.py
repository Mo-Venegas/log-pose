#!/usr/bin/env python3
"""The server: pages (built in ui.py and one module per tab), the JSON API, captured images, and the
capture worker in a background thread. Host, port and who may change things come from config.py.

Run: python3 server.py
"""
import html, ipaddress, json, mimetypes, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import db, worker, ui, store, sessions, extras, taste, export, projects, harvest
from config import CFG

PORT = int(CFG["port"])
HERE = os.path.dirname(os.path.abspath(__file__))
if CFG["timezone"]:
    os.environ["TZ"] = CFG["timezone"]
    time.tzset()

E = html.escape

# Only trusted networks may change anything (config: trusted_networks). Everyone else gets a read-only view
# and never sees Projects (a capture of your own app can show private text) or the export zips. Adding a
# project from outside would let a stranger point our browser at any address, internal ones included:
# that's the main reason for this guard.
TRUSTED = [ipaddress.ip_network(n) for n in CFG["trusted_networks"]]
PROXIES = [ipaddress.ip_network(n) for n in CFG["proxy_networks"]]   # a reverse proxy in front of the app
READ_ONLY_POST = ("/api/feed",)                    # POST but read-only: loading more of the feed


def client_ip(handler):
    """The real client. Behind a configured reverse proxy, trust its X-Real-IP header."""
    peer = ipaddress.ip_address(handler.client_address[0])
    if any(peer in n for n in PROXIES):
        try:
            return ipaddress.ip_address(handler.headers.get("X-Real-IP", ""))
        except ValueError:
            return peer
    return peer


def trusted(handler):
    try:
        ip = client_ip(handler)
    except ValueError:
        return False
    return any(ip in n for n in TRUSTED)


def is_mine_site(site_id):
    con = db.connect()
    try:
        r = con.execute("SELECT found_via FROM sites WHERE id=?", (int(site_id),)).fetchone()
        return bool(r and r[0] == "mine")
    finally:
        con.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="text/html; charset=utf-8", cache=None):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if cache:
            self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        """Headers only (e.g. `curl -I`), same answer as GET. Without it the stdlib server says 501."""
        return self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        try:
            q = {k: v[0] for k, v in qs.items()}
            ok = trusted(self)
            q["readonly"] = "" if ok else "1"
            if not ok:
                if u.path.startswith("/exports/"):
                    return self.send(403, "Exports are only available from a trusted network.", "text/plain")
                if u.path.startswith("/img/captures/"):
                    parts = u.path.split("/")
                    if len(parts) > 3 and parts[3].isdigit() and is_mine_site(parts[3]):
                        return self.send(403, "not available from outside", "text/plain")
                if u.path.startswith("/api/site/") and is_mine_site(u.path.rsplit("/", 1)[1] or 0):
                    return self.send(403, "not available from outside", "text/plain")
                if u.path == "/api/projects.json":
                    return self.send(403, "only from home", "text/plain")
                if u.path == "/" and q.get("view") in ("mine", "projects", "export"):
                    return self.send(200, ui.page(q.get("view"), q, extra_body=lambda con: '<p class="empty-feed">This page only opens from a trusted network.</p>'))
            if u.path == "/":
                view = q.get("view") or "discover"
                if view == "sheet":
                    view = "library"
                if view == "export":
                    return self.send(200, ui.page(view, q, extra_body=export.export_body))
                if view == "taste":
                    return self.send(200, ui.page(view, q, extra_body=taste.taste_body_factory(q)))
                if view in ("mine", "projects"):
                    return self.send(200, ui.page("projects", q, extra_body=projects.body))
                if view == "sessions":
                    return self.send(200, ui.page(view, q, extra_body=lambda con: sessions.sessions_body(con, q)))
                if view == "session" and (q.get("id") or "").isdigit():
                    con = db.connect()
                    srow = sessions.get(con, q["id"])
                    con.close()
                    if srow:
                        q.update(session=srow["id"], session_uc=srow["use_case_id"], session_kind=srow["kind"])
                    return self.send(200, ui.page(view, q, extra_body=sessions.session_body_factory(int(q["id"]), q.get("summary"))))
                return self.send(200, ui.page(view, q))
            if u.path.startswith("/exports/"):
                name = os.path.basename(u.path)
                full = os.path.join(export.EXPORTS, name)
                if not name.endswith(".zip") or not os.path.isfile(full):
                    return self.send(404, "not found", "text/plain")
                data = open(full, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
                return
            if u.path.startswith("/slop/"):
                # the generated slop pages, captured by our own worker (and opened by you once revealed)
                name = os.path.basename(u.path)
                full = os.path.join(extras.SLOP_PAGES, name)
                if not name.endswith(".html") or not os.path.isfile(full):
                    return self.send(404, "not found", "text/plain")
                return self.send(200, open(full, "rb").read(), "text/html; charset=utf-8")
            if u.path.startswith("/static/"):
                rel = u.path[len("/static/"):]
                if rel.count("/") > 1 or ".." in rel or rel.startswith("/"):   # static/ and one folder below (fonts)
                    return self.send(404, "not found", "text/plain")
                name = os.path.basename(rel)
                full = os.path.join(HERE, "static", rel)
                if not os.path.isfile(full):
                    return self.send(404, "not found", "text/plain")
                ext = name.rsplit(".", 1)[-1]
                ctype = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8", "svg": "image/svg+xml",
                         "png": "image/png", "webmanifest": "application/manifest+json",
                         "woff2": "font/woff2", "txt": "text/plain; charset=utf-8"}.get(ext, "application/octet-stream")
                return self.send(200, open(full, "rb").read(), ctype, "max-age=31536000" if ext in ("js", "css", "woff2") else "max-age=86400")
            if u.path == "/api/projects.json":
                con = db.connect()
                out = projects.export_json(con)
                con.close()
                body = json.dumps(out, indent=2).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Disposition", 'attachment; filename="projects.json"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
                return
            if u.path.startswith("/api/similar/"):
                con = db.connect()
                ids = store.similar(con, int(u.path.rsplit("/", 1)[1]))
                out = []
                for sid in ids:
                    c = store.site_caps(con, sid).get("desktop")
                    r = con.execute("SELECT url, final_url, alias FROM sites WHERE id=?", (sid,)).fetchone()
                    if c and r:
                        out.append({"id": sid, "img": f"/img/{c['first_screen_path']}?v={int(c['captured_at'] or 0)}",
                                    "host": r["alias"] or harvest.domain_of(r["final_url"] or r["url"])})
                con.close()
                return self.send(200, json.dumps(out), "application/json")
            if u.path.startswith("/api/site/"):
                con = db.connect()
                out = store.site_json(con, int(u.path.rsplit("/", 1)[1]))
                con.close()
                return self.send(200 if out else 404, json.dumps(out), "application/json")
            if u.path.startswith("/img/"):
                rel = os.path.normpath(u.path[5:]).lstrip("/")
                full = os.path.join(db.DATA, rel)
                if not full.startswith(db.CAPS + os.sep) or not os.path.isfile(full):
                    return self.send(404, "not found", "text/plain")
                ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
                return self.send(200, open(full, "rb").read(), ctype, "max-age=86400")
            if u.path == "/api/new":
                since = float((qs.get("since") or ["0"])[0])
                view = (qs.get("view") or ["sheet"])[0]
                src = (qs.get("src") or [""])[0]
                con = db.connect()
                if view == "rejected":
                    n = con.execute("SELECT COUNT(*) FROM sites WHERE status IN ('junk','blocked','failed','dupe') "
                                    "AND captured_at > ?", (since,)).fetchone()[0]
                else:
                    n = con.execute("SELECT COUNT(*) FROM sites WHERE status='captured' AND captured_at > ?"
                                    + (" AND found_via=?" if src else ""), (since, src) if src else (since,)).fetchone()[0]
                con.close()
                return self.send(200, json.dumps({"n": n}), "application/json")
            if u.path == "/api/status":
                con = db.connect()
                counts = {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM sites GROUP BY status")}
                ev = [dict(r) for r in con.execute("SELECT at, kind, msg FROM events ORDER BY id DESC LIMIT 30")]
                out = {"worker": worker.STATUS, "sites": counts, "buffer": db.unrated_count(con), "events": ev}
                con.close()
                return self.send(200, json.dumps(out), "application/json")
            return self.send(404, "not found", "text/plain")
        except BrokenPipeError:
            pass
        except Exception as e:
            return self.send(500, f"error: {E(str(e))}", "text/plain")


    def do_POST(self):
        """JSON in, JSON out. Everything you do on the board comes through here."""
        u = urlparse(self.path)
        if not trusted(self) and u.path not in READ_ONLY_POST:
            return self.send(403, "Read-only from outside your network.", "text/plain")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                return self.send(413, "too big", "text/plain")
            b = json.loads(self.rfile.read(n) or b"{}")
            con = db.connect()
            try:
                out = self.route_post(con, u.path, b)
            finally:
                con.close()
            if out is None:
                return self.send(404, "not found", "text/plain")
            return self.send(200, json.dumps(out), "application/json")
        except BrokenPipeError:
            pass
        except (ValueError, KeyError, TypeError) as e:
            return self.send(400, f"bad request: {e}", "text/plain")
        except Exception as e:
            return self.send(500, f"error: {e}", "text/plain")

    def route_post(self, con, path, b):
        if path == "/api/feed":
            return ui.feed_json(con, b.get("exclude") or [], b.get("theme") or None, min(int(b.get("limit") or 18), 48))
        if path == "/api/react":
            rid = store.react(con, b["item_id"], b["verdict"], b.get("use_cases"), b.get("session_id"), bool(b.get("rerate")))
            out = {"reaction_id": rid}
            it = con.execute("SELECT i.kind, s.category FROM items i JOIN sites s ON s.id = i.site_id WHERE i.id=?",
                             (int(b["item_id"]),)).fetchone()
            if it and it[0] == "slop":
                out["reveal"] = f"{it[1]} page"
            return out
        if path == "/api/unreact":
            return {"verdict": store.unreact(con, b["item_id"])}
        if path == "/api/note":
            return {"reaction_id": store.set_note(con, b["item_id"], b.get("note"), b.get("chips"))}
        if path == "/api/ensure":
            return {"reaction_id": store.ensure_reaction(con, b["item_id"])}
        if path in ("/api/mine/add", "/api/projects/add"):
            return {"id": projects.add(con, b.get("name"), b.get("url"), b.get("description") or "", b.get("profile") or None)}
        if path == "/api/projects/update":
            projects.update(con, b["id"], b)
            return {"ok": True}
        if path == "/api/projects/profile":
            return {"id": projects.profile_for(con, b["id"], b["name"])}
        if path == "/api/projects/import":
            return projects.import_json(con, b.get("data") or b)
        if path == "/api/owner":
            projects.set_owner(con, b.get("name"))
            return {"ok": True}
        if path == "/api/mine/recapture":
            return {"site_id": extras.queue_mine(con, b["app_id"])}
        if path == "/api/vibe":
            store.set_vibe(con, b["reaction_id"], b.get("on", True))
            return {"ok": True}
        if path == "/api/usecases":
            store.set_use_cases(con, b["reaction_id"], b["ids"])
            return {"ok": True}
        if path == "/api/usecase":
            uid = store.add_use_case(con, b["name"])
            return {"id": uid, "name": b["name"].strip()}
        if path == "/api/usecase/rename":
            store.rename_use_case(con, b["id"], b["name"])
            return {"ok": True}
        if path == "/api/session/start":
            return {"id": sessions.start(con, b["theme"], b.get("uc") or 1)}
        if path == "/api/export":
            ucs = [int(u) for u in b.get("use_cases") or []] or None
            name = export.build(con, ucs, bool(b.get("full")), bool(b.get("mine")))
            return {"file": name, "kb": os.path.getsize(os.path.join(export.EXPORTS, name)) // 1024}
        if path == "/api/taste/rule":
            taste.add_rule(con, b)
            return {"ok": True}
        if path == "/api/taste/undo":
            taste.undo_rule(con, b["id"])
            return {"ok": True}
        if path == "/api/rule":
            sessions.add_rule(con, b)
            return {"ok": True}
        if path == "/api/mark":
            return {"id": store.add_mark(con, b)}
        if path == "/api/mark/update":
            store.update_mark(con, b["id"], b)
            return {"ok": True}
        if path == "/api/mark/delete":
            store.delete_mark(con, b["id"])
            return {"ok": True}
        return None


def main():
    con = db.init()
    extras.queue_slop(con)            # idempotent: only pages not queued yet
    extras.queue_mine_missing(con)    # first capture of your projects
    con.close()
    stop = threading.Event()
    if CFG["worker"]:                 # off only for tests: no browser, no fetching
        threading.Thread(target=worker.run, args=(stop,), daemon=True, name="worker").start()
    srv = ThreadingHTTPServer((CFG["host"], PORT), Handler)
    print(time.strftime("%Y-%m-%d %H:%M:%S"), f"serving on http://{CFG['host']}:{PORT}", flush=True)
    try:
        srv.serve_forever()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
