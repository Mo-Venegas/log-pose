"""Projects: the user's own apps (replaces "Mine", 2026-11-08). Personal by design: nothing here is seeded,
so the rest of the app stays general for anyone. Each project has a description, an optional taste profile
of its own (a use case with project_id), its captures (every recapture kept as a version), and a fix list
built from the notes, pins and boxes on those captures.

Import / export: projects.json, simple enough for anyone's Claude to write:
  {"owner": "Sam", "projects": [{"name": "My Budgeting App", "url": "https://…", "description": "…",
                                "profile": "Budgeting App"}]}
"""
import html, json, re, time

import db, extras, harvest, store

E = html.escape

SCHEMA_EXAMPLE = {
    "owner": "Your name (used in exports)",
    "projects": [
        {"name": "My budgeting app", "url": "https://budget.example.com/",
         "description": "What it is and who it's for, one or two sentences.",
         "profile": "Budgeting app (a taste profile just for this project; optional)"}
    ]}

CLAUDE_PROMPT = ("Make a projects.json for my Log Pose Studio with the apps I've built. For each one give name, url "
                 "(a page that opens without logging in), a one-sentence description, and a profile name if it should "
                 "have its own taste profile. Format: " + json.dumps(SCHEMA_EXAMPLE))


def get_owner(con):
    return store.get_pref(con, "owner_name", "") or ""


def set_owner(con, name):
    store.set_pref(con, "owner_name", (name or "").strip()[:60])


def profile_for(con, app_id, name):
    """Find or make the project's own taste profile."""
    name = (name or "").strip()[:60]
    if not name:
        return None
    r = con.execute("SELECT id FROM use_cases WHERE name=?", (name,)).fetchone()
    pid = r[0] if r else store.add_use_case(con, name)
    con.execute("UPDATE use_cases SET project_id=? WHERE id=?", (int(app_id), pid))
    con.execute("UPDATE mine_apps SET profile_id=? WHERE id=?", (pid, int(app_id)))
    con.commit()
    return pid


def add(con, name, url, description="", profile=None, capture=True):
    name = (name or "").strip()[:80]
    url = harvest.clean_url(url or "")
    if not name or not url:
        raise ValueError("a name and a full http(s) URL, please")
    cur = con.execute("INSERT INTO mine_apps(name, url, description, added_at) VALUES(?,?,?,?)",
                      (name, url, (description or "").strip()[:500], time.time()))
    con.commit()
    if profile:
        profile_for(con, cur.lastrowid, profile)
    if capture:
        extras.queue_mine(con, cur.lastrowid)
    return cur.lastrowid


def update(con, app_id, b):
    app_id = int(app_id)
    if "name" in b and b["name"].strip():
        con.execute("UPDATE mine_apps SET name=? WHERE id=?", (b["name"].strip()[:80], app_id))
    if "description" in b:
        con.execute("UPDATE mine_apps SET description=? WHERE id=?", ((b["description"] or "").strip()[:500], app_id))
    if "url" in b:
        url = harvest.clean_url(b["url"] or "")
        if not url:
            raise ValueError("not a full http(s) URL")
        con.execute("UPDATE mine_apps SET url=? WHERE id=?", (url, app_id))
    con.commit()
    if b.get("profile"):
        profile_for(con, app_id, b["profile"])


def remove(con, app_id):
    """Forget a project (its captures stay in the database, hidden; its profile becomes a general one)."""
    con.execute("UPDATE use_cases SET project_id=NULL WHERE project_id=?", (int(app_id),))
    con.execute("DELETE FROM mine_apps WHERE id=?", (int(app_id),))
    con.commit()


