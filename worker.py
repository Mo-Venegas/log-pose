"""Background worker: harvest sources on schedule, capture queued sites while the unrated buffer
is below BUFFER, save everything to SQLite + data/captures/<site_id>/.

Runs as a thread inside server.py. Single Chromium, one site at a time, a gap between sites.
Self-healing: a stuck 'capturing' row goes back to the queue on start; failures retry once;
Chromium is relaunched if it dies.
"""
import json, os, shutil, threading, time, traceback

import db, harvest
from capture import Capturer, hamming, guess_themes

from config import CFG
BUFFER = int(CFG["buffer"])   # unrated items to keep ready
MAX_CAPTURED = int(CFG["max_captured"])   # total cap on captured sites
QUEUE_SOFT_CAP = 400     # stop harvesting while this many sites are already waiting
GAP = 12                 # seconds between captures
DUPE_HAMMING = 5         # first-screen pHash distance that counts as "the same design"
PRUNE_SKIPPED_DAYS = 60

STATUS = {"state": "starting", "current": None, "since": time.time()}


def site_dir(site_id):
    return os.path.join(db.CAPS, str(site_id))


def next_site(con):
    """Round-robin by source: take the oldest queued site from the source that has the fewest
    captured-but-unrated items, so the buffer stays mixed."""
    rows = con.execute("""
        SELECT s.found_via AS src,  -- (slop and mine are picked before this, see run())
               (SELECT COUNT(*) FROM sites c JOIN items i ON i.site_id = c.id
                 WHERE c.found_via = s.found_via
                   AND NOT EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id)) AS buffered
        FROM sites s WHERE s.status = 'queued' GROUP BY s.found_via ORDER BY buffered, MIN(s.found_at)
    """).fetchall()
    for r in rows:
        site = con.execute("SELECT * FROM sites WHERE status='queued' AND found_via=? "
                           "ORDER BY priority DESC, attempts, found_at LIMIT 1", (r["src"],)).fetchone()
        if site:
            return site
    return None


def is_near_dupe(con, ph, site_id):
    for row in con.execute("SELECT site_id, phash FROM captures WHERE viewport='desktop' AND scheme='light' "
                           "AND phash IS NOT NULL AND site_id != ?", (site_id,)):
        if hamming(row["phash"], ph) <= DUPE_HAMMING:
            return row["site_id"]
    return None


def save(con, site, res):
    sid = site["id"]
    outdir = site_dir(sid)
    now = time.time()
    status, reason = res["status"], res.get("reason")
    final = res.get("final_url")
    own = site["found_via"] in ("slop", "mine")     # our own pages: no dupe checks (Mine versions look alike)
    if status == "captured" and not own:
        # dedupe after redirects, then by picture
        if final:
            fk = harvest.norm_key(final)
            other = con.execute("SELECT id FROM sites WHERE id != ? AND status='captured' AND "
                                "(norm = ? OR final_url = ?)", (sid, fk, final)).fetchone()
            if other:
                status, reason = "dupe", f"same page as site {other['id']} after redirect"
        if status == "captured":
            other = is_near_dupe(con, res["captures"][0]["phash"], sid)
            if other:
                status, reason = "dupe", f"looks the same as site {other}"
    if status != "captured":
        # keep only rejected.webp (if any) so the junk filter can be spot-checked
        if os.path.isdir(outdir):
            for fn in os.listdir(outdir):
                if fn != "rejected.webp":
                    os.remove(os.path.join(outdir, fn))
        retry = status == "failed" and site["attempts"] < 1
        con.execute("UPDATE sites SET status=?, fail_reason=?, final_url=?, attempts=attempts+1, captured_at=? "
                    "WHERE id=?", ("queued" if retry else status, reason, final, now, sid))
        con.commit()
        db.log(con, status, f"{site['url']} ({reason})" + (" — will retry" if retry else ""))
        return
    themes = None
    for cap in res["captures"]:
        rel = lambda fn: f"captures/{sid}/{fn}" if fn else None
        screens = [dict(s, path=rel(s["path"])) for s in cap.get("screens") or []]
        cur = con.execute(
            "INSERT INTO captures(site_id, viewport, scheme, first_screen_path, full_page_path, width, height, "
            "full_height_px, page_height, phash, captured_at, screens_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, cap["viewport"], cap["scheme"], rel(cap["first"]), rel(cap["full"]), cap["width"],
             cap["height"], cap.get("full_height_px"), cap.get("page_height"), cap["phash"], now, db.j(screens)))
        cid = cur.lastrowid
        st = cap.get("styles")
        if st:
            con.execute("INSERT INTO styles(capture_id, fonts_json, type_scale_json, palette_json, radius_json, "
                        "spacing_json, density_json, pixel_palette_json) VALUES(?,?,?,?,?,?,?,?)",
                        (cid, db.j(st["fonts"]), db.j(st["type_scale"]), db.j(st["palette"]), db.j(st["radius"]),
                         db.j(st["spacing"]), db.j(st["density"]), db.j(cap["pixel_palette"])))
        else:
            con.execute("INSERT INTO styles(capture_id, pixel_palette_json) VALUES(?,?)",
                        (cid, db.j(cap["pixel_palette"])))
        for p in cap.get("parts") or []:
            con.execute("INSERT INTO parts(capture_id, kind, bbox, auto) VALUES(?,?,?,1)",
                        (cid, p["kind"], db.j(p["bbox"])))
        if cap["viewport"] == "desktop" and cap["scheme"] == "light":
            themes = guess_themes(st, cap.get("parts") or [], cap["pixel_palette"])
    kind = {"slop": "slop", "mine": "mine"}.get(site["found_via"], "web")
    con.execute("INSERT INTO items(site_id, kind, themes_json, created_at) VALUES(?,?,?,?)",
                (sid, kind, db.j(themes), now))
    con.execute("UPDATE sites SET status='captured', fail_reason=?, final_url=?, attempts=attempts+1, "
                "captured_at=? WHERE id=?", (res.get("phone_error"), final, now, sid))
    con.commit()
    n_caps = len(res["captures"])
    db.log(con, "captured", f"{site['url']} ({n_caps} images, {res.get('seconds')} s, themes "
                            f"{','.join((themes or {}).get('parts', []) + (themes or {}).get('feel', []))})")


