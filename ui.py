"""The pages. Styles and script live in static/board.css and static/board.js.

Identity: a darkroom contact sheet: film-frame cards, quiet chrome, Schibsted Grotesk + IBM Plex Mono, 3 px corners, outlined controls.
Colours: the Log Pose palette, see static/board.css :root for values,
roles and contrast checks. The screenshots are the content; chrome stays quiet.

Rule: things may update, but nothing changes while you're using it. Pages never reload or reflow by themselves.
"""
import html, json, os, time

import db, harvest, store, worker
from config import CFG

E = html.escape
HERE = os.path.dirname(os.path.abspath(__file__))
# Fonts ship with the app (static/fonts, SIL Open Font License), so pages make no requests to font services.
FONTS = '<link rel="preload" href="/static/fonts/SchibstedGrotesk-Variable.woff2" as="font" type="font/woff2" crossorigin>'

RING = ('<svg class="ring" viewBox="0 0 100 62" preserveAspectRatio="none" aria-hidden="true"><path d="M30 6C52 1 86 5 93 22'
        'c6 16-9 31-37 35C28 61 6 53 6 37 6 20 24 10 47 8"/></svg>')
CROSS = ('<svg class="cross" viewBox="0 0 100 62" preserveAspectRatio="none" aria-hidden="true">'
         '<path d="M12 8C38 24 64 41 89 56M88 7C62 25 37 42 11 57"/></svg>')


def asset_v():
    """Cache-buster for static files: their newest modification time."""
    d = os.path.join(HERE, "static")
    return int(max(os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d)))


def ago(t):
    if not t:
        return "never"
    s = time.time() - t
    if s < 90:
        return f"{int(s)} s ago"
    if s < 5400:
        return f"{int(s / 60)} min ago"
    if s < 172800:
        return f"{int(s / 3600)} h ago"
    return f"{int(s / 86400)} d ago"


def fmt_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


loads = store.loads


def card_swatches(pal):
    sw = []
    if pal:
        sw += [dict(c, role="background") for c in pal.get("background_first_screen", [])[:3]]
        sw += [dict(c, role="text") for c in pal.get("text", [])[:1]]
        sw += [dict(c, role="accent") for c in pal.get("accent", [])[:2]]
    return "".join(f'<i style="background:{E(c["hex"])}" data-hex="{E(c["hex"])}" data-role="{c["role"]}" '
                   f'title="The site\'s {c["role"]} colour {E(c["hex"])}: tap to copy"></i>' for c in sw)


def card(row, caps, act=False):
    """One frame. act=True adds Like / Dislike / Skip buttons (Discover, sessions)."""
    d, p = caps.get("desktop"), caps.get("phone")
    fonts = loads(d["fonts_json"]) or {}
    pal = loads(d["palette_json"])
    themes = loads(row["themes_json"]) or {}
    dens = loads(d["density_json"])
    tags = (themes.get("feel") or []) + (themes.get("parts") or [])
    shown = [t for t in tags if t not in ("navigation", "hero", "footers")]   # near-universal: hover only
    h, b = fonts.get("heading"), fonts.get("body")
    font_line = E(h or "?") if h == b else f'{E(h or "?")}<span class="sl"> / </span>{E(b or "?")}'
    keys = row.keys()
    host = (row["alias"] if "alias" in keys and row["alias"] else None) or harvest.domain_of(row["final_url"] or row["url"])
    n = len(store.screens_of(d))
    dark = "desktop-dark" in caps or "phone-dark" in caps
    verdict = row["verdict"] if "verdict" in keys else None
    kind = row["kind"] if "kind" in keys else "web"
    rerate = bool(row["rerate"]) if "rerate" in keys else False
    # slop stays disguised until you react; then the edge says so
    import extras
    src = (extras.disguise(row["id"]) if not verdict else "AI-MADE") if kind == "slop" else ("project" if kind == "mine" else row["found_via"])
    n_marks = row["n_marks"] if "n_marks" in keys else 0
    item = row["item_id"] if "item_id" in keys else ""
    buttons = ""
    if act:
        buttons = '<div class="act">' + "".join(
            f'<button data-v="{v}" class="{"on" if verdict == v else ""}">{label}</button>'
            for v, label in (("like", "Like"), ("dislike", "Dislike"))) + \
            f'<span class="sp"></span><button data-v="skip" class="{"on" if verdict == "skip" else ""}">Skip</button></div>'
    return f"""
<article class="frame{' r-' + verdict if verdict else ''}" data-id="{row['id']}" data-item="{item}"{' data-rerate="1"' if rerate else ''}>
  <div class="edge"><span class="no">{row['id']:04d}</span><span class="{'mk' if src == 'AI-MADE' else ''}">{E(src)}</span>
    <span class="grow"></span>{f'<span class="marks">{n_marks} mark{"s" if n_marks != 1 else ""}</span>' if n_marks else ''}
    <span title="screens saved">{n} scr{' · dark' if dark else ''}</span></div>
  <a class="shot" href="#site-{row['id']}" data-id="{row['id']}">
    <img class="desk" src="/img/{E(d['first_screen_path'])}?v={int(d['captured_at'] or 0)}" loading="lazy" alt="{E(host)} at laptop size">
    {f'<img class="phone" src="/img/{E(p["first_screen_path"])}?v={int(p["captured_at"] or 0)}" loading="lazy" alt="{E(host)} at phone size">' if p else ''}
    {RING}{CROSS}
  </a>
  <div class="meta">
    <div class="r1"><b title="{E(row['title'] or host)}">{E(host)}</b><span class="sw">{card_swatches(pal)}</span></div>
    <div class="r2"><span class="font" title="heading / body font, as rendered">{font_line}</span>
      {f'<span class="tag">{E(dens["bucket"])}</span>' if dens else ''}
      {''.join(f'<span class="tag" title="{E(", ".join(tags))}">{E(t)}</span>' for t in shown[:4])}</div>
  </div>
  {buttons}
</article>"""


