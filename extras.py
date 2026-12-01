"""The slop set, your own apps (Projects; "mine" in the code), and rerating old likes.

Slop pages are served by this app at /slop/<file> and captured like any site (found_via 'slop',
items.kind 'slop'). Until the user reacts they are disguised under a real source's name and a made-up domain.
Mine: each capture of an app is its own site row (norm 'mine:<app>:<time>'), so recapturing keeps
the old version for side-by-side comparison. Mine items never enter the feed or the buffer.
Rerate: likes older than REARATE_DAYS come back (unlabelled) about 1 in 20 in the feed, and in the
"Still like these?" session; the answer is a new reaction row with rerate_of set.
"""
import html, json, os, random, time

import db, harvest, store

E = html.escape
HERE = os.path.dirname(os.path.abspath(__file__))
SLOP_PAGES = os.path.join(HERE, "slop", "pages")
from config import CFG
SELF = f"http://127.0.0.1:{CFG['port']}"
RERATE_DAYS = 14
# Until you react, a slop page borrows a real source's name, fixed per page (the spec's "unlabelled").
# One shared label was a giveaway in Slop hunt (all five AI pages read "hn-show").
DISGUISES = ["hn-show", "httpster", "onepagelove", "minimal-gallery", "awwwards-sotd"]


def disguise(site_id):
    return DISGUISES[int(site_id) * 7 % len(DISGUISES)]


# ---------------- queueing ----------------

def queue_slop(con):
    """Queue every generated slop page that isn't in the sites table yet. Idempotent."""
    try:
        index = json.load(open(os.path.join(SLOP_PAGES, "index.json")))
    except (OSError, ValueError):
        return 0
    n = 0
    for e in index:
        norm = "slop:" + e["file"]
        if con.execute("SELECT 1 FROM sites WHERE norm=?", (norm,)).fetchone():
            continue
        con.execute("INSERT INTO sites(url, norm, domain, found_via, category, title, alias, found_at, priority) "
                    "VALUES(?,?,?,?,?,?,?,?,?)", (f"{SELF}/slop/{e['file']}", norm, e["domain"], "slop", e["family"],
                                                 e["brand"], e["domain"], time.time(), 3))
        con.execute("INSERT INTO slop(prompt_family, generated_path) VALUES(?,?)", (e["family"], e["file"]))
        n += 1
    con.commit()
    if n:
        db.log(con, "slop", f"queued {n} slop pages")
    return n


def queue_mine(con, app_id):
    app = con.execute("SELECT * FROM mine_apps WHERE id=?", (int(app_id),)).fetchone()
    if not app:
        raise ValueError("no such app")
    cur = con.execute("INSERT INTO sites(url, norm, domain, found_via, category, title, alias, found_at, priority) "
                      "VALUES(?,?,?,?,?,?,?,?,?)", (app["url"], f"mine:{app['id']}:{time.time():.3f}", harvest.domain_of(app["url"]),
                                                   "mine", f"app:{app['id']}", app["name"], app["name"], time.time(), 9))
    con.commit()
    return cur.lastrowid


def queue_mine_missing(con):
    """First capture of any app that has never been captured or queued."""
    for app in con.execute("SELECT id FROM mine_apps").fetchall():
        if not con.execute("SELECT 1 FROM sites WHERE found_via='mine' AND category=?", (f"app:{app[0]}",)).fetchone():
            queue_mine(con, app[0])


def add_app(con, name, url):
    name = (name or "").strip()[:60]
    url = harvest.clean_url(url or "")
    if not name or not url:
        raise ValueError("name and a full http(s) URL, please")
    cur = con.execute("INSERT INTO mine_apps(name, url, added_at) VALUES(?,?,?)", (name, url, time.time()))
    con.commit()
    queue_mine(con, cur.lastrowid)
    return cur.lastrowid


# ---------------- feed mixing ----------------

def rerate_candidates(con, exclude=(), limit=1):
    """Liked items whose current like is older than RERATE_DAYS (web and slop; not Mine)."""
    cutoff = time.time() - RERATE_DAYS * 86400
    ex = [int(x) for x in exclude]
    rows = con.execute(f"""SELECT * FROM ({store.CARD_SQL} WHERE s.status='captured' AND i.kind != 'mine')
                           WHERE verdict='like' AND reacted_at < ? {"AND item_id NOT IN (" + ",".join("?" * len(ex)) + ")" if ex else ""}
                           ORDER BY RANDOM() LIMIT ?""", [cutoff] + ex + [limit]).fetchall()
    return [as_rerate(r) for r in rows]


def as_rerate(r):
    d = dict(r)
    d["verdict"], d["rerate"] = None, True
    return d


def unrated_slop(con, exclude=(), limit=1):
    ex = [int(x) for x in exclude]
    return con.execute(f"""SELECT * FROM ({store.CARD_SQL} WHERE s.status='captured' AND i.kind='slop'
                           AND NOT EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id)
                           {"AND i.id NOT IN (" + ",".join("?" * len(ex)) + ")" if ex else ""}) ORDER BY RANDOM() LIMIT ?""",
                       ex + [limit]).fetchall()


def mix(con, rows, exclude=()):
    """Mix ~1 in 15 slop and ~1 in 20 rerate items into a page of feed rows, at random places."""
    rows = list(rows)
    if not rows:
        # demo mode (harvest off) has no gallery designs: show the sample pages instead, so there is
        # something to rate. They are revealed as AI-made after you react, as always.
        return list(unrated_slop(con, exclude, 24)) if not CFG["harvest"] else rows
    r = random.Random()
    n_slop = int(len(rows) / 15 + r.random())
    n_rr = int(len(rows) / 20 + r.random())
    extra = list(unrated_slop(con, exclude, n_slop)) + rerate_candidates(con, exclude, n_rr)
    for x in extra:
        rows.insert(r.randint(1, len(rows)), x)
    return rows
