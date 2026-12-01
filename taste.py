"""The Taste page. Local statistics only.

Per use case:
  * Proposed rules: a style feature clearly over-represented among likes (support >= MIN_SUPPORT,
    share >= 50%, lift >= MIN_LIFT over all captures), plus pin/box notes marked "make it a rule".
    Anti-rules: the same test on dislikes. You answer yes (everywhere) / only for this use case / no.
    Never auto-confirmed.
  * Confirmed rules and anti-rules, with evidence thumbnails and a confidence badge (support, and how
    many evidence likes survived a rerate).
  * Tendencies: numbers, not claims (fonts, light/dark, accent hues, corners, density).
  * Slop score and the tells you pinned on AI pages.
Thresholds (MIN_SUPPORT 5 from the spec; MIN_LIFT 1.6, lower than the spec's 2 because the features
are coarse) are first guesses: tune once there's real data.
"""
import html, json, time
from collections import Counter

import db, patterns, sessions, store

E = html.escape
MIN_SUPPORT = 5
MIN_LIFT = 1.6
HUES = [(15, "red"), (45, "orange"), (70, "yellow"), (160, "green"), (195, "teal"), (255, "blue"), (290, "purple"), (335, "pink"), (360, "red")]


def hue_name(h):
    for lim, n in HUES:
        if h <= lim:
            return n
    return "red"


def rated_items(con, uc_id, verdict, kinds=("web",)):
    """Item ids whose current verdict is `verdict` and that count for use case uc_id (None = any)."""
    q = ",".join("?" * len(kinds))
    rows = con.execute(f"""SELECT i.id, r.use_cases_json FROM items i
        JOIN reactions r ON r.id = (SELECT id FROM reactions WHERE item_id = i.id ORDER BY id DESC LIMIT 1)
        WHERE r.verdict = ? AND i.kind IN ({q})""", (verdict, *kinds)).fetchall()
    return [i for i, uc in rows if uc_id is None or uc_id in (store.loads(uc) or [])]


def decided(con, uc_id):
    out = set()
    for r in con.execute("SELECT evidence_json, kind, use_case_id, source FROM rules"):
        ev = store.loads(r[0]) or {}
        if r[2] is None or r[2] == uc_id:
            out.add((ev.get("feature") or r[3], r[1]))
    return out


def proposals(con, uc_id):
    likes, dislikes = rated_items(con, uc_id, "like"), rated_items(con, uc_id, "dislike")
    base, _ = patterns.base_rates(con)
    done = decided(con, uc_id)
    out = []
    for ids, kind in ((likes, "rule"), (dislikes, "anti")):
        st = patterns.styles_for(con, ids)
        if len(st) < MIN_SUPPORT:
            continue
        for f, (words, _) in patterns.FEATURES.items():
            if (f, kind) in done:
                continue
            hit = [i for i, s in st.items() if patterns.has(f, s)]
            share, b = len(hit) / len(st), base.get(f) or 0
            lift = share / b if b else 9.9
            if len(hit) >= MIN_SUPPORT and share >= .5 and lift >= MIN_LIFT:
                verb = "liked" if kind == "rule" else "disliked"
                out.append({"feature": f, "kind": kind, "items": hit[:12], "n": len(hit), "of": len(st), "base": round(b, 3),
                            "statement": ("Prefer " if kind == "rule" else "Avoid ") + words,
                            "why": f"{len(hit)} of your {len(st)} {verb} designs have {words} (base rate {round(b * 100)}%)."})
    # notes marked "make it a rule" go straight to Proposed with your wording
    for m in con.execute("""SELECT m.*, r.use_cases_json, r.item_id FROM marks m JOIN reactions r ON r.id = m.reaction_id
                            WHERE m.scope = 'rule' ORDER BY m.id"""):
        ucs = store.loads(m["use_cases_json"]) or []
        key = f"note:{m['id']}"
        kind = "anti" if m["polarity"] == "dislike" else "rule"
        if (key, kind) in done or (uc_id is not None and uc_id not in ucs):
            continue
        chips = store.loads(m["chips_json"]) or []
        text = m["note"] or ((", ".join(chips) + " (no note)") if chips else "(no note)")
        out.append({"feature": key, "kind": kind, "items": [m["item_id"]], "n": 1, "of": 1, "base": None,
                    "statement": text, "why": f"Your note on a {m['type']}, marked “make it a rule”."})
    return out