def cards_html(con, rows, act=False):
    out = []
    for r in rows:
        caps = store.site_caps(con, r["id"])
        if "desktop" in caps:
            out.append(card(r, caps, act))
    return "".join(out)


def feed_json(con, exclude, theme=None, limit=18):
    import extras
    rows = store.feed(con, exclude, limit, theme)
    if not theme:
        rows = extras.mix(con, rows, exclude)
    return {"html": cards_html(con, rows, act=True), "n": len(rows)}


def rejected_card(row):
    img = f"captures/{row['id']}/rejected.webp"
    has = os.path.exists(os.path.join(db.DATA, img))
    return f"""
<article class="rej">
  {f'<a href="/img/{img}" target="_blank"><img src="/img/{img}" loading="lazy" alt=""></a>' if has else '<div class="noimg"></div>'}
  <div><b>{E(harvest.domain_of(row['url']))}</b> <span class="st {E(row['status'])}">{E(row['status'])}</span>
  <div class="dim">{E(row['fail_reason'] or '')}</div>
  <div class="dim mono">{E(row['found_via'])} · <a href="{E(row['url'])}" target="_blank" rel="noreferrer">link ↗</a></div></div>
</article>"""


def sources_panel(con):
    rows = con.execute("SELECT * FROM sources ORDER BY kind, id").fetchall()
    per = {(r[0], r[1]): r[2] for r in con.execute("SELECT found_via, status, COUNT(*) FROM sites GROUP BY 1, 2")}
    out = ['<section class="panel"><header><h2>Sources</h2><span class="dim">links only; the live sites are captured here</span></header>']
    for r in rows:
        paused = r["paused_until"] and r["paused_until"] > time.time()
        state = "bad" if paused else ("warn" if r["consecutive_fails"] else "good")
        cap = per.get((r["id"], "captured"), 0)
        q = per.get((r["id"], "queued"), 0)
        rej = sum(per.get((r["id"], k), 0) for k in ("junk", "blocked", "failed", "dupe"))
        out.append(f"""<div class="row"><div class="k"><span class="dot {state}"></span><b>{E(r['id'])}</b>
          <span class="dim"> {E(r['kind'])} · checked {ago(r['last_checked'])}{' · paused' if paused else ''}</span>
          {f'<div class="err">{E(r["last_error"] or "")}</div>' if r['last_error'] else ''}</div>
          <div class="v mono">{cap} <span class="dim">captured · {q} queued · {rej} rejected</span></div></div>""")
    out.append("</section>")
    return "".join(out)


FILTERS = [("", "All"), ("light", "Light"), ("dark", "Dark"), ("minimal", "Minimal"), ("editorial", "Editorial"),
           ("colourful", "Colourful"), ("playful", "Playful"), ("retro", "Retro"), ("dense-data", "Dense"),
           ("data-tables", "Tables"), ("forms-and-settings", "Forms"), ("search-and-filters", "Search"),
           ("cards-and-lists", "Cards"), ("pricing", "Pricing")]


