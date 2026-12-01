"""Storage: one SQLite file (WAL) plus image files under data/.

Every connection is short-lived and per-thread; SQLite's own
locking plus WAL lets the capture worker write while the web server reads.
Mark/box coordinates and part bounding boxes are stored as fractions of the image size
so they survive resizing.
"""
import json, os, sqlite3, time

HERE = os.path.dirname(os.path.abspath(__file__))
from config import CFG
DATA = CFG["data_dir"]
CAPS = os.path.join(DATA, "captures")
DB_PATH = os.path.join(DATA, "board.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY,            -- e.g. 'httpster', 'hn-show'
  kind TEXT NOT NULL,             -- gallery | community | appui | seed
  url TEXT NOT NULL,
  last_checked REAL, ok_count INTEGER DEFAULT 0, fail_count INTEGER DEFAULT 0,
  consecutive_fails INTEGER DEFAULT 0, paused_until REAL, last_error TEXT
);
CREATE TABLE IF NOT EXISTS sites(
  id INTEGER PRIMARY KEY,
  url TEXT NOT NULL,              -- URL as the source gave it (ref params stripped)
  norm TEXT UNIQUE NOT NULL,      -- dedupe key: host without www + path, no query
  domain TEXT NOT NULL,
  found_via TEXT NOT NULL,        -- source id
  found_ref TEXT,                 -- page on the source that listed it
  category TEXT,                  -- gallery category/tag when the source gives one
  title TEXT,
  final_url TEXT,                 -- after redirects
  found_at REAL NOT NULL,
  priority INTEGER DEFAULT 0,     -- higher first (later: "more like this" uses this)
  status TEXT NOT NULL DEFAULT 'queued',  -- queued|capturing|captured|failed|blocked|dupe|junk
  fail_reason TEXT,
  attempts INTEGER DEFAULT 0,
  captured_at REAL
);
CREATE INDEX IF NOT EXISTS sites_status ON sites(status, priority, found_at);
CREATE INDEX IF NOT EXISTS sites_domain ON sites(domain);
CREATE TABLE IF NOT EXISTS captures(
  id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id),
  viewport TEXT NOT NULL,         -- desktop | phone
  scheme TEXT NOT NULL,           -- light | dark
  first_screen_path TEXT, full_page_path TEXT,   -- relative to data/
  width INTEGER, height INTEGER,  -- CSS px of the full-page capture
  full_height_px INTEGER,         -- image px of the full-page file
  page_height INTEGER,            -- real document height (CSS px) before the cap
  phash TEXT,                     -- 64-bit hex, of the first screen
  captured_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS captures_site ON captures(site_id);