def confirmed(con, uc_id):
    rows = con.execute("SELECT * FROM rules WHERE status='confirmed' AND (use_case_id IS NULL OR use_case_id=?) ORDER BY kind, id",
                       (uc_id,)).fetchall()
    out = []
    for r in rows:
        ev = store.loads(r["evidence_json"]) or {}
        items = ev.get("items") or []
        survived = reversed_ = 0
        for it in items:
            for rr in con.execute("SELECT verdict FROM reactions WHERE item_id=? AND rerate_of IS NOT NULL", (it,)):
                if rr[0] == "like":
                    survived += 1
                else:
                    reversed_ += 1
        out.append({"id": r["id"], "statement": r["statement"], "kind": r["kind"], "all": r["use_case_id"] is None,
                    "items": items, "n": ev.get("n"), "of": ev.get("of"), "base": ev.get("base"),
                    "survived": survived, "reversed": reversed_, "feature": ev.get("feature")})
    return out


def tendencies(con, uc_id):
    likes = rated_items(con, uc_id, "like")
    st = patterns.styles_for(con, likes)
    if not st:
        return None
    allst = patterns.styles_for(con, [r[0] for r in con.execute("SELECT i.id FROM items i JOIN sites s ON s.id=i.site_id WHERE s.status='captured' AND i.kind='web'")])
    n, na = len(st), len(allst) or 1

    def share(test, pool):
        return sum(1 for s in pool.values() if test(s)) / (len(pool) or 1)
    head = Counter(s["fonts"].get("heading") for s in st.values() if s["fonts"].get("heading"))
    body = Counter(s["fonts"].get("body") for s in st.values() if s["fonts"].get("body"))
    hues = Counter(hue_name(h) for s in st.values() for h in (s["palette"].get("accent_hues") or [])[:1])

    def corners(s):
        c = s["radius"].get("controls") or {}
        if not c:
            return None
        if (c.get("pill_share") or 0) > .5 or (c.get("median") or 0) >= 100:
            return "pill"
        m = c.get("median") or 0
        return "sharp (0–4 px)" if m <= 4 else ("soft (5–12 px)" if m <= 12 else "round (13+ px)")
    cor = Counter(c for c in (corners(s) for s in st.values()) if c)
    dens = Counter(s["density"].get("bucket") for s in st.values() if s["density"].get("bucket"))
    dark = share(lambda s: s["palette"].get("scheme") == "dark", st)
    dark_all = share(lambda s: s["palette"].get("scheme") == "dark", allst)
    serif = share(lambda s: s["fonts"].get("heading_class") == "serif", st)
    serif_all = share(lambda s: s["fonts"].get("heading_class") == "serif", allst)
    note_chips = Counter()
    for i in likes:
        r = con.execute("SELECT id, chips_json FROM reactions WHERE item_id=? ORDER BY id DESC LIMIT 1", (i,)).fetchone()
        if r:
            note_chips.update(store.loads(r[1]) or [])
            for (cj,) in con.execute("SELECT chips_json FROM marks WHERE reaction_id=?", (r[0],)):
                note_chips.update(store.loads(cj) or [])
    return {"note_chips": note_chips.most_common(6), "n": n, "heading_fonts": head.most_common(6), "body_fonts": body.most_common(6), "accent_hues": hues.most_common(6),
            "corners": cor.most_common(), "density": dens.most_common(), "dark": dark, "dark_all": dark_all,
            "serif": serif, "serif_all": serif_all, "captures": na}


def slop_tells(con):
    rows = con.execute("""SELECT m.chips_json, m.note, m.type FROM marks m JOIN reactions r ON r.id = m.reaction_id
                          JOIN items i ON i.id = r.item_id WHERE i.kind = 'slop' AND m.polarity = 'dislike'""").fetchall()
    chips = Counter(c for r in rows for c in (store.loads(r[0]) or []))
    notes = [r[1] for r in rows if r[1]]
    return chips.most_common(), notes


