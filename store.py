"""Reads and writes for your side of the board: the feed, reactions, marks, use cases, prefs.

One reaction per item is "current" (the newest row). Changing a verdict updates that row in place,
so marks stay attached; a rerate adds a new row with rerate_of set instead.
Mark coordinates are fractions of the screen image they were drawn on (x, y; plus w, h for boxes).
"""
import json, re, time

import db, harvest

CHIPS = ["colour", "type", "layout", "density", "spacing", "shape", "imagery", "motion", "copy", "vibe"]
VERDICTS = ("like", "dislike", "skip", "noted")   # noted = notes or marks, no like/dislike yet


def loads(v):
    try:
        return json.loads(v) if v else None
    except ValueError:
        return None


CARD_SQL = """
SELECT s.*, i.id AS item_id, i.kind AS kind, i.themes_json, i.created_at AS item_at,
       (SELECT r.verdict FROM reactions r WHERE r.item_id = i.id ORDER BY r.id DESC LIMIT 1) AS verdict,
       (SELECT r.id FROM reactions r WHERE r.item_id = i.id ORDER BY r.id DESC LIMIT 1) AS reaction_id,
       (SELECT r.created_at FROM reactions r WHERE r.item_id = i.id ORDER BY r.id DESC LIMIT 1) AS reacted_at,
       (SELECT COUNT(*) FROM marks m JOIN reactions r ON r.id = m.reaction_id WHERE r.item_id = i.id) AS n_marks
FROM items i JOIN sites s ON s.id = i.site_id
"""


def source_weights(con):
    """docs/sources.md: lean the feed toward sources whose designs you like, but every source keeps at
    least ~10% of the mix. Weight = 0.5 + like rate (likes / rated), smoothed with 2 imaginary 50/50 votes."""
    w = {}
    for src, likes, rated in con.execute("""SELECT s.found_via, SUM(r.verdict='like'), COUNT(*) FROM items i JOIN sites s ON s.id=i.site_id
            JOIN reactions r ON r.id = (SELECT id FROM reactions WHERE item_id=i.id ORDER BY id DESC LIMIT 1)
            WHERE i.kind='web' AND r.verdict IN ('like','dislike') GROUP BY s.found_via"""):
        w[src] = 0.5 + (likes + 1) / (rated + 2)
    return w


def feed(con, exclude=(), limit=24, theme=None):
    """Unrated items, interleaved by source so the feed stays mixed, weighted by source_weights()."""
    ex = [int(x) for x in exclude][:2000]
    q = f"""SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY found_via ORDER BY item_at DESC) AS rk FROM (
              {CARD_SQL} WHERE s.status = 'captured' AND i.kind = 'web'
              AND NOT EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id)
              {"AND i.id NOT IN (" + ",".join("?" * len(ex)) + ")" if ex else ""}
              {("AND i.themes_json NOT LIKE ?" if theme == "light" else "AND i.themes_json LIKE ?") if theme else ""}))
            ORDER BY rk, found_via LIMIT ?"""
    params = ex + ([f'%"{"dark" if theme == "light" else theme}"%'] if theme else []) + [limit * 3]
    rows = con.execute(q, params).fetchall()
    w = source_weights(con)
    # a liked source's 3rd item can come before a disliked source's 2nd; nobody drops out entirely
    rows.sort(key=lambda r: (r["rk"] / max(0.6, w.get(r["found_via"], 1.0)), r["found_via"]))
    return rows[:limit]


def board(con, verdict="like", use_case=None, limit=600):
    rows = con.execute(f"""SELECT * FROM ({CARD_SQL} WHERE s.status = 'captured' AND i.kind != 'mine') WHERE verdict = ?
                           ORDER BY reacted_at DESC LIMIT ?""", (verdict, limit)).fetchall()
    if use_case:
        keep = []
        for r in rows:
            uc = con.execute("SELECT use_cases_json FROM reactions WHERE id=?", (r["reaction_id"],)).fetchone()
            if use_case in (loads(uc[0]) or []):
                keep.append(r)
        rows = keep
    return rows


def counts(con):
    out = {v: 0 for v in VERDICTS}
    for v, n in con.execute("""SELECT verdict, COUNT(*) FROM (SELECT (SELECT r.verdict FROM reactions r WHERE
                               r.item_id = i.id ORDER BY r.id DESC LIMIT 1) AS verdict FROM items i)
                               WHERE verdict IS NOT NULL GROUP BY verdict"""):
        out[v] = n
    return out


def use_cases(con, general_only=False):
    """Taste profiles. project_id set = the profile belongs to one of the user's projects (Projects page)."""
    rows = [dict(r) for r in con.execute("""SELECT u.id, u.name, u.slug, u.project_id, a.name AS project
                                            FROM use_cases u LEFT JOIN mine_apps a ON a.id = u.project_id ORDER BY u.id""")]
    return [r for r in rows if not r["project_id"]] if general_only else rows