def import_json(con, data):
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict) or not isinstance(data.get("projects", []), list):
        raise ValueError('expected {"projects": [...]}')
    if data.get("owner") and data["owner"] != SCHEMA_EXAMPLE["owner"]:
        set_owner(con, data["owner"])
    added = updated = 0
    for p in data.get("projects") or []:
        urls = p.get("urls") or ([p["url"]] if p.get("url") else [])
        if not p.get("name") or not urls:
            continue
        for k, url in enumerate(urls):
            name = p["name"] if k == 0 else f"{p['name']} · {re.sub(r'^https?://[^/]+', '', url) or url}"
            ex = con.execute("SELECT id FROM mine_apps WHERE name=?", (name,)).fetchone()
            if ex:
                update(con, ex[0], {"url": url, "description": p.get("description") or "", "profile": p.get("profile")})
                updated += 1
            else:
                add(con, name, url, p.get("description") or "", p.get("profile"))
                added += 1
    return {"added": added, "updated": updated}


def export_json(con):
    out = {"owner": get_owner(con), "projects": []}
    for a in con.execute("SELECT a.*, u.name AS profile FROM mine_apps a LEFT JOIN use_cases u ON u.id = a.profile_id ORDER BY a.id"):
        out["projects"].append({k: v for k, v in (("name", a["name"]), ("url", a["url"]), ("description", a["description"] or ""),
                                                  ("profile", a["profile"])) if v})
    return out


def fix_list(con, app_id):
    """Notes, pins and boxes on the project's captures: 'not this' = fix, 'like this' = keep. Newest first."""
    out = []
    for r in con.execute("""SELECT r.id, r.note, r.chips_json, r.verdict, s.id AS sid, s.found_at FROM reactions r
            JOIN items i ON i.id = r.item_id JOIN sites s ON s.id = i.site_id
            WHERE s.found_via='mine' AND s.category=? ORDER BY s.found_at DESC, r.id DESC""", (f"app:{int(app_id)}",)):
        when = time.strftime("%b %d", time.localtime(r["found_at"]))
        if (r["note"] or "").strip():
            out.append({"kind": "note", "fix": r["verdict"] == "dislike", "text": r["note"].strip(), "sid": r["sid"], "when": when})
        for m in store.marks_for(con, r["id"]):
            out.append({"kind": m["type"], "fix": m["polarity"] == "dislike", "text": m["note"] or ", ".join(m["chips"]) or "(no note)",
                        "sid": r["sid"], "when": when, "screen": m["screen"] + 1})
    return out