def add_rule(con, b):
    """yes everywhere (use_case None) / only for this use case / no."""
    status = "confirmed" if b.get("status") in ("confirmed", "only") else "rejected"
    uc = None if b.get("status") == "confirmed" and b.get("everywhere") else (int(b["use_case"]) if b.get("use_case") else None)
    ev = b.get("evidence") or {}
    con.execute("INSERT INTO rules(use_case_id, statement, kind, status, evidence_json, confidence, source, created_at, decided_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)", (uc, (b.get("statement") or "")[:400], "anti" if b.get("kind") == "anti" else "rule", status,
                                              json.dumps(ev), (ev.get("n") or 0) / (ev.get("of") or 1), b.get("source") or "pattern",
                                              time.time(), time.time()))
    con.commit()


def undo_rule(con, rule_id):
    con.execute("DELETE FROM rules WHERE id=?", (int(rule_id),))
    con.commit()


# ---------------- page ----------------

def thumbs(con, item_ids, k=6):
    out = []
    for it in item_ids[:k]:
        r = con.execute("SELECT s.id, c.first_screen_path, c.captured_at FROM items i JOIN sites s ON s.id=i.site_id JOIN captures c ON "
                        "c.site_id=s.id AND c.viewport='desktop' AND c.scheme='light' WHERE i.id=?", (it,)).fetchone()
        if r:
            out.append(f'<a class="shot thumb" href="#site-{r[0]}" data-id="{r[0]}"><img src="/img/{E(r[1])}?v={int(r[2] or 0)}" alt="" loading="lazy"></a>')
    return "".join(out)