def add_use_case(con, name):
    name = re.sub(r"\s+", " ", name or "").strip()[:60]
    if not name:
        raise ValueError("empty name")
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "use-case"
    base, n = slug, 2
    while con.execute("SELECT 1 FROM use_cases WHERE slug=?", (slug,)).fetchone():
        slug, n = f"{base}-{n}", n + 1
    cur = con.execute("INSERT INTO use_cases(name, slug, created_at) VALUES(?,?,?)", (name, slug, time.time()))
    con.commit()
    return cur.lastrowid


def rename_use_case(con, uc_id, name):
    name = re.sub(r"\s+", " ", name or "").strip()[:60]
    if name:
        con.execute("UPDATE use_cases SET name=? WHERE id=?", (name, int(uc_id)))
        con.commit()


def get_pref(con, key, default=None):
    r = con.execute("SELECT value FROM prefs WHERE key=?", (key,)).fetchone()
    return loads(r[0]) if r else default


def set_pref(con, key, value):
    con.execute("INSERT INTO prefs(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))
    con.commit()


def current_reaction(con, item_id):
    return con.execute("SELECT * FROM reactions WHERE item_id=? ORDER BY id DESC LIMIT 1", (item_id,)).fetchone()


def react(con, item_id, verdict, use_case_ids=None, session_id=None, rerate=False):
    """Set the verdict for an item (update in place if it already has one). Returns the reaction id.
    rerate=True records a fresh answer to an old like (new row, rerate_of = the old one)."""
    if verdict not in VERDICTS:
        raise ValueError("bad verdict")
    item_id = int(item_id)
    if not con.execute("SELECT 1 FROM items WHERE id=?", (item_id,)).fetchone():
        raise ValueError("no such item")
    if use_case_ids is None:
        use_case_ids = get_pref(con, "last_use_cases", [1])
    ucs = [int(u) for u in use_case_ids]
    cur = current_reaction(con, item_id)
    if rerate and cur:
        rid = con.execute("INSERT INTO reactions(item_id, verdict, use_cases_json, just_vibe, created_at, session_id, rerate_of) "
                          "VALUES(?,?,?,?,?,?,?)", (item_id, verdict, db.j(ucs), cur["just_vibe"], time.time(), session_id,
                                                    cur["id"])).lastrowid
    elif cur:
        con.execute("UPDATE reactions SET verdict=?, use_cases_json=? WHERE id=?", (verdict, db.j(ucs), cur["id"]))
        rid = cur["id"]
    else:
        rid = con.execute("INSERT INTO reactions(item_id, verdict, use_cases_json, just_vibe, created_at, session_id) "
                          "VALUES(?,?,?,?,?,?)", (item_id, verdict, db.j(ucs), 0, time.time(), session_id)).lastrowid
    if verdict != "skip":
        set_pref(con, "last_use_cases", ucs)
    con.commit()
    return rid


def ensure_reaction(con, item_id):
    """The item's current reaction, creating a 'noted' one if you write or mark before choosing a verdict."""
    cur = current_reaction(con, int(item_id))
    if cur:
        return cur["id"]
    return react(con, item_id, "noted")


def unreact(con, item_id):
    """Take a verdict back. If notes or marks remain, the design stays 'noted'; otherwise it goes back to unrated."""
    cur = current_reaction(con, int(item_id))
    if not cur:
        return None
    has_marks = con.execute("SELECT 1 FROM marks WHERE reaction_id=?", (cur["id"],)).fetchone()
    if (cur["note"] or "").strip() or (loads(cur["chips_json"]) or []) or has_marks:
        con.execute("UPDATE reactions SET verdict='noted' WHERE id=?", (cur["id"],))
        con.commit()
        return "noted"
    con.execute("DELETE FROM reactions WHERE id=?", (cur["id"],))
    con.commit()
    return None


def set_note(con, item_id, note=None, chips=None):
    rid = ensure_reaction(con, item_id)
    if note is not None:
        con.execute("UPDATE reactions SET note=? WHERE id=?", ((note or "")[:4000], rid))
    if chips is not None:
        con.execute("UPDATE reactions SET chips_json=? WHERE id=?", (db.j([c for c in chips if c in CHIPS]), rid))
    con.commit()
    return rid


def set_use_cases(con, reaction_id, use_case_ids):
    ucs = [int(u) for u in use_case_ids]
    con.execute("UPDATE reactions SET use_cases_json=? WHERE id=?", (db.j(ucs), int(reaction_id)))
    set_pref(con, "last_use_cases", ucs)
    con.commit()


def set_vibe(con, reaction_id, on=True):
    con.execute("UPDATE reactions SET just_vibe=? WHERE id=?", (1 if on else 0, int(reaction_id)))
    con.commit()


def _clean_mark(m):
    out = {}
    for k in ("x", "y", "w", "h"):
        if m.get(k) is not None:
            out[k] = max(0.0, min(1.0, float(m[k])))
    if "polarity" in m:
        out["polarity"] = "dislike" if m["polarity"] == "dislike" else "like"
    if "scope" in m:
        out["scope"] = "rule" if m["scope"] == "rule" else "this"
    if "chips" in m:
        out["chips_json"] = db.j([c for c in m["chips"] if c in CHIPS])
    if "note" in m:
        out["note"] = (m["note"] or "")[:2000]
    return out


def add_mark(con, m):
    """m: reaction_id, capture_id, screen, type, x, y[, w, h], polarity, chips, note, scope, inspiration."""
    rid = int(m["reaction_id"])
    if not con.execute("SELECT 1 FROM reactions WHERE id=?", (rid,)).fetchone():
        raise ValueError("no such reaction")
    t = "box" if m.get("type") == "box" else "pin"
    f = _clean_mark(m)
    insp = 1 if m.get("inspiration") else 0
    if m.get("inspiration") is None:
        # the first mark on a liked design is its One Inspiration (you can move the star in the editor)
        rv = con.execute("SELECT verdict FROM reactions WHERE id=?", (rid,)).fetchone()
        insp = 1 if rv and rv[0] == "like" and not con.execute(
            "SELECT 1 FROM marks WHERE reaction_id=? AND inspiration=1", (rid,)).fetchone() else 0
    if insp:     # only one One Inspiration per reaction
        con.execute("UPDATE marks SET inspiration=0 WHERE reaction_id=?", (rid,))
    cur = con.execute(
        "INSERT INTO marks(reaction_id, capture_id, screen, type, x, y, w, h, polarity, chips_json, note, scope, "
        "inspiration, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, int(m["capture_id"]), int(m.get("screen") or 0), t, f.get("x"), f.get("y"), f.get("w"), f.get("h"),
         f.get("polarity", "like"), f.get("chips_json", "[]"), f.get("note", ""), f.get("scope", "this"), insp,
         time.time()))
    if insp:
        con.execute("UPDATE reactions SET just_vibe=0 WHERE id=?", (rid,))
    con.commit()
    return cur.lastrowid