def toolbar(view, q, extra=""):
    """Filter chips (Mobbin/Refero-style browsing by kind) + a search box + grid size. Links, so the back button works."""
    theme = q.get("theme") or ""
    base = {k: v for k, v in q.items() if k in ("view", "v", "uc", "src", "q") and v}
    base["view"] = view
    def href(t):
        args = dict(base, theme=t) if t else dict(base)
        return "/?" + "&".join(f"{k}={html.escape(str(v))}" for k, v in args.items() if v)
    chips = "".join(f'<a class="chip{" on" if theme == t else ""}" href="{href(t)}">{label}</a>' for t, label in FILTERS)
    search = ""
    if view in ("board", "library"):
        hidden = "".join(f'<input type="hidden" name="{k}" value="{E(str(v))}">' for k, v in base.items() if k != "q")
        search = (f'<form class="search" action="/" method="get">{hidden}{f"<input type=hidden name=theme value={E(theme)}>" if theme else ""}'
                  f'<input name="q" value="{E(q.get("q") or "")}" placeholder="Search sites, fonts, notes…" aria-label="Search"></form>')
    return (f'<div class="toolbar">{extra}<nav class="chips">{chips}</nav><span class="grow"></span>{search}'
            f'<div class="seg gsize" title="Card size"><button data-grid="s">S</button><button data-grid="m">M</button><button data-grid="l">L</button></div></div>')


def search_filter(con, rows, q):
    """Board/Library search: matches the site, its fonts, its title/category and your notes (no AI, plain text)."""
    term = (q.get("q") or "").strip().lower()
    if not term:
        return rows
    out = []
    for r in rows:
        hay = " ".join(str(r[k] or "") for k in ("url", "final_url", "alias", "title", "category", "found_via") if k in r.keys())
        st = con.execute("SELECT fonts_json FROM styles st JOIN captures c ON c.id = st.capture_id WHERE c.site_id=? AND c.viewport='desktop' AND c.scheme='light'", (r["id"],)).fetchone()
        hay += " " + (st[0] if st else "")
        if "reaction_id" in r.keys() and r["reaction_id"]:
            n = con.execute("SELECT note FROM reactions WHERE id=?", (r["reaction_id"],)).fetchone()
            hay += " " + (n[0] or "" if n else "") + " " + " ".join(x[0] or "" for x in con.execute("SELECT note FROM marks WHERE reaction_id=?", (r["reaction_id"],)))
        if term in hay.lower():
            out.append(r)
    return out


def theme_filter(rows, theme):
    if not theme:
        return rows
    if theme == "light":
        return [r for r in rows if '"dark"' not in (r["themes_json"] or "")]
    return [r for r in rows if f'"{theme}"' in (r["themes_json"] or "")]


