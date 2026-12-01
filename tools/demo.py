#!/usr/bin/env python3
"""Demo data: the 40 built-in sample pages, captured, plus a handful of made-up ratings, notes and marks, so every
tab has something to show. Nothing here is real; the only outside requests are web fonts some sample pages link.

    python3 tools/demo.py            # into data/ (or LPS_DATA_DIR); refuses if it already holds ratings
    python3 tools/demo.py --force    # add the demo ratings anyway

It starts the app in demo mode (no gallery reading) on the configured port, waits while it captures the sample
pages (about ten minutes: one browser, one page at a time, a pause between), stops it, then adds the ratings.
Stop the app first if it is running on that port. Needs Playwright's Chromium, like the app itself.
"""
import os, socket, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["LPS_HARVEST"] = "0"            # demo mode for this process and the server it starts
from config import CFG                     # noqa: E402
import db, extras, store                   # noqa: E402

# (sample page, verdict, use case slug, note, chips, mark: (type, x, y, w, h, polarity, note) or None)
RATINGS = [
    ("dashboard-1.html", "like", "tools-and-dashboards", "Numbers line up and the rows are short, so the table scans fast.",
     ["layout", "density"], ("pin", .65, .84, None, None, "like", "Right-aligned figures")),
    ("settings-2.html", "like", "tools-and-dashboards", "One column, plain labels, nothing fighting for attention.",
     ["layout", "copy"], None),
    ("pricing-3.html", "like", "landing-pages", "Plans side by side with the differences in plain words.",
     ["layout"], ("box", .08, .30, .84, .40, "like", "Easy to compare")),
    ("portfolio-2.html", "like", "personal-sites", "Big type and not much else. Calm.", ["type", "vibe"], None),
    ("ai-startup-1.html", "dislike", "landing-pages", "Purple gradient, glowing button, emoji in circles: every AI landing page.",
     ["colour", "vibe"], ("box", .10, .05, .80, .30, "dislike", "Gradient headline")),
    ("saas-2.html", "dislike", "landing-pages", "'Trusted by 10,000+ teams' and three identical stat tiles.",
     ["copy", "layout"], ("pin", .50, .62, None, None, "dislike", "Stat tiles say nothing")),
    ("waitlist-3.html", "dislike", "landing-pages", "A glass card floating on a blurry blob.", ["vibe", "colour"], None),
    ("fintech-2.html", "dislike", "general", "Everything centred, so my eye has nowhere to start.", ["layout"], None),
    ("course-1.html", "dislike", "general", "Too many sizes of rounded card.", ["shape"], None),
    ("mobile-4.html", "skip", "general", "", [], None),
]


def port_free(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port)); return True
    except OSError:
        return False
    finally:
        s.close()


def capture_samples(con):
    extras.queue_slop(con)
    left = lambda: con.execute("SELECT COUNT(*) FROM sites WHERE found_via='slop' AND status IN ('queued','capturing')").fetchone()[0]
    if not left():
        print("Sample pages already captured.")
        return
    port = int(CFG["port"])
    if not port_free(port):
        sys.exit(f"Port {port} is in use. Stop the app (or set LPS_PORT to a free port) and run this again.")
    log = open(os.path.join(CFG["data_dir"], "demo-capture.log"), "a")
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                         env=dict(os.environ, LPS_HOST="127.0.0.1"))
    try:
        t0, last = time.time(), None
        while left() and time.time() - t0 < 40 * 60:
            if p.poll() is not None:
                sys.exit(f"The app stopped early; see {log.name}")
            n = left()
            if n != last:
                print(f"  capturing sample pages: {n} to go", flush=True); last = n
            time.sleep(5)
    finally:
        p.terminate(); p.wait(10)
    print("Sample pages captured." if not left() else "Stopped after 40 minutes; run again to finish.")


def add_ratings(con):
    ucs = {r["slug"]: r["id"] for r in con.execute("SELECT id, slug FROM use_cases")}
    n = 0
    for page, verdict, uc, note, chips, mark in RATINGS:
        site = con.execute("SELECT id FROM sites WHERE norm=? AND status='captured'", ("slop:" + page,)).fetchone()
        item = site and con.execute("SELECT id FROM items WHERE site_id=?", (site[0],)).fetchone()
        if not item:
            continue
        rid = store.react(con, item[0], verdict, [ucs.get(uc, ucs.get("general", 1))])
        if note or chips:
            store.set_note(con, item[0], note=note, chips=chips)
        if mark:
            cap = con.execute("SELECT id FROM captures WHERE site_id=? AND viewport='desktop' ORDER BY id LIMIT 1", (site[0],)).fetchone()
            t, x, y, w, h, pol, mnote = mark
            if cap:
                store.add_mark(con, {"reaction_id": rid, "capture_id": cap[0], "screen": 0, "type": t, "x": x, "y": y,
                                     "w": w, "h": h, "polarity": pol, "note": mnote})
        n += 1
    print(f"Added {n} made-up ratings.")


def main():
    os.makedirs(CFG["data_dir"], exist_ok=True)
    con = db.init()
    if con.execute("SELECT 1 FROM reactions LIMIT 1").fetchone() and "--force" not in sys.argv:
        sys.exit(f"{CFG['data_dir']} already holds ratings; add --force to add the demo ratings anyway")
    capture_samples(con)
    add_ratings(con)
    print(f"Done. Start the app in demo mode to look around:  LPS_HARVEST=0 python3 server.py")


if __name__ == "__main__":
    main()