def update_mark(con, mark_id, m):
    if "inspiration" in m:
        rid = con.execute("SELECT reaction_id FROM marks WHERE id=?", (int(mark_id),)).fetchone()
        if rid and m["inspiration"]:
            con.execute("UPDATE marks SET inspiration=0 WHERE reaction_id=?", (rid[0],))
        con.execute("UPDATE marks SET inspiration=? WHERE id=?", (1 if m["inspiration"] else 0, int(mark_id)))
        con.commit()
    f = _clean_mark(m)
    if f:
        con.execute(f"UPDATE marks SET {', '.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), int(mark_id)))
        con.commit()


def delete_mark(con, mark_id):
    con.execute("DELETE FROM marks WHERE id=?", (int(mark_id),))
    con.commit()


def marks_for(con, reaction_id):
    """Marks of a reaction and of the reactions it rerated (marks survive a rerate)."""
    ids, rid = [], reaction_id
    while rid and len(ids) < 20:
        ids.append(rid)
        r = con.execute("SELECT rerate_of FROM reactions WHERE id=?", (rid,)).fetchone()
        rid = r[0] if r else None
    out = []
    for r in con.execute(f"SELECT * FROM marks WHERE reaction_id IN ({','.join('?' * len(ids))}) ORDER BY id", ids):
        d = dict(r)
        d["chips"] = loads(d.pop("chips_json")) or []
        out.append(d)
    return out


def screens_of(c):
    """Screens of one capture as image URLs (old captures only have a first screen)."""
    sc = loads(c["screens_json"]) if "screens_json" in c.keys() else None
    if not sc:
        sc = [{"path": c["first_screen_path"], "y": 0}] if c["first_screen_path"] else []
    v = int(c["captured_at"] or 0)              # cache-buster: a recapture reuses file names
    return [{"src": f"/img/{s['path']}?v={v}", "y": s.get("y", 0)} for s in sc if s.get("path")]


def site_caps(con, site_id):
    """{'desktop': row, 'phone': row, 'desktop-dark': row, ...} with style columns joined."""
    caps = {}
    for c in con.execute("SELECT c.*, s.fonts_json, s.palette_json, s.density_json, s.radius_json, "
                         "s.type_scale_json, s.spacing_json, s.pixel_palette_json FROM captures c "
                         "LEFT JOIN styles s ON s.capture_id = c.id WHERE c.site_id=?", (site_id,)):
        caps[c["viewport"] + ("-dark" if c["scheme"] == "dark" else "")] = c
    return caps


def site_json(con, site_id):
    """Everything the viewer needs for one site, including your reaction and marks."""
    s = con.execute("SELECT s.*, i.id AS item_id, i.kind AS kind, i.themes_json FROM sites s LEFT JOIN items i ON i.site_id = s.id "
                    "WHERE s.id=? ORDER BY i.id DESC LIMIT 1", (site_id,)).fetchone()
    if not s:
        return None
    caps = site_caps(con, site_id)
    views = {k: {"capture_id": c["id"], "ratio": (1440 / 900) if k.startswith("desktop") else (390 / 844),
                 "screens": screens_of(c)} for k, c in caps.items()}
    d = caps.get("desktop")
    facts = {}
    if d:
        facts = {"fonts": loads(d["fonts_json"]), "palette": loads(d["palette_json"]),
                 "type": loads(d["type_scale_json"]), "radius": loads(d["radius_json"]),
                 "density": loads(d["density_json"]), "pixels": loads(d["pixel_palette_json"])}
    reaction, marks = None, []
    if s["item_id"]:
        r = current_reaction(con, s["item_id"])
        if r:
            reaction = {"id": r["id"], "verdict": r["verdict"], "use_cases": loads(r["use_cases_json"]) or [],
                        "just_vibe": bool(r["just_vibe"]), "note": r["note"] or "", "chips": loads(r["chips_json"]) or []}
            marks = marks_for(con, r["id"])
    kind = s["kind"] or "web"
    url = s["final_url"] or s["url"]
    out = {"id": s["id"], "item_id": s["item_id"], "kind": kind, "host": s["alias"] or harvest.domain_of(url),
           "url": url, "title": s["title"], "source": s["found_via"],
           "category": s["category"], "ref": s["found_ref"], "themes": loads(s["themes_json"]) or {},
            "views": views, "facts": facts, "reaction": reaction, "marks": marks,
            "use_cases": use_cases(con), "last_use_cases": get_pref(con, "last_use_cases", [1]), "chips": CHIPS}
    if kind == "slop":
        if reaction:      # revealed
            out.update(source="slop set", ref=None, url="/slop/" + url.rsplit("/", 1)[-1], revealed=f"AI-made · {s['category']} page")
        else:             # still disguised: no source, no link that would give it away
            import extras
            out.update(source=extras.disguise(s["id"]), category=None, ref=None, url="")
    if kind == "mine":
        out.update(source="mine", ref=None)
    return out


def similar(con, site_id, k=6):
    """"More like this": captured web designs closest in measured style (no AI): same light/dark, heading font or
    class, density, button corners, accent hue, plus shared theme tags. Returns site rows (best first)."""
    import patterns
    me = con.execute("SELECT i.id, i.themes_json FROM items i WHERE i.site_id=?", (int(site_id),)).fetchone()
    if not me:
        return []
    pool = con.execute("""SELECT i.id, i.site_id, i.themes_json FROM items i JOIN sites s ON s.id = i.site_id
                          WHERE s.status='captured' AND i.kind='web' AND i.site_id != ?""", (int(site_id),)).fetchall()
    st = patterns.styles_for(con, [me[0]] + [p[0] for p in pool])
    a = st.get(me[0])
    if not a:
        return []
    ta = set(sum(((loads(me[1]) or {}).get(x) or [] for x in ("feel", "parts")), []))

    def corner(s):
        c = s["radius"].get("controls") or {}
        if not c:
            return None
        return "pill" if (c.get("pill_share") or 0) > .5 else ("sharp" if (c.get("median") or 0) <= 4 else "round")

    def hue(s):
        h = (s["palette"].get("accent_hues") or [None])[0]
        return None if h is None else int(h // 30)
    scored = []
    for iid, sid, tj in pool:
        b = st.get(iid)
        if not b:
            continue
        sc = 0.0
        sc += 2 if a["palette"].get("scheme") == b["palette"].get("scheme") else 0
        sc += 2 if a["fonts"].get("heading") and a["fonts"].get("heading") == b["fonts"].get("heading") else 0
        sc += 1.5 if a["fonts"].get("heading_class") == b["fonts"].get("heading_class") else 0
        sc += 1 if a["density"].get("bucket") == b["density"].get("bucket") else 0
        sc += 1 if corner(a) and corner(a) == corner(b) else 0
        sc += 1 if hue(a) is not None and hue(a) == hue(b) else 0
        tb = set(sum(((loads(tj) or {}).get(x) or [] for x in ("feel", "parts")), []))
        sc += 0.5 * len(ta & tb)
        scored.append((sc, sid))
    scored.sort(reverse=True)
    return [sid for _, sid in scored[:k]]