def page(view, q, extra_body=None, extra_head=None):
    """view: discover | board | library | rejected | sources | sessions | session. q: query dict."""
    con = db.connect()
    rendered = time.time()
    counts = {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM sites GROUP BY status")}
    rc = store.counts(con)
    waiting = db.unrated_count(con)
    if not CFG["harvest"] and not waiting:   # demo mode: the feed shows the sample pages, so count those
        waiting = con.execute("SELECT COUNT(*) FROM items i WHERE i.kind = 'slop' AND NOT EXISTS "
                              "(SELECT 1 FROM reactions r WHERE r.item_id = i.id)").fetchone()[0]
    src = q.get("src")
    body = []
    head = extra_head or ""
    if extra_body is not None:
        body.append(extra_body(con))
    elif view == "discover":
        theme = q.get("theme")
        rows = store.feed(con, (), 24, theme)
        if not theme:
            import extras
            rows = extras.mix(con, rows)
        head = (f'<div class="counts mono"><span>{waiting} waiting</span><span class="v-like">{rc["like"]} liked</span>'
                f'<span>{rc["dislike"]} disliked</span><span>{rc["noted"]} noted</span><span>{rc["skip"]} skipped</span></div>' + toolbar("discover", q))
        if rows:
            body.append(f'<div class="grid" data-feed="1">{cards_html(con, rows, act=True)}</div>'
                        f'<p class="dim empty-feed" id="feedend">Loading more as you scroll…</p>')
        else:
            body.append('<p class="empty-feed">Nothing waiting right now. The worker captures more in the '
                        'background; come back in a bit.</p>')
    elif view == "board":
        verdict = q.get("v") if q.get("v") in ("dislike", "noted") else "like"
        uc = int(q["uc"]) if (q.get("uc") or "").isdigit() else None
        rows = search_filter(con, theme_filter(store.board(con, verdict, uc), q.get("theme")), q)
        ucs = store.use_cases(con)

        def link(**kw):
            args = dict({"view": "board", "v": verdict, "uc": uc or ""}, **kw)
            return "/?" + "&".join(f"{k}={v}" for k, v in args.items() if v not in ("", None))
        chips = (f'<span class="lab">Show</span>'
                 f'<a class="chip{" on" if verdict == "like" else ""}" href="{link(v="like")}">Liked {rc["like"]}</a>'
                 f'<a class="chip{" on" if verdict == "dislike" else ""}" href="{link(v="dislike")}">Disliked {rc["dislike"]}</a>'
                 f'<a class="chip{" on" if verdict == "noted" else ""}" href="{link(v="noted")}">Noted {rc["noted"]}</a>'
                 f'<span class="lab" style="margin-left:14px">For</span>'
                 f'<a class="chip{" on" if not uc else ""}" href="{link(uc="")}">Every Use Case</a>'
                 + "".join(f'<a class="chip{" on" if uc == u["id"] else ""}" href="{link(uc=u["id"])}">{E(u["name"])}</a>' for u in ucs))
        head = f'<nav class="subnav">{chips}</nav>' + toolbar("board", q)
        body.append(f'<div class="grid">{cards_html(con, rows, act=False)}</div>' if rows else
                    '<p class="empty-feed">Nothing here yet. Like a few designs in Discover and they collect here.</p>')
    elif view in ("library", "rejected", "sources"):
        rejected = sum(counts.get(k, 0) for k in ("junk", "blocked", "failed", "dupe"))
        srcs = [r[0] for r in con.execute("SELECT found_via FROM sites WHERE status='captured' GROUP BY found_via ORDER BY COUNT(*) DESC")]
        sub = (f'<a class="chip{" on" if view == "library" and not src else ""}" href="/?view=library">All Captured {counts.get("captured", 0)}</a>'
               + "".join(f'<a class="chip{" on" if src == s else ""}" href="/?view=library&src={E(s)}">{E(s)}</a>' for s in srcs)
               + f'<span class="lab" style="margin-left:14px">Worker</span>'
               f'<a class="chip{" on" if view == "rejected" else ""}" href="/?view=rejected">Rejected {rejected}</a>'
               f'<a class="chip{" on" if view == "sources" else ""}" href="/?view=sources">Sources</a>')
        head = (f'<div class="counts mono"><span>{counts.get("captured", 0)} captured</span><span>{counts.get("queued", 0)} queued</span>'
                f'<span>{waiting}/{worker.BUFFER} buffer</span><span>{fmt_bytes(db.disk_bytes())}</span></div>'
                f'<nav class="subnav">{sub}</nav>' + (toolbar("library", q) if view == "library" else ""))
        if view == "rejected":
            rows = con.execute("SELECT * FROM sites WHERE status IN ('junk','blocked','failed','dupe') "
                               "ORDER BY captured_at DESC LIMIT 300").fetchall()
            body.append('<div class="rejgrid">' + "".join(rejected_card(r) for r in rows) + "</div>"
                        if rows else '<p class="dim empty">Nothing rejected yet.</p>')
        elif view == "sources":
            body.append(sources_panel(con))
        else:
            rows = con.execute(f"SELECT * FROM ({store.CARD_SQL} WHERE s.status='captured' AND i.kind='web'"
                               + (" AND s.found_via=?" if src else "") + ") ORDER BY captured_at DESC LIMIT 400",
                               (src,) if src else ()).fetchall()
            rows = search_filter(con, theme_filter(rows, q.get("theme")), q)
            body.append(f'<div class="grid">{cards_html(con, rows)}</div>' if rows else
                        '<p class="dim empty">No captures yet. New ones show up behind a “new” button.</p>')
    con.close()

    def tab(v, label, n=None, also=()):
        on = " on" if view == v or view in also else ""
        num = f'<span class="n">{n}</span>' if n is not None else ""
        return f'<a class="tab{on}" href="/?view={v}">{E(label)}{num}</a>'

    st = worker.STATUS
    active = st["state"].startswith(("capturing", "resting", "harvesting"))
    boot = json.dumps({"since": rendered, "view": view, "src": src or "", "theme": q.get("theme") or "",
                       "session": q.get("session") or None, "session_uc": q.get("session_uc") or None,
                       "session_kind": q.get("session_kind") or None,
                       "readonly": bool(q.get("readonly"))})
    v = asset_v()
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{APP_NAME}</title>{FONTS}<link rel="stylesheet" href="/static/board.css?v={v}">
<link rel="icon" href="/static/logpose.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/static/icon-180.png">
<link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#3b2a1f">
{THEME_HEAD if CFG["theme_toggle"] else ''}</head><body{' class="readonly"' if q.get("readonly") else ''}>
{'<div class="robar">Viewing from outside your network: read-only. Rate and mark from a trusted network.</div>' if q.get("readonly") else ''}
<header class="top">
  <a class="mark" href="/">{LOGO}<span>{wordmark()}</span></a>
  <nav class="tabs">{tab("discover", "Discover", waiting)}{tab("sessions", "Sessions", None, ("session",))}{tab("board", "Board", rc["like"])}{tab("taste", "Taste")}{tab("projects", "Projects", None, ("mine",))}{tab("export", "Export")}{tab("library", "Library", None, ("rejected", "sources"))}</nav>
  <span class="grow"></span>
  {THEME_BTN if CFG["theme_toggle"] else ''}
  <span class="worker mono" title="worker, as of when this page loaded: {E(st['state'])}{(' · ' + E(str(st['current']))) if st.get('current') else ''}">
    <i class="dot {'good' if active else 'warn'}"></i>{E(st['state'])}</span>
</header>
<main class="sheet">
  {head}
  {''.join(body)}
</main>
{VIEWER_HTML}
<button id="newpill" class="newpill" hidden title="Load the new ones. Nothing changes until you tap."><b>0</b> New · Show</button>
<div id="toast" class="toast" hidden role="status"></div>
<script>const BOOT = {boot};</script>
<script src="/static/board.js?v={v}"></script>
</body></html>"""


# light mode (config: theme_toggle). The head script applies a saved choice before the page paints.
THEME_HEAD = "<script>try { if (localStorage.getItem('lps-theme') === 'light') document.documentElement.dataset.theme = 'light'; } catch (e) {}</script>"
THEME_BTN = '<button class="themebtn" id="themebtn" type="button" title="Light or dark (T)" aria-label="Switch between light and dark">◐</button>'
APP_NAME = CFG["app_name"]    # a placeholder name; set app_name in config.json


def wordmark():
    """'Log Pose Studio' -> 'Log Pose' with a small-caps 'Studio'; a one-word name stays as it is."""
    head, _, tail = APP_NAME.rpartition(" ")
    return f"{E(head)}<small>{E(tail.lower())}</small>" if head else E(APP_NAME)
LOGO = '<img src="/static/logpose.svg" alt="" width="34" height="34">'

VIEWER_HTML = """
<div id="viewer" class="viewer" hidden role="dialog" aria-modal="true" aria-label="Design viewer">
  <div class="vbar">
    <div class="vtitle"><span class="no mono" id="vno"></span><a id="vhost" target="_blank" rel="noreferrer"></a>
      <span class="dim mono" id="vsrc"></span></div>
    <div class="vctl">
      <div class="seg" id="vsize" title="Laptop or phone capture (V)"><button data-v="desktop">Laptop</button><button data-v="phone">Phone</button></div>
      <button class="tog" id="vdark" title="The site's own dark mode, if it has one (N)">Dark Mode</button>
      <div class="seg back" id="vback" title="Backdrop behind the screenshot (G)"><button data-b="dark" aria-label="Dark backdrop"><i></i></button><button data-b="grey" aria-label="Grey backdrop"><i></i></button><button data-b="light" aria-label="Light backdrop"><i></i></button></div>
      <button class="ic" id="vprev" title="Previous design (←)">‹</button><button class="ic" id="vnext" title="Next design (→)">›</button>
      <button class="ic" id="vkeysbtn" title="Keyboard shortcuts (?)">?</button>
      <button class="ic" id="vclose" title="Close (Esc)">✕</button>
    </div>
  </div>
  <div class="vmain">
    <div class="stage" id="vstage">
      <button class="sbtn up" id="vup" title="Previous screen (↑)">▲</button>
      <div class="vhint" id="vhint" hidden></div>
      <div class="pic" id="vpic"><img id="vimg" alt="" draggable="false"><div class="ov" id="vov"></div></div>
      <button class="sbtn down" id="vdown" title="Next screen (↓, or scroll)">▼</button>
    </div>
    <aside class="vpanel" id="vpanel"><div class="react" id="vreact"></div><div id="vfacts"></div></aside>
  </div>
  <div class="strip" id="vstrip"></div>
  <div class="vquick" id="vquick"></div>
</div>"""
