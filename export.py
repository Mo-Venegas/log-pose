"""The export zip (docs/export-format.md). Plain Markdown, JSON Lines and WebP; no tool-specific files.

build() writes exports/design-taste-YYYY-MM-DD[-n].zip and returns its name. Options:
use cases (default all), full (all saved screens, not just first screens), include_mine (off by default:
Mine captures can hold private text, e.g. a dashboard with your own data).
"""
import io, json, os, re, shutil, tempfile, time, zipfile
from collections import defaultdict

from PIL import Image, ImageDraw, ImageFont

import db, harvest, patterns, store, taste

HERE = os.path.dirname(os.path.abspath(__file__))
from config import CFG
EXPORTS = CFG["exports_dir"]
LIKE, DISLIKE = (194, 51, 87), (63, 120, 173)     # Log Pose needle and sea, deep enough for white numbers


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-") or "x"


def rid(item_id):
    return f"r{int(item_id):04d}"


def font(px):
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


def img(path):
    return Image.open(os.path.join(db.DATA, path)).convert("RGB")


def save(im, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "WEBP", quality=80, method=4)


def screen_paths(cap):
    sc = store.loads(cap["screens_json"]) or ([{"path": cap["first_screen_path"], "y": 0}] if cap["first_screen_path"] else [])
    return sc


