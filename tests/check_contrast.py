#!/usr/bin/env python3
"""Contrast test: fails if any text colour misses WCAG 2.2 on the surface it sits on.

Reads the colour tokens from static/board.css (every :root block, later ones win; a
`:root[data-theme=light]` block, if present, is checked as its own theme), then checks the
pairs the app really uses. Text needs 4.5:1 (SC 1.4.3); marks and borders 3:1 (SC 1.4.11).

Run: python3 tests/check_contrast.py        exit code 1 on any failure
Why: a colour change should never fail contrast quietly (work app review, 2026-11-30).
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CSS = os.path.join(HERE, "..", "static", "board.css")

# (text token, surface token, minimum). Tokens are CSS variable names without "--", or literal #hex.
PAIRS = [
    *[(t, s, 4.5) for t in ("ink", "muted", "dim", "amber", "sel", "blue", "mark")
      for s in ("bg", "surface", "surface2")],
    ("#ffffff", "mark-fill", 4.5),       # white text on filled needle buttons
    ("cream", "leather", 4.5), ("cream-dim", "leather", 4.5),
    ("cream", "leather-hi", 4.5), ("cream-dim", "leather-hi", 4.5),
    ("glass-ink", "#93dcc8", 4.5),       # dark text on the mint "selected" glass (its middle stop)
    ("wood-ink", "wood", 4.5),           # frame numbers on the wood strip
    ("bad", "surface", 3.0), ("good", "surface", 3.0),
]


def lum(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = sorted([lum(a), lum(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)


def themes(css):
    """{'dark': {token: #hex}, 'light': {...}} from the :root blocks."""
    out = {"dark": {}}
    for sel, body in re.findall(r"(:root[^{]*)\{([^}]*)\}", css):
        sel = re.sub(r"\s+", "", sel).replace("'", '"')
        if sel not in (":root", ':root[data-theme="light"]'):
            continue                        # a rule for one part of the page, not a palette
        name = "light" if "light" in sel else "dark"
        t = out.setdefault(name, dict(out["dark"]) if name == "light" else {})
        for k, v in re.findall(r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b", body):
            t[k] = v
    return out


def main():
    css = open(CSS, encoding="utf-8").read()
    bad = 0
    for name, tok in themes(css).items():
        for a, b, need in PAIRS:
            ca, cb = (x if x.startswith("#") else tok.get(x) for x in (a, b))
            if not ca or not cb:
                continue                    # a token this theme doesn't define
            r = ratio(ca, cb)
            ok = r >= need
            bad += not ok
            if not ok or "-v" in sys.argv:
                print(f"{'ok  ' if ok else 'FAIL'} {name:5} {a:>10} on {b:<10} {r:5.2f}:1 (needs {need})")
    print(f"contrast: {'all pairs pass' if not bad else f'{bad} pair(s) fail'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
