"""Focused sessions, collection progress and use cases.

A session is up to 12 waiting designs from one theme, rated in place, then a summary card: what you
liked, the progress it added, and one pattern spotted (patterns.spot) with yes / no.
Progress = designs you have liked or disliked for a use case that carry the theme. No points or streaks:
progress means coverage. Themes come from capture.guess_themes (rough; your chips correct them later).
"""
import html, json, time

import random

import db, extras, patterns, store

E = html.escape
SESSION_SIZE = 12

# slug -> (label, target). Parts = what a screen has; Feel = what a screen is.
PARTS = {"data-tables": ("Tables", 10), "forms-and-settings": ("Forms and Settings", 10),
         "search-and-filters": ("Search and Filters", 10), "cards-and-lists": ("Cards and Lists", 10),
         "navigation": ("Navigation", 10), "hero": ("Top of Page", 10), "pricing": ("Pricing", 6), "footers": ("Footers", 8)}
FEEL = {"dark": ("Dark", 8), "dense-data": ("Dense Data", 8), "editorial": ("Editorial, Type-Led", 8),
        "minimal": ("Minimal", 8), "colourful": ("Colourful", 8), "playful": ("Playful", 8), "retro": ("Retro / Mono", 8)}
ALL = {**PARTS, **FEEL}
SPECIAL = {"slop-hunt": "Slop Hunt", "rerate": "Still Like These?"}


def label(theme):
    return SPECIAL.get(theme) or ALL.get(theme, (theme, 8))[0]


def item_themes(row):
    t = store.loads(row) or {}
    return set((t.get("parts") or []) + (t.get("feel") or []))


def progress(con, uc_id):
    """{theme: {done, target, waiting}} for one use case."""
    done = {t: 0 for t in ALL}
    for (tj,) in con.execute("""SELECT i.themes_json FROM items i
            JOIN reactions r ON r.id = (SELECT id FROM reactions WHERE item_id = i.id ORDER BY id DESC LIMIT 1)
            WHERE i.kind = 'web' AND r.verdict IN ('like', 'dislike') AND EXISTS (SELECT 1 FROM json_each(r.use_cases_json) WHERE value = ?)""",
                             (uc_id,)):
        for t in item_themes(tj):
            if t in done:
                done[t] += 1
    waiting = {t: 0 for t in ALL}
    for (tj,) in con.execute("""SELECT i.themes_json FROM items i JOIN sites s ON s.id = i.site_id
            WHERE s.status = 'captured' AND NOT EXISTS (SELECT 1 FROM reactions r WHERE r.item_id = i.id)"""):
        for t in item_themes(tj):
            if t in waiting:
                waiting[t] += 1
    return {t: {"done": done[t], "target": ALL[t][1], "waiting": waiting[t]} for t in ALL}


def next_theme(prog):
    """The emptiest theme (lowest done/target) that has enough designs waiting."""
    ok = [t for t, p in prog.items() if p["waiting"] >= 4]
    return min(ok, key=lambda t: (prog[t]["done"] / prog[t]["target"], -prog[t]["waiting"])) if ok else None


def special_ready(con):
    """How many items each special session could use right now."""
    slop = len(extras.unrated_slop(con, (), 5))
    web = len(store.feed(con, (), 5))
    rr = len(extras.rerate_candidates(con, (), 12))
    return {"slop-hunt": min(slop, web), "rerate": rr}


def start(con, theme, uc_id):
    if theme == "slop-hunt":
        # 10 items, half slop, "spot the AI ones"
        rows = list(extras.unrated_slop(con, (), 5)) + list(store.feed(con, (), 5))
        if len(rows) < 8:
            raise ValueError("not enough unrated slop pages captured yet")
        random.shuffle(rows)
        kind = "slop-hunt"
    elif theme == "rerate":
        rows = extras.rerate_candidates(con, (), SESSION_SIZE)
        if len(rows) < 4:
            raise ValueError(f"needs at least 4 likes older than {extras.RERATE_DAYS} days")
        kind = "rerate"
    elif theme in ALL:
        rows = store.feed(con, (), SESSION_SIZE, theme)
        if len(rows) < 4:
            raise ValueError("not enough designs waiting for this theme yet")
        kind = "parts" if theme in PARTS else "feel"
    else:
        raise ValueError("unknown theme")
    ids = [r["item_id"] for r in rows]
    cur = con.execute("INSERT INTO sessions(theme, kind, use_case_id, item_ids_json, started_at) VALUES(?,?,?,?,?)",
                      (theme, kind, int(uc_id), json.dumps(ids), time.time()))
    con.commit()
    return cur.lastrowid