CREATE TABLE IF NOT EXISTS styles(
  capture_id INTEGER PRIMARY KEY REFERENCES captures(id),
  fonts_json TEXT, type_scale_json TEXT, palette_json TEXT, radius_json TEXT,
  spacing_json TEXT, density_json TEXT, pixel_palette_json TEXT
);
CREATE TABLE IF NOT EXISTS parts(
  id INTEGER PRIMARY KEY,
  capture_id INTEGER NOT NULL REFERENCES captures(id),
  kind TEXT NOT NULL,             -- header|nav|hero|section|table|form|cards|footer|search|pricing
  bbox TEXT NOT NULL,             -- JSON [x,y,w,h] as fractions of the full-page image
  crop_path TEXT,                 -- made lazily, once you react to the page
  auto INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS parts_capture ON parts(capture_id);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  site_id INTEGER, slop_id INTEGER, mine_id INTEGER,
  kind TEXT NOT NULL,             -- web | slop | mine
  themes_json TEXT,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS items_site ON items(site_id);
CREATE TABLE IF NOT EXISTS reactions(
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  verdict TEXT NOT NULL,          -- like | dislike | skip
  use_cases_json TEXT, just_vibe INTEGER DEFAULT 0,
  created_at REAL NOT NULL, rerate_of INTEGER
);
CREATE INDEX IF NOT EXISTS reactions_item ON reactions(item_id);
CREATE TABLE IF NOT EXISTS marks(
  id INTEGER PRIMARY KEY,
  reaction_id INTEGER NOT NULL REFERENCES reactions(id),
  capture_id INTEGER NOT NULL REFERENCES captures(id),
  type TEXT NOT NULL,             -- pin | box
  x REAL, y REAL, w REAL, h REAL, -- fractions of the image
  polarity TEXT DEFAULT 'like',
  chips_json TEXT, note TEXT, scope TEXT DEFAULT 'this', crop_path TEXT
);
CREATE TABLE IF NOT EXISTS use_cases(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS rules(
  id INTEGER PRIMARY KEY, use_case_id INTEGER, statement TEXT NOT NULL,
  kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'proposed',
  evidence_json TEXT, confidence REAL, source TEXT, created_at REAL NOT NULL, decided_at REAL
);
CREATE TABLE IF NOT EXISTS slop(
  id INTEGER PRIMARY KEY, prompt_family TEXT, generated_path TEXT, captured_ids TEXT
);
CREATE TABLE IF NOT EXISTS events(              -- worker log, newest shown on the status page
  id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, msg TEXT NOT NULL
);
"""


def connect():
    os.makedirs(CAPS, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init():
    con = connect()
    con.executescript(SCHEMA)
    # migrations (columns added after the first build)
    cols = {r[1] for r in con.execute("PRAGMA table_info(captures)")}
    if "screens_json" not in cols:   # 2026-11-08: [{path, y}] per scrolled screen, replaces full_page_path
        con.execute("ALTER TABLE captures ADD COLUMN screens_json TEXT")
    mcols = {r[1] for r in con.execute("PRAGMA table_info(marks)")}
    for col, decl in (("screen", "INTEGER DEFAULT 0"),        # which scrolled screen of the capture
                      ("inspiration", "INTEGER DEFAULT 0"),   # the One Inspiration pin
                      ("created_at", "REAL")):
        if col not in mcols:
            con.execute(f"ALTER TABLE marks ADD COLUMN {col} {decl}")
    rcols = {r[1] for r in con.execute("PRAGMA table_info(reactions)")}
    if "session_id" not in rcols:
        con.execute("ALTER TABLE reactions ADD COLUMN session_id INTEGER")
    con.execute("CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY, value TEXT)")
    scols = {r[1] for r in con.execute("PRAGMA table_info(sites)")}
    if "alias" not in scols:   # display name for slop pages (disguised until reacted) and the user's own apps
        con.execute("ALTER TABLE sites ADD COLUMN alias TEXT")
    # Projects: the user's own apps (table keeps its first name, mine_apps). Nothing is seeded: a user adds or
    # imports their own (projects.json, see projects.py).
    con.execute("""CREATE TABLE IF NOT EXISTS mine_apps(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, added_at REAL NOT NULL)""")
    acols = {r[1] for r in con.execute("PRAGMA table_info(mine_apps)")}
    for col, decl in (("description", "TEXT"), ("profile_id", "INTEGER")):
        if col not in acols:
            con.execute(f"ALTER TABLE mine_apps ADD COLUMN {col} {decl}")
    ucols = {r[1] for r in con.execute("PRAGMA table_info(use_cases)")}
    if "project_id" not in ucols:   # a profile that belongs to one project (shown on Projects, not on Sessions)
        con.execute("ALTER TABLE use_cases ADD COLUMN project_id INTEGER")
    rcols2 = {r[1] for r in con.execute("PRAGMA table_info(reactions)")}
    for col in ("note", "chips_json"):   # notes first: a note and topic chips for the whole design
        if col not in rcols2:
            con.execute(f"ALTER TABLE reactions ADD COLUMN {col} TEXT")
    con.execute("""CREATE TABLE IF NOT EXISTS sessions(
        id INTEGER PRIMARY KEY, theme TEXT NOT NULL, kind TEXT NOT NULL, use_case_id INTEGER,
        item_ids_json TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL)""")
    if not con.execute("SELECT 1 FROM use_cases LIMIT 1").fetchone():
        # a generic starting set for any user; project-specific profiles are made on the Projects page
        for name, slug in (("General", "general"), ("Tools and Dashboards", "tools-and-dashboards"),
                           ("Landing Pages", "landing-pages"), ("Personal Sites", "personal-sites")):
            con.execute("INSERT INTO use_cases(name, slug, created_at) VALUES(?,?,?)", (name, slug, time.time()))
    con.commit()
    return con


def log(con, kind, msg):
    """Write to the events table and stdout (stdout goes to board.log)."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"), kind, msg, flush=True)
    con.execute("INSERT INTO events(at, kind, msg) VALUES(?,?,?)", (time.time(), kind, msg[:500]))
    con.execute("DELETE FROM events WHERE id < (SELECT MAX(id) - 2000 FROM events)")
    con.commit()


def j(v):
    return json.dumps(v, separators=(",", ":"), ensure_ascii=False)


def unrated_count(con):
    """Web items with no reaction yet: the buffer the feed draws from.
    Slop and Mine items don't count; they aren't what the worker refills."""
    return con.execute(
        "SELECT COUNT(*) FROM items i WHERE i.kind = 'web' AND NOT EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id)"
    ).fetchone()[0]


def disk_bytes():
    total = 0
    for root, _, files in os.walk(DATA):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total