def draw_marks(im, marks, numbers):
    im = im.copy()
    d = ImageDraw.Draw(im)
    W, H = im.size
    r = max(14, W // 70)
    f = font(int(r * 1.1))
    for m in marks:
        col = DISLIKE if m["polarity"] == "dislike" else LIKE
        n = str(numbers[m["id"]])
        if m["type"] == "box":
            x0, y0, x1, y1 = m["x"] * W, m["y"] * H, (m["x"] + m["w"]) * W, (m["y"] + m["h"]) * H
            d.rectangle([x0, y0, x1, y1], outline=col, width=max(3, W // 360))
            ly = y0 - r * 1.6 if y0 >= r * 1.6 else y0        # label above the box, or inside it at the top edge
            d.rectangle([x0, ly, x0 + r * 1.8, ly + r * 1.6], fill=col)
            d.text((x0 + r * .9, ly + r * .8), n, fill="white", font=f, anchor="mm")
        else:
            cx, cy = m["x"] * W, m["y"] * H
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col, outline="white", width=3)
            d.text((cx, cy), n, fill="white", font=f, anchor="mm")
    return im


def crop_for(im, m):
    W, H = im.size
    if m["type"] == "box":
        box = (m["x"] * W, m["y"] * H, (m["x"] + m["w"]) * W, (m["y"] + m["h"]) * H)
    else:   # a pin's neighbourhood: 30% of the width, 3:2
        w = W * .3
        h = w / 1.5
        cx, cy = m["x"] * W, m["y"] * H
        box = (max(0, cx - w / 2), max(0, cy - h / 2), min(W, cx + w / 2), min(H, cy + h / 2))
    box = tuple(int(v) for v in box)
    if box[2] - box[0] < 4 or box[3] - box[1] < 4:
        return None
    return im.crop(box)


def part_kind(con, cap, m):
    """Which detected part (nav, table, form…) a mark falls on, from the capture's auto parts. Desktop/phone light only."""
    sc = screen_paths(cap)
    if m["screen"] >= len(sc) or not cap["height"]:
        return "other"
    vw, vh = (1440, 900) if cap["viewport"] == "desktop" else (390, 844)
    y_doc = sc[m["screen"]].get("y", 0) + (m["y"] + (m["h"] or 0) / 2) * vh
    x_doc = (m["x"] + (m["w"] or 0) / 2) * vw
    best = None
    for p in con.execute("SELECT kind, bbox FROM parts WHERE capture_id=?", (cap["id"],)):
        bx, by, bw, bh = json.loads(p[1])
        px, py, pw, ph = bx * vw, by * cap["height"], bw * vw, bh * cap["height"]
        if px <= x_doc <= px + pw and py <= y_doc <= py + ph:
            area = pw * ph
            if not best or area < best[0]:
                best = (area, p[0])
    names = {"nav": "navigation", "header": "navigation", "hero": "top-of-page", "table": "tables", "form": "forms",
             "search": "search", "cards": "cards-and-lists", "footer": "footers", "pricing": "pricing", "section": "sections"}
    return names.get(best[1], best[1]) if best else "other"


def facts_md(styles):
    if not styles:
        return "(no style facts)"
    f, p, t, r, d = (styles.get(k) or {} for k in ("fonts", "palette", "type", "radius", "density"))
    pal = lambda arr: ", ".join(c["hex"] for c in (arr or [])[:4]) or "—"
    ctl = r.get("controls") or {}
    corners = "pill" if (ctl.get("pill_share") or 0) > .5 else (f'{ctl.get("median")} px' if ctl else "—")
    return "\n".join([
        f"- Fonts: headings **{f.get('heading')}** ({f.get('heading_class')}), body **{f.get('body')}** ({f.get('body_class')})",
        f"- Type sizes: body {t.get('body')} px, largest {t.get('max')} px (ratio {t.get('ratio')})",
        f"- Colours: background {pal(p.get('background_first_screen'))}; text {pal(p.get('text'))}; accent {pal(p.get('accent'))}; scheme {p.get('scheme')}",
        f"- Button corners: {corners}; density: {d.get('bucket')} ({d.get('first_screen_chars')} characters in the first screen)"])


def write_reference(con, out_dir, item_id, full, numbers_out):
    """One reference folder. Returns a dict summary used by profiles and parts."""
    it = con.execute("SELECT i.*, s.url, s.final_url, s.found_via, s.category, s.alias, s.id AS sid FROM items i JOIN sites s ON s.id=i.site_id WHERE i.id=?",
                     (item_id,)).fetchone()
    reac = store.current_reaction(con, item_id)
    marks = store.marks_for(con, reac["id"]) if reac else []
    numbers = {m["id"]: k + 1 for k, m in enumerate(marks)}
    numbers_out.update({m["id"]: (rid(item_id), k + 1) for k, m in enumerate(marks)})
    caps = store.site_caps(con, it["sid"])
    os.makedirs(out_dir, exist_ok=True)
    files, crops = [], []
    for key, name in (("desktop", "desktop"), ("phone", "phone")):
        c = caps.get(key)
        if not c:
            continue
        sc = screen_paths(c)
        for k, s in enumerate(sc if full else sc[:1]):
            fn = f"{name}.webp" if k == 0 else f"{name}-s{k + 1}.webp"
            shutil.copy(os.path.join(db.DATA, s["path"]), os.path.join(out_dir, fn))
            files.append(fn)
        by_screen = defaultdict(list)
        for m in marks:
            if m["capture_id"] == c["id"]:
                by_screen[m["screen"]].append(m)
        for k, ms in sorted(by_screen.items()):
            if k >= len(sc):
                continue
            base = img(sc[k]["path"])
            fn = f"marks-{name}.webp" if (k == 0 and name == "desktop") else f"marks-{name}-s{k + 1}.webp"
            save(draw_marks(base, ms, numbers), os.path.join(out_dir, fn))
            files.append(fn)
            for m in ms:
                cr = crop_for(base, m)
                if cr:
                    cfn = f"crop-{numbers[m['id']]}.webp"
                    save(cr, os.path.join(out_dir, cfn))
                    crops.append({"mark": m, "file": cfn, "part": part_kind(con, c, m), "img": cr})
    ucs = {u["id"]: u["name"] for u in store.use_cases(con)}
    uc_names = [ucs.get(u, str(u)) for u in (store.loads(reac["use_cases_json"]) or [])] if reac else []
    url = it["final_url"] or it["url"]
    if it["kind"] == "slop":
        url = f"(generated page, slop set: {it['category']})"
    elif it["kind"] == "mine":
        url = f"{url} (the owner's own app: {it['alias']})"
    d = caps.get("desktop")
    st = patterns.styles_for(con, [item_id]).get(item_id)
    insp = next((m for m in marks if m.get("inspiration")), None)
    lines = [f"# {rid(item_id)}: {it['alias'] or harvest.domain_of(url) if it['kind'] != 'slop' else 'AI-made page (slop set)'}", "",
             f"- URL: {url}", f"- Found via: {it['found_via']}" + (f" ({it['category']})" if it["category"] and it["kind"] == "web" else ""),
             f"- Captured: {time.strftime('%Y-%m-%d', time.localtime(d['captured_at'])) if d else '?'}",
             f"- Verdict: **{reac['verdict'] if reac else 'not rated'}**",
             f"- Use cases: {', '.join(uc_names) or '—'}", ""]
    if reac and ((reac["note"] or "").strip() or store.loads(reac["chips_json"])):
        chips = store.loads(reac["chips_json"]) or []
        lines += ["## Notes on the whole design", (reac["note"] or "").strip() or "(no note)"] + \
                 ([f"About: {', '.join(chips)}"] if chips else []) + [""]
    if insp:
        lines += [f"**One Inspiration:** mark {numbers[insp['id']]}: {insp['note'] or ', '.join(insp['chips']) or '(no note)'}", ""]
    if marks:
        lines += ["## Marks", "Numbered as on `marks-*.webp`; `crop-N.webp` is mark N. *like* = they like this part; *not this* = they don't.",
                  "Scope: *this one only* = about this design; *rule* = they want it applied generally.", ""]
        for m in marks:
            lines.append(f"{numbers[m['id']]}. {m['type']} on {'phone' if caps.get('phone') and m['capture_id'] == caps['phone']['id'] else 'laptop'} "
                         f"screen {m['screen'] + 1}: **{'like' if m['polarity'] != 'dislike' else 'not this'}**"
                         f"{' · ' + ', '.join(m['chips']) if m['chips'] else ''} · scope: {'rule' if m['scope'] == 'rule' else 'this one only'}"
                         f"{' · ★ One Inspiration' if m.get('inspiration') else ''}" + (f" — “{m['note']}”" if m["note"] else ""))
        lines.append("")
    lines += ["## Style facts (measured from the live page)", facts_md(st), "", "## Files", ", ".join(f"`{f}`" for f in files + [c["file"] for c in crops])]
    open(os.path.join(out_dir, "reference.md"), "w").write("\n".join(lines) + "\n")
    return {"item": item_id, "verdict": reac["verdict"] if reac else None, "crops": crops, "insp": insp, "numbers": numbers,
            "desktop": os.path.join(out_dir, "desktop.webp") if "desktop.webp" in files else None, "marks": marks}


def contact_sheet(paths, out):
    paths = [p for p in paths if p and os.path.exists(p)][:12]
    if not paths:
        return False
    W, H, cols = 480, 300, 4
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * W + (cols + 1) * 10, rows * H + (rows + 1) * 10), (19, 18, 17))
    for k, p in enumerate(paths):
        im = Image.open(p).convert("RGB").resize((W, H))
        sheet.paste(im, (10 + (k % cols) * (W + 10), 10 + (k // cols) * (H + 10)))
    save(sheet, out)
    return True


README = """# {owner_poss} design taste: export of {date}

This folder records **{owner_poss} design taste**, gathered by reacting to real websites and app screens in a private
design app, {app_name} (and to a set of deliberately generic AI-made pages, to learn what they *don't* want). It is
split by **taste profile** (use case): each profile in `profiles/` describes their taste for one kind of project, and each
one is meant to become **its own** design guide or skill. Nothing here is specific to one AI tool.

## What's inside

- `profiles/<profile>/profile.md`: the taste profile (rules they confirmed, anti-rules, measured tendencies, what their
  notes keep coming back to, One Inspirations, open questions). `board.webp` is a contact sheet of the designs they liked.
- `references/rNNNN/`: one folder per design they rated. `reference.md` gives the URL, the verdict, their **notes on the
  whole design**, which profiles it counts for, every pin and box note, and the style facts measured from the live page.
  `desktop.webp` and `phone.webp` are the first screens ({mode}). `marks-*.webp` show their pins (circles) and boxes
  (rectangles), numbered like the notes; red = they like that part, blue = "not this". `crop-N.webp` is mark N up close.
- `parts/<part>/liked|disliked/`: the same crops grouped by the part of the page they sit on (navigation, tables,
  forms, cards…), so you can see all their liked nav bars side by side. File names point back to `references/`.
- `slop/tells.md` and `slop/examples/`: AI-made pages they disliked and the "tells" they pinned on them.
{mine_line}- `primer.md`: the professional basics (checklists for type, spacing, contrast, targets, usability) the taste
  sits on, with sources. Taste decides the look; the primer keeps it usable.
- `data/*.jsonl`: the raw records (one JSON object per line); `data/schema.md` explains every field.

## How to read the evidence

- **Reference IDs** like `r0142` name a folder in `references/` (or `slop/examples/`).
- **Notes** come first: the note on the whole design says what they think of it; pins and boxes point at specifics.
- **Marks** are numbered per design; `reference.md` lists them in the same order as the numbers drawn on `marks-*.webp`.
- **Scope**: *this one only* means the note is about that design; *rule* means they want it applied generally.
- **One Inspiration** (★): the single thing they'd take from a design they liked.
- **Rules** were confirmed by the owner, one by one. **Tendencies** are numbers measured from their likes and were *not*
  confirmed. Treat them as defaults, not laws.

## Turning a profile into a design guide or skill

1. **One profile becomes one guide.** Don't merge profiles; they exist because taste differs by use case.
2. Start from **Rules** and **Anti-rules**. Treat **Tendencies** as defaults to follow unless there's a reason not to.
   Leave **Open questions** open (don't decide them for the owner).
3. Turn measured values into **concrete tokens**: font names, colour hex values, corner radius, spacing and type
   scale, using the numbers in the profile and in the evidence references' style facts.
4. Include **3 to 6 reference images** in the guide, each with one line on what to take from it (use their notes and
   One Inspirations, not your own reading).
5. Include an **"Avoid" section** built from the Anti-rules and `slop/tells.md`, and a short **"Basics"** section
   from `primer.md` (contrast, target size, line length), noting any place where their confirmed rules deliberately differ.
6. Say **which profile** the guide is for and the **export date** ({date}), so it can be refreshed from a later export.

## Privacy

The screenshots are other people's work, captured for private reference. Don't publish them or redistribute this folder.
"""

SCHEMA = """# data/ schema

All files are JSON Lines (one object per line). IDs match across files.

- `items.jsonl`: `item_id`, `ref` (reference folder), `kind` (web | slop | mine), `url`, `source`, `category`, `themes` (guessed tags).
- `reactions.jsonl`: `reaction_id`, `item_id`, `verdict` (like | dislike | skip | noted = notes or marks without a verdict), `note` (the note on the whole design), `chips` (what that note is about), `use_cases` (profile names), `just_vibe` (legacy), `created_at` (ISO date), `rerate_of` (the earlier reaction this one re-answered, or null).
- `marks.jsonl`: `mark_id`, `reaction_id`, `ref`, `number` (as drawn on `marks-*.webp`), `type` (pin | box), `view` (laptop | phone), `screen` (1 = first screen), `x`, `y`, `w`, `h` (fractions of that screen image), `polarity` (like | dislike = "not this"), `chips` (topics: colour, type, layout, density, spacing, shape, imagery, motion, copy, vibe), `note`, `scope` (this | rule), `inspiration` (true for the One Inspiration).
- `rules.jsonl`: `statement`, `kind` (rule | anti), `status` (confirmed | rejected), `use_case` (name, or null = every use case), `evidence` (`items`, `n` of `of` supporting designs, `base` = share among all captures), `decided_at`.
- `styles.jsonl`: `item_id`, `fonts`, `type_scale`, `palette`, `radius`, `density`: measured from the live page's DOM (laptop size). Colours are hex; sizes are CSS px.
"""


def build(con, use_case_ids=None, full=False, include_mine=False):
    os.makedirs(EXPORTS, exist_ok=True)
    date = time.strftime("%Y-%m-%d")
    owner = (store.get_pref(con, "owner_name", "") or "").strip()
    base = f"design-taste-{date}"
    name, n = base, 2
    while os.path.exists(os.path.join(EXPORTS, name + ".zip")):
        name, n = f"{base}-{n}", n + 1
    tmp = tempfile.mkdtemp(prefix="dbexport-")
    root = os.path.join(tmp, base)
    os.makedirs(root)
    ucs = [u for u in store.use_cases(con) if not use_case_ids or u["id"] in use_case_ids]
    ucnames = {u["id"]: u["name"] for u in store.use_cases(con)}
    numbers = {}
    # which items: current verdict like/dislike in a chosen use case (web), disliked/pinned slop, optionally Mine
    rows = con.execute("""SELECT i.id, i.kind, r.verdict, r.use_cases_json FROM items i
        JOIN reactions r ON r.id = (SELECT id FROM reactions WHERE item_id = i.id ORDER BY id DESC LIMIT 1)
        WHERE r.verdict IN ('like', 'dislike', 'noted')""").fetchall()
    chosen = {u["id"] for u in ucs}
    refs = {}
    for item_id, kind, verdict, ucj in rows:
        in_uc = bool(set(store.loads(ucj) or []) & chosen)
        if kind == "web" and in_uc:
            refs[item_id] = write_reference(con, os.path.join(root, "references", rid(item_id)), item_id, full, numbers)
        elif kind == "slop" and verdict == "dislike":
            refs[item_id] = write_reference(con, os.path.join(root, "slop", "examples", rid(item_id)), item_id, full, numbers)
        elif kind == "mine" and include_mine:
            refs[item_id] = write_reference(con, os.path.join(root, "projects", "versions", rid(item_id)), item_id, full, numbers)
    # parts/
    for item_id, ref in refs.items():
        kind = next(k for i, k, *_ in rows if i == item_id)
        if kind != "web":
            continue
        for c in ref["crops"]:
            pol = "disliked" if c["mark"]["polarity"] == "dislike" or ref["verdict"] == "dislike" else "liked"
            save(c["img"], os.path.join(root, "parts", c["part"], pol, f"{rid(item_id)}-{ref['numbers'][c['mark']['id']]}.webp"))
    # profiles/
    for u in ucs:
        likes = taste.rated_items(con, u["id"], "like")
        dislikes = taste.rated_items(con, u["id"], "dislike")
        if not likes and not dislikes:          # nothing rated for this use case: no empty profile
            continue
        d = os.path.join(root, "profiles", slug(u["name"]))
        os.makedirs(d, exist_ok=True)
        conf = taste.confirmed(con, u["id"])
        props = taste.proposals(con, u["id"])
        ten = taste.tendencies(con, u["id"])
        refs_str = lambda items: ", ".join(rid(i) for i in items[:8] if i in refs) or "—"
        L = [f"# {u['name']}: taste profile",
             f"Exported {date} · {len(likes) + len(dislikes)} rated ({len(likes)} liked, {len(dislikes)} disliked) · "
             f"{sum(r['kind'] == 'rule' for r in conf)} confirmed rules · {sum(r['kind'] == 'anti' for r in conf)} anti-rules", ""]
        for title, kind in (("Rules (confirmed by the owner)", "rule"), ("Anti-rules (confirmed by the owner)", "anti")):
            L.append(f"## {title}")
            rs = [r for r in conf if r["kind"] == kind]
            for k, r in enumerate(rs, 1):
                ev = f" ({r['n']} of {r['of']}; base rate {round(r['base'] * 100)}%)" if r["n"] and r["base"] is not None else ""
                rr = f" Survived rerating: {r['survived']} of {r['survived'] + r['reversed']}." if r["survived"] or r["reversed"] else ""
                L.append(f"{k}. {r['statement']}. Evidence: {refs_str(r['items'])}{ev}.{rr}" + ("" if not r["all"] else " Applies to every use case."))
            if not rs:
                L.append("None yet.")
            L.append("")
        if kind == "anti":
            pass
        L.append("## Tendencies (measured, not confirmed)")
        if ten:
            fmt = lambda pairs: ", ".join(f"{k} ({v})" for k, v in pairs) or "—"
            L += [f"- Heading fonts most liked: {fmt(ten['heading_fonts'])}", f"- Body fonts most liked: {fmt(ten['body_fonts'])}",
                  f"- Light vs dark: {round(ten['dark'] * 100)}% of likes are dark (all captures: {round(ten['dark_all'] * 100)}%)",
                  f"- Serif headings: {round(ten['serif'] * 100)}% of likes (all captures: {round(ten['serif_all'] * 100)}%)",
                  f"- Accent colours: {fmt(ten['accent_hues'])}", f"- Button corners: {fmt(ten['corners'])}", f"- Density: {fmt(ten['density'])}"]
        else:
            L.append("Not enough likes yet.")
        if ten and ten.get("note_chips"):
            L.append(f"- What their notes and marks are about most: {', '.join(f'{k} ({v})' for k, v in ten['note_chips'])}")
        notes = [(i, con.execute("SELECT note FROM reactions WHERE id=(SELECT id FROM reactions WHERE item_id=? ORDER BY id DESC LIMIT 1)", (i,)).fetchone()) for i in likes]
        notes = [(i, n[0].strip()) for i, n in notes if n and (n[0] or "").strip() and i in refs]
        if notes:
            L += ["", "## Notes on liked designs (their words)"] + [f"- {rid(i)}: {n}" for i, n in notes[:20]]
        L += ["", "## One Inspirations"]
        insp = [(i, refs[i]["insp"]) for i in likes if i in refs and refs[i]["insp"]]
        L += [f"- {rid(i)}: {m['note'] or ', '.join(m['chips']) or '(no note)'}" for i, m in insp] or ["None yet."]
        L += ["", "## Open questions"]
        oq = [f"- Proposed, not decided: {p['statement']}. {p['why']}" for p in props]
        for i in likes + dislikes:
            if con.execute("SELECT 1 FROM reactions WHERE item_id=? AND rerate_of IS NOT NULL AND verdict != 'like'", (i,)).fetchone():
                oq.append(f"- {rid(i)}: they changed their mind on rerating.")
        L += oq or ["None."]
        open(os.path.join(d, "profile.md"), "w").write("\n".join(L) + "\n")
        contact_sheet([refs[i]["desktop"] for i in likes if i in refs], os.path.join(d, "board.webp"))
    # slop/tells.md
    chips, notes = taste.slop_tells(con)
    from sessions import slop_score
    sc = slop_score(con)
    os.makedirs(os.path.join(root, "slop"), exist_ok=True)
    T = ["# AI tells the owner caught", "", f"They disliked {sc['spotted']} of the {sc['slop_rated']} AI-made pages they rated.", "",
         "## What their pins on AI pages were about (topic, count)"] + [f"- {c}: {n}" for c, n in chips] + ["", "## Their notes"] + \
        [f"- “{n}”" for n in notes] + ["", "Examples with their marks: `slop/examples/`."]
    open(os.path.join(root, "slop", "tells.md"), "w").write("\n".join(T) + "\n")
    # mine/<app>/fixes.md
    if include_mine:
        for app in con.execute("SELECT * FROM mine_apps").fetchall():
            items = [i for i, r in refs.items() if con.execute("SELECT 1 FROM items it JOIN sites s ON s.id=it.site_id WHERE it.id=? AND s.category=?",
                                                               (i, f"app:{app['id']}")).fetchone()]
            F = [f"# {app['name']}: fix list", "", f"URL: {app['url']}", ""]
            for i in items:
                for m in refs[i]["marks"]:
                    F.append(f"- [{'keep' if m['polarity'] != 'dislike' else 'fix'}] {rid(i)} mark {refs[i]['numbers'][m['id']]}: "
                             f"{m['note'] or ', '.join(m['chips']) or '(no note)'} (see `projects/versions/{rid(i)}/`)")
            if len(F) == 4:
                F.append("No marks yet.")
            os.makedirs(os.path.join(root, "projects", slug(app["name"])), exist_ok=True)
            open(os.path.join(root, "projects", slug(app["name"]), "fixes.md"), "w").write("\n".join(F) + "\n")
    # data/
    dd = os.path.join(root, "data")
    os.makedirs(dd)
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) if t else None
    with open(os.path.join(dd, "items.jsonl"), "w") as f:
        for i in refs:
            r = con.execute("SELECT i.kind, i.themes_json, s.url, s.final_url, s.found_via, s.category FROM items i JOIN sites s ON s.id=i.site_id WHERE i.id=?", (i,)).fetchone()
            f.write(json.dumps({"item_id": i, "ref": rid(i), "kind": r[0], "url": None if r[0] == "slop" else (r[3] or r[2]),
                                "source": r[4], "category": r[5], "themes": store.loads(r[1])}) + "\n")
    with open(os.path.join(dd, "reactions.jsonl"), "w") as f, open(os.path.join(dd, "marks.jsonl"), "w") as g:
        for i in refs:
            for r in con.execute("SELECT * FROM reactions WHERE item_id=? ORDER BY id", (i,)):
                f.write(json.dumps({"reaction_id": r["id"], "item_id": i, "verdict": r["verdict"], "note": r["note"] or "",
                                    "chips": store.loads(r["chips_json"]) or [],
                                    "use_cases": [ucnames.get(u) for u in (store.loads(r["use_cases_json"]) or [])],
                                    "just_vibe": bool(r["just_vibe"]), "created_at": iso(r["created_at"]), "rerate_of": r["rerate_of"]}) + "\n")
            for m in refs[i]["marks"]:
                cap = con.execute("SELECT viewport FROM captures WHERE id=?", (m["capture_id"],)).fetchone()
                g.write(json.dumps({"mark_id": m["id"], "reaction_id": m["reaction_id"], "ref": rid(i), "number": refs[i]["numbers"][m["id"]],
                                    "type": m["type"], "view": "phone" if cap and cap[0] == "phone" else "laptop", "screen": m["screen"] + 1,
                                    "x": m["x"], "y": m["y"], "w": m["w"], "h": m["h"], "polarity": m["polarity"], "chips": m["chips"],
                                    "note": m["note"], "scope": m["scope"], "inspiration": bool(m.get("inspiration"))}) + "\n")
    with open(os.path.join(dd, "rules.jsonl"), "w") as f:
        for r in con.execute("SELECT * FROM rules ORDER BY id"):
            if r["use_case_id"] is not None and r["use_case_id"] not in chosen:
                continue
            f.write(json.dumps({"statement": r["statement"], "kind": r["kind"], "status": r["status"],
                                "use_case": ucnames.get(r["use_case_id"]) if r["use_case_id"] else None,
                                "evidence": store.loads(r["evidence_json"]), "decided_at": iso(r["decided_at"])}) + "\n")
    with open(os.path.join(dd, "styles.jsonl"), "w") as f:
        for i, s in patterns.styles_for(con, list(refs)).items():
            f.write(json.dumps(dict({"item_id": i}, fonts=s["fonts"], type_scale=s["type"], palette=s["palette"], radius=s["radius"], density=s["density"])) + "\n")
    open(os.path.join(dd, "schema.md"), "w").write(SCHEMA)
    primer = next((p for p in (os.path.join(HERE, "docs", "primer.md"), os.path.join(HERE, "..", "design", "primer.md"))
                   if os.path.exists(p)), "")
    if os.path.exists(primer):
        shutil.copy(primer, os.path.join(root, "primer.md"))
    open(os.path.join(root, "README.md"), "w").write(README.format(app_name=CFG["app_name"],
        date=date, mode="Full export: every saved screen is included as `-sN`" if full else "Lite export: first screens only",
        mine_line="- `projects/<project>/fixes.md`: notes and marks on their own apps, as a fix list; `projects/versions/` has the captures.\n" if include_mine else "",
        owner_poss=(owner + "'s") if owner else "A person's"))
    # zip (images are already compressed: store them; deflate the text)
    path = os.path.join(EXPORTS, name + ".zip")
    with zipfile.ZipFile(path, "w") as z:
        for dirpath, _, files in os.walk(root):
            for fn in files:
                full_path = os.path.join(dirpath, fn)
                arc = os.path.relpath(full_path, tmp)
                z.write(full_path, arc, zipfile.ZIP_STORED if fn.endswith(".webp") else zipfile.ZIP_DEFLATED)
    shutil.rmtree(tmp, ignore_errors=True)
    db.log(con, "export", f"{name}.zip: {len(refs)} references, {len(ucs)} profiles, {'full' if full else 'lite'}{', mine' if include_mine else ''}")
    return name + ".zip"


def export_body(con):
    ucs = store.use_cases(con)
    files = sorted((f for f in os.listdir(EXPORTS) if f.endswith(".zip")), reverse=True) if os.path.isdir(EXPORTS) else []
    lst = "".join(f'<div class="ucrow"><a href="/exports/{f}">{f}</a><span class="dim mono">{os.path.getsize(os.path.join(EXPORTS, f)) // 1024:,} KB</span><span></span></div>' for f in files[:12])
    return f"""
<div class="shead"><h1>Export</h1><span class="dim">your taste as a zip: plain Markdown, JSON and images that any AI or person can read</span></div>
<div class="sess">
  <section class="panel"><header><h2>Build</h2></header><form id="exportform" class="pad expform">
    <h3>Use Cases <span class="dim">(each becomes its own profile)</span></h3>
    {''.join(f'<label><input type="checkbox" name="uc" value="{u["id"]}" checked> {html_escape(u["name"])}</label>' for u in ucs)}
    <h3>Size</h3>
    <label><input type="radio" name="mode" value="lite" checked> Lite: first screens and crops (smaller)</label>
    <label><input type="radio" name="mode" value="full"> Full: every saved screen</label>
    <h3>Projects</h3>
    <label><input type="checkbox" name="mine"> Include my projects' fix lists and captures <span class="dim">(their screens can show private details)</span></label>
    <div style="margin-top:14px"><button class="btn primary">Build the Zip</button> <span id="exportmsg" class="mono amber"></span></div>
    <p class="dim small" style="padding:10px 0 0">A copy stays in the <code>exports/</code> folder.</p>
  </form></section>
  <aside><section class="panel"><header><h2>Earlier Exports</h2></header>{lst or '<p class="dim pad">None yet.</p>'}</section></aside>
</div>"""


def html_escape(s):
    import html
    return html.escape(s)