def get(con, sid):
    return con.execute("SELECT * FROM sessions WHERE id=?", (int(sid),)).fetchone()


def session_rows(con, s):
    ids = json.loads(s["item_ids_json"])
    q = ",".join("?" * len(ids))
    rows = {r["item_id"]: r for r in con.execute(f"SELECT * FROM ({store.CARD_SQL} WHERE i.id IN ({q}))", ids)}
    out = [rows[i] for i in ids if i in rows]
    if s["kind"] == "rerate":
        # show each old like as unanswered until it's answered in this session
        fixed = []
        for r in out:
            d = extras.as_rerate(r)
            now = con.execute("SELECT verdict FROM reactions WHERE item_id=? AND session_id=? ORDER BY id DESC LIMIT 1",
                              (r["item_id"], s["id"])).fetchone()
            if now:
                d["verdict"], d["rerate"] = now[0], False
            fixed.append(d)
        out = fixed
    return out


def slop_score(con):
    """All-time: slop pages you disliked (spotted) out of slop pages you rated, plus false alarms."""
    r = con.execute("""SELECT i.kind, r.verdict FROM items i
                       JOIN reactions r ON r.id = (SELECT id FROM reactions WHERE item_id = i.id ORDER BY id DESC LIMIT 1)
                       WHERE i.kind IN ('slop', 'web') AND r.verdict IN ('like', 'dislike')""").fetchall()
    slop = [v for k, v in r if k == "slop"]
    return {"spotted": sum(v == "dislike" for v in slop), "slop_rated": len(slop)}


def uc_name(con, uc_id):
    r = con.execute("SELECT name FROM use_cases WHERE id=?", (uc_id,)).fetchone()
    return r[0] if r else "General"


# ---------------- pages ----------------

THEME_HINTS = {"data-tables": "rows and columns of data", "forms-and-settings": "inputs, toggles, settings screens",
               "search-and-filters": "search boxes and filters", "cards-and-lists": "grids of cards, lists of items",
               "navigation": "menus, headers, sidebars", "hero": "the first screen people see", "pricing": "plans and prices",
               "footers": "the bottom of the page", "dark": "dark backgrounds", "dense-data": "lots on one screen",
               "editorial": "type-led, magazine-like", "minimal": "few elements, lots of space", "colourful": "bold, many colours",
               "playful": "rounded, bright, fun", "retro": "monospace, old-computer feel"}


def waiting_thumbs(con, theme, k=3, used=None):
    """Up to k first screens waiting in this theme, skipping sites another tile already shows (variety)."""
    out = []
    used = used if used is not None else set()
    for r in store.feed(con, (), 24, theme):
        if len(out) >= k or r["id"] in used:
            continue
        used.add(r["id"])
        c = store.site_caps(con, r["id"]).get("desktop")
        if c:
            out.append(f'<img src="/img/{E(c["first_screen_path"])}?v={int(c["captured_at"] or 0)}" alt="" loading="lazy">')
    return "".join(out)