def body(con):
    import ui
    apps = con.execute("SELECT a.*, u.name AS profile FROM mine_apps a LEFT JOIN use_cases u ON u.id = a.profile_id ORDER BY a.id").fetchall()
    owner = get_owner(con)
    secs = []
    for a in apps:
        versions = con.execute(f"""SELECT * FROM ({store.CARD_SQL} WHERE s.found_via='mine' AND s.category=?)
                                   ORDER BY found_at DESC""", (f"app:{a['id']}",)).fetchall()
        captured = [v for v in versions if v["status"] == "captured"]
        pending = any(v["status"] in ("queued", "capturing") for v in versions)
        failed = next((v for v in versions if v["status"] not in ("captured", "queued", "capturing", "pruned")), None)
        state = "capture queued: a few minutes" if pending else (
            f"last capture failed: {E(failed['fail_reason'] or failed['status'])}" if failed and (not captured or failed["found_at"] > captured[0]["found_at"]) else "")
        fixes = fix_list(con, a["id"])
        nfix = sum(1 for f in fixes if f["fix"])
        fl = "".join(f'<li class="{"fix" if f["fix"] else "keep"}"><span class="fk">{"fix" if f["fix"] else "keep"}</span>'
                     f'<a href="#site-{f["sid"]}" class="openv" data-id="{f["sid"]}">{E(f["text"])}</a>'
                     f'<span class="dim mono">{f["kind"]}{" · screen " + str(f["screen"]) if f.get("screen") else ""} · {f["when"]}</span></li>' for f in fixes[:14])
        card = ui.cards_html(con, captured[:1], act=True)
        older = "".join(f'<a class="shot thumb" href="#site-{v["id"]}" data-id="{v["id"]}" title="Captured {time.strftime("%b %d %H:%M", time.localtime(v["found_at"]))}">'
                        f'<img src="/img/{E(c["first_screen_path"])}?v={int(c["captured_at"] or 0)}" alt="" loading="lazy"></a>'
                        for v in captured[1:5] for c in [store.site_caps(con, v["id"]).get("desktop")] if c)
        prof = (f'<a class="chip on" href="/?view=taste&uc={a["profile_id"]}" title="This project\'s own taste profile">{E(a["profile"])}</a>'
                f'<a class="btn" href="/?view=sessions&uc={a["profile_id"]}">Find Inspiration</a>') if a["profile_id"] else \
               f'<button class="btn" data-proj-profile="{a["id"]}" data-name="{E(a["name"])}">Give It a Taste Profile</button>'
        secs.append(f"""
<section class="proj" data-proj="{a['id']}">
  <header><h2>{E(a['name'])}</h2><button class="linkbtn" data-proj-edit="{a['id']}" data-name="{E(a['name'])}" data-desc="{E(a['description'] or '')}" data-url="{E(a['url'])}">Edit</button>
    <a class="dim mono purl" href="{E(a['url'])}" target="_blank" rel="noreferrer">{E(a['url'])}</a></header>
  <div class="grid one">{card or '<p class="dim pad">Not captured yet.</p>'}</div>
  {f'<div class="older"><span class="dim mono">earlier versions</span><div class="thumbs sm">{older}</div></div>' if older else ''}
  <p class="pdesc">{E(a['description'] or '')}</p>
  <div class="prow2">{prof}</div>
  <div class="prow2"><button class="btn" data-recapture="{a['id']}" {'disabled' if pending else ''}>Recapture Now</button>
    <span class="dim mono">{len(captured)} version{'s' if len(captured) != 1 else ''}{' · ' + state if state else ''}</span></div>
  <h3>Fix List <span class="dim">{nfix} to fix · {len(fixes) - nfix} to keep</span></h3>
  {f'<ul class="fixes">{fl}</ul>' if fl else '<p class="dim small0">Open the capture and write what you think: “Not this” notes and marks become fixes, “Like this” ones are what to keep.</p>'}
</section>""")
    example = E(json.dumps(SCHEMA_EXAMPLE, indent=2))
    return f"""
<div class="phead"><div><h1>Projects</h1><p class="dim">Your own apps, captured and rated like any design. Their notes and marks become each project's fix list,
  and a project can have a taste profile of its own.</p></div>
  <form class="owner" id="ownerform"><label class="dim mono" for="owner">Your Name</label><input id="owner" name="owner" value="{E(owner)}" placeholder="used in exports"><button class="btn">Save</button></form>
</div>
{('<div class="projs">' + ''.join(secs) + '</div>') if secs else '<p class="empty-feed">No projects yet. Add one below, or import a projects.json.</p>'}
<div class="pbottom">
  <section class="panel"><header><h2>Add a Project</h2></header>
    <form class="addapp pad" id="addapp"><input name="name" placeholder="Name" required>
      <input name="url" placeholder="https://… (a page that opens without logging in)" required>
      <input name="description" placeholder="One sentence: what it is, who it's for">
      <input name="profile" placeholder="Own taste profile (optional), e.g. Budgeting app">
      <button class="btn primary">Add and Capture</button></form></section>
  <section class="panel"><header><h2>Import or Export</h2><a class="btn" href="/api/projects.json" download="projects.json">Download projects.json</a></header>
    <div class="pad"><p class="dim">Paste a projects.json (or choose the file). Projects with the same name are updated, new ones are captured.</p>
      <form id="importform"><textarea name="json" rows="5" placeholder='{{"projects": [{{"name": "…", "url": "https://…"}}]}}'></textarea>
      <div class="row"><input type="file" name="file" accept=".json,application/json"><button class="btn primary">Import</button></div></form></div></section>
  <section class="panel"><header><h2>Let Your Claude Do It</h2><button class="btn" data-copy="{E(CLAUDE_PROMPT)}">Copy Prompt</button></header>
    <div class="pad"><p class="dim">Ask your Claude (or any AI that knows your apps) to write the file, then import it here. The format:</p><pre>{example}</pre>
    <p class="dim small0">The board never logs in, so give pages that open without an account. Screens can show private details; exports leave projects out unless you tick them.</p></div></section>
</div>"""