def requeue(con, site_id, priority=5):
    """Forget a site's captures and queue it again (recapture on demand; later used by Mine).
    Refuses a site you have reacted to: your marks point at its captures."""
    if con.execute("SELECT 1 FROM reactions r JOIN items i ON i.id = r.item_id WHERE i.site_id=?",
                   (site_id,)).fetchone():
        return False
    for (cid,) in con.execute("SELECT id FROM captures WHERE site_id=?", (site_id,)).fetchall():
        con.execute("DELETE FROM styles WHERE capture_id=?", (cid,))
        con.execute("DELETE FROM parts WHERE capture_id=?", (cid,))
    con.execute("DELETE FROM captures WHERE site_id=?", (site_id,))
    con.execute("DELETE FROM items WHERE site_id=? AND NOT EXISTS "
                "(SELECT 1 FROM reactions r WHERE r.item_id = items.id)", (site_id,))
    con.execute("UPDATE sites SET status='queued', fail_reason=NULL, attempts=0, priority=? WHERE id=?",
                (priority, site_id))
    con.commit()
    shutil.rmtree(site_dir(site_id), ignore_errors=True)


def prune(con):
    """Drop captures of items that were only skipped, after PRUNE_SKIPPED_DAYS."""
    cutoff = time.time() - PRUNE_SKIPPED_DAYS * 86400
    rows = con.execute("""
        SELECT i.id, i.site_id FROM items i WHERE i.kind='web' AND i.created_at < ?
          AND EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id)
          AND NOT EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id AND r.verdict != 'skip')
    """, (cutoff,)).fetchall()
    for r in rows:
        shutil.rmtree(site_dir(r["site_id"]), ignore_errors=True)
        con.execute("UPDATE sites SET status='pruned' WHERE id=?", (r["site_id"],))
        con.execute("UPDATE captures SET first_screen_path=NULL, full_page_path=NULL WHERE site_id=?", (r["site_id"],))
    if rows:
        con.commit()
        db.log(con, "prune", f"pruned {len(rows)} skipped items")


def run(stop=None):
    stop = stop or threading.Event()
    con = db.init()
    con.execute("UPDATE sites SET status='queued' WHERE status='capturing'")
    con.commit()
    fetcher = harvest.Fetcher()
    cap = Capturer(fetcher)
    last_prune = 0
    db.log(con, "worker", "started")
    while not stop.is_set():
        try:
            # 1) harvest one due source per loop, so captures keep flowing between sources
            queued = con.execute("SELECT COUNT(*) FROM sites WHERE status='queued'").fetchone()[0]
            if CFG["harvest"] and queued < QUEUE_SOFT_CAP:   # harvest off = demo mode
                due = harvest.due_sources(con)
                if due:
                    sid, reader = due[0]
                    STATUS.update(state="harvesting", current=sid, since=time.time())
                    harvest.run_source(con, fetcher, sid, reader)
            # 2) capture while the buffer has room
            buffered = db.unrated_count(con)
            captured = con.execute("SELECT COUNT(*) FROM sites WHERE status='captured'").fetchone()[0]
            # your own apps and the slop set jump the queue and ignore the buffer cap
            site = con.execute("SELECT * FROM sites WHERE status='queued' AND found_via IN ('mine','slop') "
                               "ORDER BY found_via='slop', priority DESC, found_at LIMIT 1").fetchone()
            if not site:
                site = next_site(con) if buffered < BUFFER and captured < MAX_CAPTURED else None
            if site:
                if site["found_via"] not in ("slop", "mine") and not fetcher.allowed(site["url"]):
                    con.execute("UPDATE sites SET status='blocked', fail_reason='robots.txt' WHERE id=?", (site["id"],))
                    con.commit()
                    db.log(con, "blocked", f"{site['url']} (robots.txt)")
                    continue
                con.execute("UPDATE sites SET status='capturing' WHERE id=?", (site["id"],))
                con.commit()
                STATUS.update(state="capturing", current=site["url"], since=time.time())
                res = cap.capture(dict(site), site_dir(site["id"]))
                save(con, site, res)
                STATUS.update(state="resting", current=None, since=time.time())
                stop.wait(GAP)
            else:
                cap.stop()                 # free Chromium's memory while idle
                STATUS.update(state="idle (buffer full)" if buffered >= BUFFER else "idle (queue empty)",
                              current=None, since=time.time())
                stop.wait(120)
            if time.time() - last_prune > 86400:
                prune(con)
                last_prune = time.time()
        except Exception as e:
            db.log(con, "worker-error", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-600:]}")
            try:
                # a site that crashed the worker gets one retry, then is marked failed (no loops)
                con.execute("UPDATE sites SET attempts=attempts+1, fail_reason=?, status=CASE WHEN attempts>=1 "
                            "THEN 'failed' ELSE 'queued' END WHERE status='capturing'", (f"worker error: {e}"[:300],))
                con.commit()
            except Exception:
                pass
            cap.stop()
            stop.wait(60)
    cap.close()


if __name__ == "__main__":
    run()