def sessions_body(con, q):
    ucs = store.use_cases(con)
    general = [u for u in ucs if not u["project_id"]]
    last = (store.get_pref(con, "last_use_cases", [1]) or [1])[0]
    uc = int(q["uc"]) if (q.get("uc") or "").isdigit() else (last if any(u["id"] == last for u in general) else general[0]["id"] if general else 1)
    cur = next((u for u in ucs if u["id"] == uc), None) or (general[0] if general else {"id": 1, "name": "General", "project": None, "project_id": None})
    prog = progress(con, uc)
    nxt = next_theme(prog)
    shown = set()

    def tile(t):
        p = prog[t]
        pct = min(100, round(100 * p["done"] / p["target"]))
        can = p["waiting"] >= 4
        return (f'<article class="ttile{"" if can else " off"}"><div class="tthumbs">{waiting_thumbs(con, t, 3, shown) if can else ""}</div>'
                f'<div class="tbody"><div class="tname"><b>{E(label(t))}</b><span class="mono pn">{p["done"]}/{p["target"]}</span></div>'
                f'<p class="dim">{E(THEME_HINTS.get(t, ""))}</p><div class="bar"><i style="width:{pct}%"></i></div>'
                f'<div class="tfoot"><span class="dim mono">{p["waiting"]} waiting</span>'
                + (f'<button class="btn" data-start="{t}">Start</button>' if can else '<span class="dim mono">capturing…</span>') + '</div></div></article>')

    ready = special_ready(con)
    sc = slop_score(con)
    special = (f'<article class="ttile wide"><div class="tbody"><div class="tname"><b>Slop Hunt</b><span class="mono pn">{sc["spotted"]}/{sc["slop_rated"]} spotted</span></div>'
               f'<p class="dim">10 designs, half of them made by AI on purpose. Dislike the ones you think are AI; the answers come at the end.</p>'
               f'<div class="tfoot"><span></span>' + (f'<button class="btn" data-start="slop-hunt">Start</button>' if ready["slop-hunt"] >= 4 else '<span class="dim mono">capturing…</span>') + '</div></div></article>'
               f'<article class="ttile wide"><div class="tbody"><div class="tname"><b>Still Like These?</b><span class="mono pn">{ready["rerate"]} ready</span></div>'
               f'<p class="dim">Likes older than {extras.RERATE_DAYS} days, asked again. Answers that hold make rules stronger; changes are kept as history.</p>'
               f'<div class="tfoot"><span></span>' + (f'<button class="btn" data-start="rerate">Start</button>' if ready["rerate"] >= 4 else '<span class="dim mono">none old enough yet</span>') + '</div></div></article>')
    chips = "".join(f'<a class="chip{" on" if u["id"] == uc else ""}" href="/?view=sessions&uc={u["id"]}">{E(u["name"])}</a>' for u in general)
    if cur.get("project_id"):
        chips += f'<a class="chip on" href="/?view=sessions&uc={uc}">{E(cur["name"])} · project</a>'

    def rated(uid):
        return con.execute("""SELECT COUNT(*) FROM reactions r WHERE r.verdict IN ('like','dislike')
                              AND EXISTS (SELECT 1 FROM json_each(r.use_cases_json) WHERE value = ?)""", (uid,)).fetchone()[0]
    prof_tiles = "".join(
        f'<article class="ptile{" on" if u["id"] == uc else ""}"><a href="/?view=sessions&uc={u["id"]}"><b>{E(u["name"])}</b></a>'
        f'<span class="dim mono">{rated(u["id"])} rated · {con.execute("SELECT COUNT(*) FROM rules WHERE status=? AND use_case_id=?", ("confirmed", u["id"])).fetchone()[0]} rules</span>'
        f'<span class="pact"><a class="linkbtn" href="/?view=taste&uc={u["id"]}">taste</a><button class="linkbtn" data-rename="{u["id"]}" data-name="{E(u["name"])}">Rename</button></span></article>'
        for u in general)
    recent = con.execute("SELECT * FROM sessions ORDER BY id DESC LIMIT 8").fetchall()
    rec = "".join(f'<a class="rec" href="/?view=session&id={r["id"]}{"&summary=1" if r["ended_at"] else ""}"><b>{E(label(r["theme"]))}</b>'
                  f'<span class="dim mono">{E(uc_name(con, r["use_case_id"]))} · {"done" if r["ended_at"] else "open"}</span></a>' for r in recent)
    proj_note = f' <span class="dim">· project {E(cur["project"])}</span>' if cur.get("project") else ""
    return f"""
<div class="shero">
  <div><h1>Sessions</h1><p class="dim">Rate about 12 designs from one theme, then see what you liked and what pattern it found.
    Each rating counts for the taste profile you pick here.</p></div>
  <div class="scta">{f'<button class="btn primary big" data-start="{nxt}">Next Session: {E(label(nxt))}</button><span class="dim mono">the emptiest theme for {E(cur["name"])}</span>' if nxt else '<span class="dim">The worker is still capturing; themes open up as designs arrive.</span>'}</div>
</div>
<nav class="subnav"><span class="lab">Counts For</span>{chips}{proj_note}</nav>
<h2 class="sect">Parts <span class="dim">what a screen has</span></h2>
<div class="tgrid2">{''.join(tile(t) for t in PARTS)}</div>
<h2 class="sect">Feel <span class="dim">what a screen is</span></h2>
<div class="tgrid2">{''.join(tile(t) for t in FEEL)}</div>
<h2 class="sect">Always Available</h2>
<div class="tgrid2">{special}</div>
<h2 class="sect">Taste Profiles <button class="btn" data-newuc="1">+ New Profile</button></h2>
<div class="pgrid2">{prof_tiles}</div>
{f'<h2 class="sect">Recent Sessions</h2><div class="recs2">{rec}</div>' if rec else ''}
<p class="dim small0" style="margin-top:18px">Themes are guessed from each page's structure and style, so a few designs will be off-theme. Project profiles live on the Projects page.</p>
<script>const SESS_UC = {uc};</script>"""