def taste_body_factory(q):
    def body(con):
        import ui
        ucs = store.use_cases(con)
        uc = int(q["uc"]) if (q.get("uc") or "").isdigit() else (store.get_pref(con, "last_use_cases", [1]) or [1])[0]
        ucname = next((u["name"] for u in ucs if u["id"] == uc), "General")
        chips = "".join(f'<a class="chip{" on" if u["id"] == uc else ""}" href="/?view=taste&uc={u["id"]}">{E(u["name"])}</a>' for u in ucs)
        props = proposals(con, uc)
        conf = confirmed(con, uc)
        ten = tendencies(con, uc)
        likes = rated_items(con, uc, "like")
        dislikes = rated_items(con, uc, "dislike")
        hidden_ids = set()

        def prop_html(p):
            hidden_ids.update(p["items"])
            ev = json.dumps({"feature": p["feature"], "items": p["items"], "n": p["n"], "of": p["of"], "base": p["base"]})
            return (f'<div class="rule prop" data-ev="{E(ev)}" data-stmt="{E(p["statement"])}" data-kind="{p["kind"]}" data-uc="{uc}">'
                    f'<div class="rt"><span class="rk {p["kind"]}">{"rule" if p["kind"] == "rule" else "anti-rule"}</span><b>{E(p["statement"])}</b></div>'
                    f'<p class="dim">{E(p["why"])}</p><div class="thumbs sm">{thumbs(con, p["items"], 5)}</div>'
                    f'<div class="row"><button class="btn primary" data-dec="confirmed">Yes, Everywhere</button>'
                    f'<button class="btn" data-dec="only">Only for {E(ucname)}</button><button class="btn" data-dec="rejected">No</button></div></div>')

        def conf_html(r):
            hidden_ids.update(r["items"])
            badge = (f'{r["n"]} of {r["of"]}' if r["n"] else "note") + (f' · base {round(r["base"] * 100)}%' if r["base"] is not None else "")
            rr = f' · survived {r["survived"]} rerate{"s" if r["survived"] != 1 else ""}' if r["survived"] or r["reversed"] else ""
            rr += f', reversed {r["reversed"]}' if r["reversed"] else ""
            return (f'<div class="rule"><div class="rt"><span class="rk {r["kind"]}">{"rule" if r["kind"] == "rule" else "anti-rule"}</span><b>{E(r["statement"])}</b>'
                    f'<span class="grow"></span><span class="mono conf" title="supporting designs, base rate, rerates">{E(badge + rr)}</span>'
                    f'<button class="btn" data-undo="{r["id"]}" title="Undo: back to proposed">Undo</button></div>'
                    f'<p class="dim">{"for every use case" if r["all"] else "for " + E(ucname)}</p><div class="thumbs sm">{thumbs(con, r["items"], 6)}</div></div>')

        rules = [r for r in conf if r["kind"] == "rule"]
        antis = [r for r in conf if r["kind"] == "anti"]
        sc = sessions.slop_score(con)
        tchips, tnotes = slop_tells(con)

        def bars(pairs, total):
            return "".join(f'<div class="tb"><span>{E(str(k))}</span><div class="bar"><i style="width:{round(100 * v / (total or 1))}%"></i></div>'
                           f'<span class="mono dim">{v}</span></div>' for k, v in pairs) or '<p class="dim">—</p>'
        if ten:
            t = ten
            ten_html = (f'<div class="tgrid"><div><h3>Heading Fonts</h3>{bars(t["heading_fonts"], t["n"])}</div>'
                        f'<div><h3>Body Fonts</h3>{bars(t["body_fonts"], t["n"])}</div>'
                        f'<div><h3>Accent Colour</h3>{bars(t["accent_hues"], t["n"])}</div>'
                        f'<div><h3>Button Corners</h3>{bars(t["corners"], t["n"])}</div>'
                        f'<div><h3>Density</h3>{bars(t["density"], t["n"])}</div>'
                        f'<div><h3>What Your Notes Are About</h3>{bars(t["note_chips"], max([v for _, v in t["note_chips"]] or [1]))}</div>'
                        f'<div><h3>Light or Dark</h3><p class="big mono">{round(t["dark"] * 100)}% dark</p><p class="dim">vs {round(t["dark_all"] * 100)}% of all captures</p>'
                        f'<p class="big mono" style="margin-top:10px">{round(t["serif"] * 100)}% serif headings</p><p class="dim">vs {round(t["serif_all"] * 100)}% of all</p></div></div>')
        else:
            ten_html = '<p class="dim">Like a few designs for this use case and the numbers show up here.</p>'
        n_rated = con.execute("SELECT COUNT(DISTINCT item_id) FROM reactions").fetchone()[0]
        n_caps = con.execute("SELECT COUNT(*) FROM sites WHERE status='captured'").fetchone()[0]
        return f"""
<nav class="subnav"><span class="lab">Use case</span>{chips}</nav>
<div class="counts mono"><span class="v-like">{len(likes)} liked</span><span>{len(dislikes)} disliked</span><span>for {E(ucname)}</span>
  <span>{n_rated} rated in all</span><span>{n_caps} captures</span><span>{ui.fmt_bytes(db.disk_bytes())} on disk</span></div>
<div class="taste">
  <section class="panel"><header><h2>Proposed</h2><span class="dim">patterns in your ratings; nothing becomes a rule until you say yes</span></header>
    <div class="rules">{''.join(prop_html(p) for p in props) or f'<p class="dim pad">Nothing to propose yet. A pattern needs at least {MIN_SUPPORT} likes (or dislikes) that share something unusual. Notes you mark “make it a rule” show up here straight away.</p>'}</div></section>
  <section class="panel"><header><h2>Rules</h2><span class="dim">confirmed by you</span></header>
    <div class="rules">{''.join(conf_html(r) for r in rules) or '<p class="dim pad">None yet.</p>'}</div></section>
  <section class="panel"><header><h2>Anti-Rules</h2><span class="dim">what to avoid</span></header>
    <div class="rules">{''.join(conf_html(r) for r in antis) or '<p class="dim pad">None yet.</p>'}</div></section>
  <section class="panel"><header><h2>Tendencies</h2><span class="dim">measured from your likes, not claims</span></header><div class="pad">{ten_html}</div></section>
  <section class="panel"><header><h2>Slop Score</h2><span class="dim">AI-made pages you disliked</span></header><div class="pad">
    <p class="big mono"><span class="v-like">{sc['spotted']}</span> of {sc['slop_rated']} spotted</p>
    {f'<h3>Tells You Pinned</h3>{bars(tchips, max([v for _, v in tchips] or [1]))}' if tchips else ''}
    {''.join(f'<p>“{E(n)}”</p>' for n in tnotes[:8])}</div></section>
</div>
<div class="grid" style="display:none">{ui.cards_html(con, [r for r in con.execute(f"SELECT * FROM ({store.CARD_SQL}) WHERE item_id IN ({','.join(str(int(i)) for i in hidden_ids) or '0'})")])}</div>"""
    return body
