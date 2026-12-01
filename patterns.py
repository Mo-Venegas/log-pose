"""Pattern spotting, local statistics only.

A "feature" is a plain fact about a capture's style (dark background, serif headings, pill buttons…).
A pattern is a feature that is clearly more common among your likes than among everything captured.
Sessions use `spot()` on one session's likes; the Taste page uses it per use case.
"""
import store

# feature id -> (plain words for a sentence, test on the desktop styles dict)
FEATURES = {
    "scheme:dark": ("dark backgrounds", lambda s: s["palette"].get("scheme") == "dark"),
    "scheme:light": ("light backgrounds", lambda s: s["palette"].get("scheme") == "light"),
    "head:serif": ("serif headings", lambda s: s["fonts"].get("heading_class") == "serif"),
    "head:mono": ("monospace headings", lambda s: s["fonts"].get("heading_class") == "mono"),
    "head:sans": ("sans-serif headings", lambda s: s["fonts"].get("heading_class") == "sans"),
    "density:dense": ("dense layouts", lambda s: s["density"].get("bucket") == "dense"),
    "density:airy": ("airy, spacious layouts", lambda s: s["density"].get("bucket") == "airy"),
    "buttons:pill": ("pill-shaped buttons", lambda s: ((s["radius"].get("controls") or {}).get("pill_share") or 0) > .5),
    "buttons:sharp": ("square-cornered buttons (0–4 px)", lambda s: (s["radius"].get("controls") or {}).get("median") is not None
                      and (s["radius"]["controls"].get("pill_share") or 0) <= .5 and s["radius"]["controls"]["median"] <= 4),
    "type:big": ("very large headlines (6× body or more)", lambda s: (s["type"].get("ratio") or 0) >= 6),
    "webfont": ("custom web fonts", lambda s: any(f.get("webfont") for f in s["fonts"].get("faces", [])[:2])),
}


def styles_for(con, item_ids):
    """{item_id: styles dict} from each item's desktop light capture."""
    out = {}
    if not item_ids:
        return out
    q = ",".join("?" * len(item_ids))
    for r in con.execute(f"""SELECT i.id, st.fonts_json, st.palette_json, st.radius_json, st.density_json, st.type_scale_json
                             FROM items i JOIN captures c ON c.site_id = i.site_id AND c.viewport='desktop' AND c.scheme='light'
                             JOIN styles st ON st.capture_id = c.id WHERE i.id IN ({q})""", list(item_ids)):
        out[r[0]] = {"fonts": store.loads(r[1]) or {}, "palette": store.loads(r[2]) or {}, "radius": store.loads(r[3]) or {},
                     "density": store.loads(r[4]) or {}, "type": store.loads(r[5]) or {}}
    return out


def has(feature, s):
    try:
        return bool(FEATURES[feature][1](s))
    except (KeyError, TypeError, AttributeError):
        return False


def base_rates(con):
    ids = [r[0] for r in con.execute("SELECT i.id FROM items i JOIN sites s ON s.id = i.site_id WHERE s.status='captured'")]
    st = styles_for(con, ids)
    n = len(st) or 1
    return {f: sum(has(f, s) for s in st.values()) / n for f in FEATURES}, len(st)


def spot(con, liked_item_ids, min_support=3, min_share=0.6, min_lift=1.3):
    """Best pattern among these likes, or None: {feature, words, n, of, share, base, lift}."""
    st = styles_for(con, liked_item_ids)
    if len(st) < min_support:
        return None
    base, _ = base_rates(con)
    best = None
    for f in FEATURES:
        n = sum(has(f, s) for s in st.values())
        share = n / len(st)
        b = base.get(f) or 0.0
        lift = share / b if b else 9.9
        if n >= min_support and share >= min_share and lift >= min_lift:
            cand = {"feature": f, "words": FEATURES[f][0], "n": n, "of": len(st), "share": share, "base": b,
                    "lift": lift, "items": [i for i, s in st.items() if has(f, s)]}
            if not best or (cand["lift"], cand["n"]) > (best["lift"], best["n"]):
                best = cand
    return best