def session_body_factory(sid, summary):
    def body(con):
        import ui
        s = get(con, sid)
        if not s:
            return '<p class="empty-feed">No such session.</p>'
        rows = session_rows(con, s)
        rated = sum(1 for r in rows if r["verdict"])
        title = f'{E(label(s["theme"]))} <span class="dim">for {E(uc_name(con, s["use_case_id"]))}</span>'
        intro = {"slop-hunt": '<p class="hint">Half of these were made by AI on purpose. <b>Dislike the ones you think are AI</b>; like or skip the rest. The answers come at the end.</p>',
                 "rerate": '<p class="hint">You liked these a while ago. Still like them? A like that holds makes the rules it supports stronger; a change is kept as history.</p>'}.get(s["kind"], "")
        if not summary:
            return f"""{intro}
<div class="shead"><h1>{title}</h1><span class="mono amber" id="sessprog" data-total="{len(rows)}">{rated} of {len(rows)} rated</span>
  <span class="grow"></span><a class="btn primary" href="/?view=session&id={s['id']}&summary=1">Finish Session ›</a></div>
<div class="grid" data-session="{s['id']}">{ui.cards_html(con, rows, act=True)}</div>"""
        return summary_html(con, s, rows, title)
    return body


def summary_html(con, s, rows, title):
    import ui
    if not s["ended_at"]:
        con.execute("UPDATE sessions SET ended_at=? WHERE id=?", (time.time(), s["id"]))
        con.commit()
    if s["kind"] == "slop-hunt":
        return hunt_summary(con, s, rows, title)
    if s["kind"] == "rerate":
        if not s["ended_at"]:
            con.execute("UPDATE sessions SET ended_at=? WHERE id=?", (time.time(), s["id"]))
            con.commit()
        kept = sum(1 for r in rows if r["verdict"] == "like")
        changed = sum(1 for r in rows if r["verdict"] in ("dislike", "skip"))
        return (f'<div class="shead"><h1>{title}</h1><span class="grow"></span><a class="btn" href="/?view=sessions">Back to Sessions</a></div>'
                f'<section class="panel summary"><div class="sumgrid"><div><h3>Still Liked</h3><p class="big mono"><span class="v-like">{kept}</span></p></div>'
                f'<div><h3>Changed Your Mind</h3><p class="big mono">{changed}</p><p class="dim">kept as history, not deleted</p></div></div>'
                f'<p class="dim">Unanswered: {len(rows) - kept - changed}.</p></section><div class="grid" style="display:none">{ui.cards_html(con, rows)}</div>')
    liked = [r for r in rows if r["verdict"] == "like"]
    dis = sum(1 for r in rows if r["verdict"] == "dislike")
    skip = sum(1 for r in rows if r["verdict"] == "skip")
    p = progress(con, s["use_case_id"])[s["theme"]]
    added = sum(1 for r in rows if r["verdict"] in ("like", "dislike"))
    pat = patterns.spot(con, [r["item_id"] for r in liked])
    rule_done = con.execute("SELECT status FROM rules WHERE source=? LIMIT 1", (f"session:{s['id']}",)).fetchone()
    pat_html = '<p class="dim">No clear pattern in this session’s likes (it needs at least 3 likes that share something unusual).</p>'
    if pat:
        stmt = f"Prefer {pat['words']}"
        why = (f"{pat['n']} of your {pat['of']} likes here have {pat['words']} "
               f"(versus {round(pat['base'] * 100)}% of everything captured).")
        if rule_done:
            pat_html = f'<p><b>{E(why)}</b></p><p class="dim">You answered: {E(rule_done[0])}.</p>'
        else:
            ev = json.dumps({"items": pat["items"], "n": pat["n"], "of": pat["of"], "base": round(pat["base"], 3), "feature": pat["feature"]})
            pat_html = (f'<p><b>{E(why)}</b></p><p>Make “{E(stmt)}” a rule for {E(uc_name(con, s["use_case_id"]))}?</p>'
                        f'<div class="row" id="patq" data-session="{s["id"]}" data-uc="{s["use_case_id"]}" data-stmt="{E(stmt)}" data-ev="{E(ev)}">'
                        f'<button class="btn primary" data-ans="confirmed">Yes, a Rule</button><button class="btn" data-ans="rejected">No</button></div>')
    thumbs = "".join(f'<a class="shot thumb" href="#site-{r["id"]}" data-id="{r["id"]}"><img src="/img/{E(c["first_screen_path"])}?v={int(c["captured_at"] or 0)}" alt=""></a>'
                     for r in liked for c in [store.site_caps(con, r["id"]).get("desktop")] if c)
    return f"""
<div class="shead"><h1>{title}</h1><span class="mono amber">session finished</span><span class="grow"></span>
  <a class="btn" href="/?view=sessions&uc={s['use_case_id']}">Back to Sessions</a></div>
<section class="panel summary">
  <div class="sumgrid">
    <div><h3>You Rated</h3><p class="big mono"><span class="v-like">{len(liked)}</span> liked · {dis} disliked · {skip} skipped</p></div>
    <div><h3>Progress</h3><p class="big mono">{E(label(s['theme']))} {p['done']}/{p['target']}</p><p class="dim">+{added} from this session</p></div>
  </div>
  <h3>Pattern Spotted</h3>{pat_html}
  {f'<h3>What You Liked</h3><div class="thumbs">{thumbs}</div>' if thumbs else ''}
</section>
<div class="grid" style="display:none">{ui.cards_html(con, rows)}</div>"""


def hunt_summary(con, s, rows, title):
    import ui
    if not s["ended_at"]:
        con.execute("UPDATE sessions SET ended_at=? WHERE id=?", (time.time(), s["id"]))
        con.commit()
    slop = [r for r in rows if r["kind"] == "slop"]
    real = [r for r in rows if r["kind"] != "slop"]
    spotted = [r for r in slop if r["verdict"] == "dislike"]
    missed = [r for r in slop if r["verdict"] != "dislike"]
    false = [r for r in real if r["verdict"] == "dislike"]

    def thumbs(rs, cls=""):
        return "".join(f'<a class="shot thumb {cls}" href="#site-{r["id"]}" data-id="{r["id"]}"><img src="/img/{E(c["first_screen_path"])}?v={int(c["captured_at"] or 0)}" alt=""></a>'
                       for r in rs for c in [store.site_caps(con, r["id"]).get("desktop")] if c)
    return f"""
<div class="shead"><h1>{title}</h1><span class="mono amber">answers</span><span class="grow"></span>
  <a class="btn" href="/?view=sessions">Back to Sessions</a></div>
<section class="panel summary">
  <div class="sumgrid"><div><h3>AI Pages Spotted</h3><p class="big mono"><span class="v-like">{len(spotted)}</span> of {len(slop)}</p></div>
  <div><h3>Real Sites You Flagged</h3><p class="big mono">{len(false)}</p><p class="dim">disliked, but made by people</p></div></div>
  {f'<h3>Spotted (AI-Made)</h3><div class="thumbs">{thumbs(spotted)}</div>' if spotted else ''}
  {f'<h3>Missed (AI-Made, Not Disliked)</h3><div class="thumbs">{thumbs(missed)}</div>' if missed else ''}
  {f'<h3>False Alarms (Real Sites)</h3><div class="thumbs">{thumbs(false)}</div>' if false else ''}
  <p class="dim">Pins you put on AI pages are the tells you noticed; they become anti-rule candidates on the Taste page (phase 5).</p>
</section>
<div class="grid" style="display:none">{ui.cards_html(con, rows)}</div>"""


def add_rule(con, b):
    status = "confirmed" if b.get("status") == "confirmed" else "rejected"
    ev = b.get("evidence") or {}
    con.execute("INSERT INTO rules(use_case_id, statement, kind, status, evidence_json, confidence, source, created_at, decided_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (int(b["use_case"]), (b.get("statement") or "")[:300], "rule", status, json.dumps(ev),
                 (ev.get("n") or 0) / (ev.get("of") or 1), b.get("source") or "pattern", time.time(), time.time()))
    con.commit()
