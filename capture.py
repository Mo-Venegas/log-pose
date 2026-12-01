"""Capture one site at desktop and phone size, read style facts from the live DOM, find parts,
and judge junk.

One Chromium for the whole worker (restarted every RESTART_EVERY captures to keep memory flat);
one context and page per viewport, closed right after. Nothing is clicked except cookie-banner
reject/necessary buttons. No logins, no cookies imported, fresh context every time.

Choices made on purpose:
  * Phone renders at device scale 2 directly (not 3 then downscaled): same pixels, a third
    of the memory, and Chromium/WebP both cap images at ~16k px.
  * No stitched full-page image: the page is saved as separate screens while scrolling (up to 8
    desktop / 10 phone), each its own page. Scroll-driven sites come out right this way.
  * Dark pass re-emulates prefers-color-scheme on the already-loaded page (no reload), and
    only keeps the result if the picture actually changed.
  * Part crops are not cut at capture time; bboxes are stored and crops are made when you
    react to a page (the Parts bin only shows reacted pages anyway).
"""
import io, json, math, os, re, statistics, time
from PIL import Image, ImageFilter

import db
from config import CFG

# cap = how far the lazy-load scroll goes (CSS px); screens = max screens saved per viewport.
DESKTOP = dict(w=1440, h=900, dsf=1, cap=12000, screens=8)
PHONE = dict(w=390, h=844, dsf=2, cap=9000, screens=10)
RESTART_EVERY = 20
WEBP_Q = 80

# ---------------- page scripts ----------------

CONSENT_JS = r"""
() => {
  // 1) known consent platforms: reject / necessary-only buttons
  const ids = ['#onetrust-reject-all-handler', '#CybotCookiebotDialogBodyButtonDecline',
    '#CybotCookiebotDialogBodyLevelButtonLevelOptinDeclineAll', '.didomi-continue-without-agreeing',
    '#didomi-notice-disagree-button', '.qc-cmp2-summary-buttons button[mode="secondary"]',
    '#truste-consent-required', '.cky-btn-reject', '#cmplz-deny', '.cmplz-deny',
    '[data-cookiefirst-action="reject"]', '.osano-cm-denyAll', '#hs-eu-decline-button',
    '.iubenda-cs-reject-btn', '[data-testid="uc-deny-all-button"]', '.cc-deny', '.termly-deny',
    '#wt-cli-reject-btn', '.fc-cta-do-not-consent', '#axeptio_btn_dismiss', '.cookie-notice-reject'];
  let clicked = 0;
  for (const s of ids) { try { const b = document.querySelector(s); if (b && b.offsetParent !== null) { b.click(); clicked++; } } catch (e) {} }
  // 2) buttons by text: reject / necessary only / decline. Never "accept".
  const re = /^(reject( all)?|decline( all)?|deny( all)?|refuse( all)?|only (necessary|essential|required)|(use )?(strictly )?necessary( cookies)?( only)?|essential( cookies)?( only)?|continue without (accepting|agreeing)|no,? thanks|i (do not|don't) accept|tout refuser|alle ablehnen|ablehnen|rechazar( todo)?|rifiuta( tutto)?)$/i;
  if (!clicked) {
    for (const b of document.querySelectorAll('button, [role=button], a')) {
      const t = (b.innerText || b.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
      if (t.length < 45 && re.test(t) && b.offsetParent !== null) { try { b.click(); clicked++; } catch (e) {} if (clicked > 1) break; }
    }
  }
  return clicked;
}
"""

# Hide fixed/sticky layers that cover >30% of the first screen; unlock scroll. Returns what's left.
OVERLAY_JS = r"""
() => {
  const vw = innerWidth, vh = innerHeight, area = vw * vh;
  let hidden = 0;
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed' && cs.position !== 'sticky') continue;
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    const w = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0));
    const h = Math.max(0, Math.min(r.bottom, vh) - Math.max(r.top, 0));
    if (w * h > 0.3 * area) {
      // a full-screen fixed *background* (canvas, video, gradient) is part of the design: keep
      // it if it sits behind content (z-index <= 0) or contains most of the page's text
      const z = parseInt(cs.zIndex) || 0;
      const txt = (el.innerText || '').length, all = (document.body.innerText || '').length || 1;
      if (z <= 0 && cs.position === 'fixed' && txt < 50) continue;
      if (txt / all > 0.5) continue;
      el.style.setProperty('display', 'none', 'important'); hidden++;
    }
  }
  // leftover consent banners with no reject option (e.g. only "Accept all" / "More options"):
  // hide them rather than accept. Fixed/sticky only, so normal page text is never touched.
  const cookieRe = /cookie|consent|gdpr|privacy (settings|preferences)|we use (cookies|tracking)/i;
  const cmpRe = /cookie|consent|gdpr|cmp|onetrust|cookiebot|didomi|usercentrics|truste|osano|iubenda|termly|klaro|tarteaucitron/i;
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed' && cs.position !== 'sticky') continue;
    if (cs.display === 'none') continue;
    const t = (el.innerText || '').slice(0, 2000);
    const idc = (el.id || '') + ' ' + (typeof el.className === 'string' ? el.className : '');
    if (el.matches('header, nav, [role=banner]') || el.querySelector('nav')) continue;
    if ((t.length < 1500 && cookieRe.test(t)) || cmpRe.test(idc)) { el.style.setProperty('display', 'none', 'important'); hidden++; }
  }
  for (const id of ['usercentrics-root', 'CybotCookiebotDialog', 'onetrust-consent-sdk', 'didomi-host', 'consent_blackbar', 'truste-consent-track', 'qc-cmp2-container']) {
    const el = document.getElementById(id); if (el) el.style.setProperty('display', 'none', 'important');
  }
  for (const el of [document.documentElement, document.body]) {
    if (!el) continue;
    const cs = getComputedStyle(el);
    if (cs.overflowY === 'hidden' || cs.overflow === 'hidden') { el.style.setProperty('overflow', 'visible', 'important'); el.style.setProperty('overflow-y', 'visible', 'important'); }
  }
  // how much of the first screen is still covered by a fixed layer with high z-index
  let covered = 0, n = 0;
  for (let i = 0; i < 6; i++) for (let j = 0; j < 6; j++) {
    n++;
    let el = document.elementFromPoint((i + .5) * vw / 6, (j + .5) * vh / 6);
    while (el && el !== document.body) {
      const cs = getComputedStyle(el);
      if (cs.position === 'fixed' && (parseInt(cs.zIndex) || 0) > 100) { covered++; break; }
      el = el.parentElement;
    }
  }
  return {hidden, covered: covered / n};
}
"""

SCROLL_JS = r"""
async (cap) => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const H = () => Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0);
  let y = 0, steps = 0;
  while (y < Math.min(H(), cap) && steps < 40) { y += innerHeight * 0.85; window.scrollTo(0, y); steps++; await sleep(220); }
  await sleep(400); window.scrollTo(0, 0); await sleep(300);
  return H();
}
"""

PAGE_FACTS_JS = r"""
() => {
  const vw = innerWidth, vh = innerHeight;
  const sx = scrollX, sy = scrollY;
  const docH = Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0);
  // any CSS colour (rgb, oklch, lab, color(...)) -> [r,g,b] by painting one pixel; null if mostly transparent
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const memo = new Map();
  const parse = c => {
    if (!c || c === 'transparent' || c === 'none') return null;
    if (memo.has(c)) return memo.get(c);
    let out = null;
    const m = c.match(/^rgba?\(([^)]+)\)$/);
    if (m) {
      const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(parseFloat); const a = p.length > 3 ? p[3] : 1;
      out = a < 0.5 ? null : [p[0], p[1], p[2]].map(v => Math.round(v));
    } else {
      cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
      const d = cx.getImageData(0, 0, 1, 1).data;
      out = d[3] < 128 ? null : [d[0], d[1], d[2]];
    }
    memo.set(c, out); return out;
  };
  const hex = c => c ? '#' + c.map(v => v.toString(16).padStart(2, '0')).join('') : null;
  const sat = c => { const mx = Math.max(...c), mn = Math.min(...c); return mx === 0 ? 0 : (mx - mn) / mx; };

  const all = Array.from(document.querySelectorAll('body *'));
  const vis = [];
  for (const el of all) {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    vis.push({el, cs, r: {x: r.left + sx, y: r.top + sy, w: r.width, h: r.height}});
  }
  const inFirst = r => r.y < vh && r.y + r.h > 0 && r.x < vw && r.x + r.w > 0;

  // ---- text: weight by chars x size^2 (≈ painted text area)
  const textAgg = {}, stackBest = {}, colorAgg = {};
  let firstChars = 0, totalChars = 0, firstEls = 0;
  const sizes = {}, sizeChars = {};
  for (const v of vis) {
    if (inFirst(v.r)) firstEls++;
    let chars = 0;
    for (const n of v.el.childNodes) if (n.nodeType === 3) chars += n.textContent.trim().length;
    if (!chars) continue;
    const fs = parseFloat(v.cs.fontSize) || 16;
    const w = chars * fs * fs * 0.6;
    const tag = v.el.tagName.toLowerCase();
    const stack = v.cs.fontFamily;
    const isH = /^h[1-6]$/.test(tag) || v.el.getAttribute('role') === 'heading';
    const k = stack + '|' + v.cs.fontWeight + '|' + Math.round(fs) + '|' + (isH ? 1 : 0);
    textAgg[k] = (textAgg[k] || 0) + w;
    sizes[Math.round(fs)] = (sizes[Math.round(fs)] || 0) + w;
    sizeChars[Math.round(fs)] = (sizeChars[Math.round(fs)] || 0) + chars;
    const col = parse(v.cs.color); if (col) { const h = hex(col); colorAgg[h] = (colorAgg[h] || 0) + w; }
    totalChars += chars;
    if (inFirst(v.r)) firstChars += chars;
    const sb = stackBest[stack];
    if (!sb || chars > sb.chars) stackBest[stack] = {chars, el: v.el};
  }
  // mark one element per font stack so Python can ask Chromium which font actually rendered
  let mi = 0;
  const stacks = Object.entries(stackBest).sort((a, b) => b[1].chars - a[1].chars).slice(0, 10);
  const marked = {};
  for (const [stack, o] of stacks) { o.el.setAttribute('data-dbf', String(mi)); marked[mi++] = stack; }

  // ---- backgrounds: grid sample over the page, deepest opaque background wins
  const bgEls = vis.filter(v => parse(v.cs.backgroundColor) || v.cs.backgroundImage !== 'none');
  const rootBg = parse(getComputedStyle(document.body).backgroundColor) || parse(getComputedStyle(document.documentElement).backgroundColor) || [255, 255, 255];
  const bgAgg = {}, bgFirst = {};
  const capH = Math.min(docH, 12000), step = 120, cols = 24;
  for (let y = 5; y < capH; y += step) for (let i = 0; i < cols; i++) {
    const x = (i + .5) * vw / cols;
    let hit = null;
    for (const v of bgEls) { const r = v.r; if (x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h) hit = v; }
    let key;
    if (!hit) key = hex(rootBg);
    else { const c = parse(hit.cs.backgroundColor); key = (hit.cs.backgroundImage !== 'none' && !c) ? 'image' : (c ? hex(c) : 'image'); }
    bgAgg[key] = (bgAgg[key] || 0) + 1;
    if (y < vh) bgFirst[key] = (bgFirst[key] || 0) + 1;
  }

  // ---- accents: saturated fills/text on controls and links
  const accentAgg = {};
  const ctrlSel = 'button, [role=button], input[type=submit], input[type=button], a';
  const controls = [], radiiCtrl = [];
  for (const v of vis) {
    if (!v.el.matches(ctrlSel)) continue;
    if (v.r.w > vw * 0.6 || v.r.h > 120) continue;
    const bg = parse(v.cs.backgroundColor), fg = parse(v.cs.color);
    const hasBox = !!bg || parseFloat(v.cs.borderTopWidth) > 0;
    if (bg && sat(bg) > 0.25) accentAgg[hex(bg)] = (accentAgg[hex(bg)] || 0) + v.r.w * v.r.h;
    if (fg && sat(fg) > 0.35) accentAgg[hex(fg)] = (accentAgg[hex(fg)] || 0) + v.r.w * 4;
    if (hasBox && (v.el.tagName !== 'A' || bg)) {
      const rad = parseFloat(v.cs.borderTopLeftRadius) || 0;
      radiiCtrl.push(rad >= v.r.h / 2 - 1 ? 999 : Math.round(rad));
      controls.push(1);
    }
  }
  const inputs = vis.filter(v => v.el.matches('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea'));
  const radiiInput = inputs.map(v => { const rad = parseFloat(v.cs.borderTopLeftRadius) || 0; return rad >= v.r.h / 2 - 1 ? 999 : Math.round(rad); });

  // ---- cards: repeated similar siblings with a fill, border, shadow or image
  const cardGroups = [], radiiCard = []; let cardShadow = 0, cardBorder = 0, cardN = 0;
  const seenParents = new Set();
  for (const v of vis) {
    const p = v.el.parentElement; if (!p || seenParents.has(p)) continue;
    seenParents.add(p);
    const kids = Array.from(p.children).map(k => ({k, r: k.getBoundingClientRect()})).filter(o => o.r.width >= 140 && o.r.height >= 80 && o.r.width < vw * 0.7);
    if (kids.length < 3) continue;
    const w0 = statistics_median(kids.map(o => o.r.width));
    const sim = kids.filter(o => Math.abs(o.r.width - w0) / w0 < 0.12 && o.k.tagName === kids[0].k.tagName);
    if (sim.length < 3) continue;
    let styled = 0;
    for (const o of sim) {
      const cs = getComputedStyle(o.k);
      const has = parse(cs.backgroundColor) || parseFloat(cs.borderTopWidth) > 0 || cs.boxShadow !== 'none' || o.k.querySelector('img,picture,video,svg');
      if (has) styled++;
      cardN++; if (cs.boxShadow !== 'none') cardShadow++; if (parseFloat(cs.borderTopWidth) > 0) cardBorder++;
      const rad = parseFloat(cs.borderTopLeftRadius) || 0; radiiCard.push(Math.round(rad));
    }
    if (styled >= 3) { const pr = p.getBoundingClientRect(); cardGroups.push({x: pr.left + sx, y: pr.top + sy, w: pr.width, h: pr.height, n: sim.length}); }
    if (cardGroups.length > 12) break;
  }
  function statistics_median(a) { const s = a.slice().sort((x, y) => x - y); return s[Math.floor(s.length / 2)] || 1; }

  // ---- spacing: vertical gaps between consecutive block siblings
  const gaps = [];
  for (const v of vis) {
    if (v.r.w < vw * 0.5) continue;
    const kids = Array.from(v.el.children).map(k => k.getBoundingClientRect()).filter(r => r.height > 20 && r.width > vw * 0.3);
    for (let i = 1; i < kids.length && gaps.length < 600; i++) { const g = kids[i].top - kids[i - 1].bottom; if (g >= 0 && g < 400) gaps.push(Math.round(g)); }
  }
  const shadowEls = vis.filter(v => v.cs.boxShadow !== 'none').length;

  // ---- parts (landmarks)
  const parts = [];
  const add = (kind, el, extra) => { const r = el.getBoundingClientRect(); if (r.width < 40 || r.height < 20) return;
    parts.push(Object.assign({kind, x: r.left + sx, y: r.top + sy, w: r.width, h: r.height}, extra || {})); };
  const header = Array.from(document.querySelectorAll('header, [role=banner]')).find(e => { const r = e.getBoundingClientRect(); return r.height > 20 && r.height < 500 && r.top + sy < 300; });
  if (header) add('header', header);
  const navs = Array.from(document.querySelectorAll('nav, [role=navigation]')).filter(e => e.getBoundingClientRect().width > 50);
  if (navs.length) add('nav', navs.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[0]);
  const footer = Array.from(document.querySelectorAll('footer, [role=contentinfo]')).pop();
  if (footer) add('footer', footer);
  for (const t of Array.from(document.querySelectorAll('table, [role=grid], [role=table]')).slice(0, 4))
    if (t.querySelectorAll('tr, [role=row]').length >= 3) add('table', t);
  for (const f of Array.from(document.querySelectorAll('form')).slice(0, 6)) {
    const n = Array.from(f.querySelectorAll('input:not([type=hidden]), select, textarea')).filter(e => e.offsetParent !== null).length;
    if (n >= 2) add('form', f, {inputs: n});
  }
  const search = document.querySelector('input[type=search], input[name*=search i], input[placeholder*=search i], [role=search]');
  if (search && search.offsetParent !== null) add('search', search.closest('form, [role=search]') || search);
  // top-level content blocks: the children of main (or of the widest single-child wrapper chain)
  let root = document.querySelector('main') || document.body;
  for (let d = 0; d < 6 && root.children.length === 1; d++) root = root.children[0];
  const blocks = Array.from(root.children).filter(e => { const r = e.getBoundingClientRect(); return r.height >= 160 && r.width >= vw * 0.6; });
  let heroDone = false;
  for (const b of blocks.slice(0, 30)) {
    if (b === header || b === footer || (header && b.contains(header))) continue;
    const r = b.getBoundingClientRect();
    const txt = (b.innerText || '').slice(0, 4000);
    const money = (txt.match(/[$€£]\s?\d+|\/\s?mo(nth)?\b|per (month|year|user)/gi) || []).length;
    if (!heroDone && r.top + sy < vh * 0.9) { add('hero', b); heroDone = true; continue; }
    add(money >= 2 && /pric|plan/i.test(txt) ? 'pricing' : 'section', b);
  }
  for (const g of cardGroups.slice(0, 6)) parts.push(Object.assign({kind: 'cards'}, g));

  const text = (document.body ? document.body.innerText : '') || '';
  return {
    title: document.title, docH, vw, vh,
    text: text.slice(0, 4000), totalChars, firstChars, firstEls, elCount: vis.length,
    passwordInputs: document.querySelectorAll('input[type=password]').length,
    forms: document.forms.length, links: document.links.length,
    imgs: document.images.length, canvas: document.querySelectorAll('canvas').length,
    metaScheme: (document.querySelector('meta[name=color-scheme]') || {}).content || '',
    textAgg, sizes, sizeChars, colorAgg, bgAgg, bgFirst, accentAgg, marked,
    radiiCtrl, radiiInput, radiiCard, cardN, cardShadow, cardBorder, shadowEls, gaps,
    parts,
  };
}
"""

DARK_HINT_JS = r"""
() => {
  let hint = false;
  try { for (const s of document.styleSheets) { let rules; try { rules = s.cssRules; } catch (e) { continue; }
    for (const r of rules) if (r.media && /prefers-color-scheme:\s*dark/.test(r.media.mediaText)) { hint = true; break; }
    if (hint) break; } } catch (e) {}
  return hint;
}
"""

# total scroll offset: the window plus any scrolled panel (sites that scroll inside a container)
SCROLL_STATE_JS = r"""
() => { let t = scrollY, n = 0;
  for (const e of document.querySelectorAll('body *')) { if (e.scrollTop > 0) t += e.scrollTop; if (++n > 5000) break; }
  return Math.round(t); }
"""

# ---------------- junk patterns ----------------

CHALLENGE = re.compile(r"just a moment|verify (that )?you are (a )?human|are you a robot|captcha|attention required|"
                       r"checking (if the site connection is secure|your browser)|security checkpoint|access denied|"
                       r"request (has been )?blocked|unusual traffic|enable javascript and cookies|ddos protection", re.I)
ERROR = re.compile(r"\b(404|not found|page not found|502|503|bad gateway|service unavailable|internal server error|"
                   r"site can.t be reached|application error|deployment (has failed|not found)|this page could not be found|"
                   r"there isn.t a github pages site here|domain not (found|configured)|no such app)\b", re.I)
PARKED = re.compile(r"get this domain|is available on godaddy|this domain is available|domain (is|may be) for sale|buy this domain|this domain (is parked|has expired)|parked (free|domain)|"
                    r"domain parking|hugedomains|afternic|sedo(parking)?\b|dan\.com|inquire about this domain", re.I)
LOGIN = re.compile(r"\b(log ?in|sign ?in|login|signin)\b", re.I)   # a bare password box (e.g. a pastebin) is not a wall


# ---------------- image helpers ----------------

def png_to_webp(png, path, max_h=None):
    im = Image.open(io.BytesIO(png)).convert("RGB")
    if max_h and im.height > max_h:
        im = im.crop((0, 0, im.width, max_h))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "WEBP", quality=WEBP_Q, method=4)
    return im


def detail(im):
    """Share of pixels on a sharp edge (0..1). Real first screens score >= ~0.033; a loader,
    black WebGL canvas or unfinished fade-in scores < ~0.012. Sparse dark designs can sit at 0.024, so the junk cut-off is 0.012 (2026-11-08)."""
    g = im.convert("L").resize((360, 225))
    h = g.filter(ImageFilter.FIND_EDGES).histogram()
    return sum(h[24:]) / (360 * 225)


def same_picture(a, b):
    """True if two screenshots are practically identical (under 0.3% of pixels differ visibly)."""
    from PIL import ImageChops
    x = a.convert("L").resize((240, 150))
    y = b.convert("L").resize((240, 150))
    hist = ImageChops.difference(x, y).histogram()
    return sum(hist[16:]) / (240 * 150) < 0.003


def phash(im):
    """64-bit DCT perceptual hash (hex)."""
    g = im.convert("L").resize((32, 32), Image.LANCZOS)
    px = list(g.get_flattened_data() if hasattr(g, 'get_flattened_data') else g.getdata())
    N = 32
    cos = [[math.cos((2 * x + 1) * u * math.pi / (2 * N)) for x in range(N)] for u in range(8)]
    rows = [[sum(px[y * N + x] * cos[u][x] for x in range(N)) for u in range(8)] for y in range(N)]
    coef = [sum(rows[y][u] * cos[v][y] for y in range(N)) for v in range(8) for u in range(8)]
    body = coef[1:]
    med = statistics.median(body)
    bits = "".join("1" if c > med else "0" for c in coef)
    return f"{int(bits, 2):016x}"


def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def flatness(im):
    """Share of the picture taken by its single most common colour (after coarse quantising)."""
    small = im.resize((96, 60)).quantize(colors=16)
    counts = sorted(small.getcolors(), reverse=True)
    return counts[0][0] / (96 * 60)


def pixel_palette(im, k=8):
    small = im.resize((160, int(160 * im.height / im.width) or 1)).convert("RGB")
    q = small.quantize(colors=k, method=Image.Quantize.MEDIANCUT, kmeans=2)
    pal = q.getpalette()
    total = small.width * small.height
    out = []
    for count, idx in sorted(q.getcolors(), reverse=True):
        r, g, b = pal[idx * 3: idx * 3 + 3]
        out.append({"hex": f"#{r:02x}{g:02x}{b:02x}", "share": round(count / total, 3)})
    return out


# ---------------- colour helpers ----------------

def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def lum(h):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def saturation(h):
    r, g, b = rgb(h)
    mx, mn = max(r, g, b), min(r, g, b)
    return 0 if mx == 0 else (mx - mn) / mx


def hue(h):
    import colorsys
    r, g, b = (c / 255 for c in rgb(h))
    return round(colorsys.rgb_to_hsv(r, g, b)[0] * 360)


def merge_colours(agg, top=8, dist=18):
    """Merge near-identical colours, return [{hex, share}] by weight."""
    items = sorted(((k, v) for k, v in agg.items() if k and k.startswith("#")), key=lambda kv: -kv[1])
    total = sum(v for _, v in agg.items()) or 1
    out = []
    for k, v in items:
        for o in out:
            if math.dist(rgb(o["hex"]), rgb(k)) < dist:
                o["w"] += v
                break
        else:
            out.append({"hex": k, "w": v})
    out.sort(key=lambda o: -o["w"])
    return [{"hex": o["hex"], "share": round(o["w"] / total, 3)} for o in out[:top]]


# ---------------- facts → styles ----------------

SERIF_NAMES = re.compile(r"serif|georgia|times|garamond|playfair|merriweather|lora|tiempos|freight|canela|sectra|"
                         r"baskerville|caslon|bodoni|didot|fraunces|newsreader|spectral|crimson|cormorant|domine|"
                         r"literata|source serif|pt serif|noto serif|ibm plex serif|reckless|editorial new|instrument serif|"
                         r"dm serif|gt alpina|ogg|recoleta|chap|tobias|financier|lyon", re.I)
MONO_NAMES = re.compile(r"mono|courier|consolas|menlo|code|jetbrains|fira code|space mono|ibm plex mono|sfmono|ocr", re.I)


def font_class(stack, rendered):
    name = (rendered or "") + " " + stack.split(",")[0]
    generic = stack.split(",")[-1].strip().strip('"').lower()
    if MONO_NAMES.search(name) or generic == "monospace":
        return "mono"
    if generic == "serif" or (SERIF_NAMES.search(name) and not re.search(r"sans", name, re.I)):
        return "serif"
    return "sans"


def build_styles(f, rendered):
    """Turn the raw page facts into the styles row."""
    total = sum(f["textAgg"].values()) or 1
    by_stack = {}
    for k, w in f["textAgg"].items():
        stack, weight, size, is_h = k.rsplit("|", 3)
        s = by_stack.setdefault(stack, {"w": 0, "head": 0, "weights": {}, "sizes": {}})
        s["w"] += w
        size = int(size)
        s["weights"][weight] = s["weights"].get(weight, 0) + w
        s["sizes"][size] = s["sizes"].get(size, 0) + w
        if is_h == "1":
            s["head"] += w
    # body size = the size with the most text weight; headings = h-tags or >= 1.4x body
    # body size = the size most *characters* are set in (area weighting let big headlines win)
    by_chars = f.get("sizeChars") or f["sizes"]
    body_size = max(by_chars.items(), key=lambda kv: kv[1])[0] if by_chars else 16
    body_size = int(body_size)
    for k, w in f["textAgg"].items():
        stack, weight, size, is_h = k.rsplit("|", 3)
        if is_h == "0" and int(size) >= 1.4 * body_size:
            by_stack[stack]["head"] += w
    stack_to_rendered = {f["marked"][i]: r for i, r in rendered.items() if i in f["marked"]}
    fonts = []
    for stack, s in sorted(by_stack.items(), key=lambda kv: -kv[1]["w"])[:6]:
        r = stack_to_rendered.get(stack) or {}
        fonts.append({
            "stack": stack[:160], "rendered": r.get("family"), "webfont": r.get("custom"),
            "class": font_class(stack, r.get("family")),
            "share": round(s["w"] / total, 3), "heading_share": round(s["head"] / (s["w"] or 1), 3),
            "top_weight": max(s["weights"].items(), key=lambda kv: kv[1])[0],
        })
    head = max(fonts, key=lambda x: x["share"] * x["heading_share"], default=None)
    body = max(fonts, key=lambda x: x["share"] * (1 - x["heading_share"]), default=None)
    fonts_json = {"heading": head and (head["rendered"] or head["stack"].split(",")[0].strip('" ')),
                  "heading_class": head and head["class"],
                  "body": body and (body["rendered"] or body["stack"].split(",")[0].strip('" ')),
                  "body_class": body and body["class"], "faces": fonts}
    sizes = sorted(((int(k), v) for k, v in f["sizes"].items()), key=lambda kv: -kv[1])
    st = sum(v for _, v in sizes) or 1
    type_scale = {"body": body_size, "max": max((k for k, v in sizes if v / st > 0.005), default=body_size),
                  "sizes": [{"px": k, "share": round(v / st, 3)} for k, v in sizes[:10]]}
    type_scale["ratio"] = round(type_scale["max"] / body_size, 2) if body_size else None

    bg = merge_colours({k: v for k, v in f["bgAgg"].items()}, top=6)
    bg_first = merge_colours(f["bgFirst"], top=4)
    img_share = round(f["bgAgg"].get("image", 0) / (sum(f["bgAgg"].values()) or 1), 3)
    text_cols = merge_colours(f["colorAgg"], top=4)
    accents = merge_colours(f["accentAgg"], top=4)
    dom_bg = (bg_first or bg or [{"hex": "#ffffff"}])[0]["hex"]
    palette = {"background": bg, "background_first_screen": bg_first, "image_background_share": img_share,
               "text": text_cols, "accent": accents, "dominant_bg": dom_bg,
               "scheme": "dark" if lum(dom_bg) < 0.18 else "light",
               "accent_hues": [hue(a["hex"]) for a in accents if saturation(a["hex"]) > 0.25]}

    def summary(vals):
        if not vals:
            return None
        return {"median": statistics.median_low(vals), "pill_share": round(sum(v == 999 for v in vals) / len(vals), 2),
                "n": len(vals)}
    radius = {"controls": summary(f["radiiCtrl"]), "inputs": summary(f["radiiInput"]), "cards": summary(f["radiiCard"]),
              "card_shadow_share": round(f["cardShadow"] / f["cardN"], 2) if f["cardN"] else None,
              "card_border_share": round(f["cardBorder"] / f["cardN"], 2) if f["cardN"] else None,
              "shadow_elements": f["shadowEls"]}
    gaps = f["gaps"]
    spacing = {"median_gap": statistics.median(gaps) if gaps else None,
               "p75_gap": sorted(gaps)[int(len(gaps) * .75)] if gaps else None, "n": len(gaps)}
    # density from text and element counts in the first screen (thresholds tuned on real data later)
    fc, fe = f["firstChars"], f["firstEls"]
    score = fc / 900 + fe / 400
    bucket = "airy" if score < 0.6 else ("balanced" if score < 1.6 else "dense")
    density = {"first_screen_chars": fc, "first_screen_elements": fe, "total_chars": f["totalChars"],
               "elements": f["elCount"], "page_height": f["docH"], "score": round(score, 2), "bucket": bucket}
    return {"fonts": fonts_json, "type_scale": type_scale, "palette": palette, "radius": radius,
            "spacing": spacing, "density": density}


def guess_themes(styles, parts, pixel_pal):
    """rough tags with no AI. Your chips correct these over time."""
    kinds = {p["kind"] for p in parts}
    t = []
    mapping = {"nav": "navigation", "header": "navigation", "hero": "hero", "table": "data-tables",
               "form": "forms-and-settings", "search": "search-and-filters", "cards": "cards-and-lists",
               "footer": "footers", "pricing": "pricing"}
    for k, theme in mapping.items():
        if k in kinds and theme not in t:
            t.append(theme)
    feel = []
    pal = styles["palette"]
    if pal["scheme"] == "dark":
        feel.append("dark")
    if styles["density"]["bucket"] == "dense":
        feel.append("dense-data")
    f = styles["fonts"]
    if f.get("heading_class") == "serif" or ((styles["type_scale"]["ratio"] or 0) >= 6
                                            and styles["density"]["bucket"] == "airy"):
        feel.append("editorial")
    if f.get("heading_class") == "mono" or f.get("body_class") == "mono":
        feel.append("retro")
    sat_px = [c for c in pixel_pal if saturation(c["hex"]) > 0.45 and 0.04 < lum(c["hex"]) < 0.9 and c["share"] > 0.03]
    hues = {round(hue(c["hex"]) / 40) for c in sat_px}
    if len(hues) >= 3:
        feel.append("colourful")
    ctrl = styles["radius"]["controls"] or {}
    if (ctrl.get("pill_share", 0) > 0.5 or (ctrl.get("median") or 0) >= 14) and len(hues) >= 2:
        feel.append("playful")
    if styles["density"]["bucket"] == "airy" and len(hues) <= 1 and not sat_px[:2]:
        feel.append("minimal")
    return {"parts": t, "feel": feel}


WEIGHT_WORDS = re.compile(r"\s+(thin|hairline|extra ?light|ultra ?light|light|book|regular|normal|roman|medium|"
                          r"semi ?bold|demi ?bold|bold|extra ?bold|ultra ?bold|heavy|black|italic|oblique|variable|vf)$", re.I)


def clean_family(name):
    """Platform names carry weights ("Manrope ExtraLight Medium"); keep the family only."""
    if not name:
        return name
    prev = None
    while prev != name:
        prev, name = name, WEIGHT_WORDS.sub("", name).strip()
    return name or prev


# ---------------- the capturer ----------------

class Capturer:
    def __init__(self, fetcher=None):
        self.pw = None
        self.browser = None
        self.count = 0
        self.fetcher = fetcher

    def start(self):
        from playwright.sync_api import sync_playwright
        if not self.pw:
            self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(args=["--disable-dev-shm-usage", "--mute-audio",
                                                     "--disable-background-networking"])
        ver = self.browser.version
        self.ua_desktop = (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                           f"Chrome/{ver} Safari/537.36")
        self.ua_phone = (f"Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
                         f"Chrome/{ver} Mobile Safari/537.36")

    def stop(self):
        try:
            if self.browser:
                self.browser.close()
        except Exception:
            pass
        self.browser = None

    def close(self):
        self.stop()
        if self.pw:
            self.pw.stop()
            self.pw = None

    def ensure(self):
        if self.browser and self.count >= RESTART_EVERY:
            self.stop()
            self.count = 0
        if not self.browser or not self.browser.is_connected():
            self.start()

    def rendered_fonts(self, page, marked):
        """Ask Chromium which platform font actually drew each marked element's text."""
        out = {}
        try:
            cdp = page.context.new_cdp_session(page)
            cdp.send("DOM.enable")
            cdp.send("CSS.enable")
            doc = cdp.send("DOM.getDocument", {"depth": 0})
            for i in list(marked.keys())[:10]:
                q = cdp.send("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": f'[data-dbf="{i}"]'})
                if not q.get("nodeId"):
                    continue
                fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": q["nodeId"]}).get("fonts", [])
                if fonts:
                    top = max(fonts, key=lambda x: x.get("glyphCount", 0))
                    out[i] = {"family": clean_family(top.get("familyName")), "raw": top.get("familyName"),
                              "custom": bool(top.get("isCustomFont"))}
            cdp.detach()
        except Exception as e:
            out["_error"] = str(e)[:200]
        out.pop("_error", None)
        return out

    def screens(self, page, vp, first_png):
        """The page as a user sees it, one screen at a time: [(scroll position, png), ...].
        Fixed headers repeat, as they do in real life; scroll-driven pages show each step.
        A step counts when the page really scrolled (the window, or a scrolling panel inside it),
        or, for smooth-scroll sites that move content with transforms, when a wheel turn changed
        the picture and it then held still (an autoplaying carousel never holds still)."""
        shot = lambda: page.screenshot(type="png", timeout=30000)
        pic = lambda png: Image.open(io.BytesIO(png))
        out = [(0, first_png)]
        prev = pic(first_png)
        y = 0
        for k in range(1, vp["screens"]):
            before = page.evaluate(SCROLL_STATE_JS)
            page.evaluate(f"window.scrollBy(0, {vp['h']})")
            page.wait_for_timeout(550)                           # reveal-on-scroll animations
            after = page.evaluate(SCROLL_STATE_JS)
            png = None
            if after <= before + 5:
                a = shot()
                page.mouse.move(vp["w"] / 2, vp["h"] / 2)
                page.mouse.wheel(0, vp["h"])
                page.wait_for_timeout(1000)
                after = page.evaluate(SCROLL_STATE_JS)
                if after <= before + 5:
                    b = shot()
                    page.wait_for_timeout(900)
                    c = shot()
                    if same_picture(pic(b), pic(c)) and not same_picture(pic(a), pic(b)):
                        png, after = c, y + vp["h"]                # transform-scrolled: position estimated
                    else:
                        break                                    # end of page (or only animation)
            if png is None:
                png = shot()
            im = pic(png)
            y = after
            if same_picture(prev, im):                           # scrolled, but nothing new to see
                continue
            out.append((y, png))
            prev = im
        return out

    def shoot(self, url, vp, outdir, prefix):
        """Load url in a fresh context at viewport vp; return dict with images, facts, status."""
        phone = vp is PHONE
        ctx = self.browser.new_context(
            viewport={"width": vp["w"], "height": vp["h"]}, device_scale_factor=vp["dsf"],
            is_mobile=phone, has_touch=phone, user_agent=self.ua_phone if phone else self.ua_desktop,
            locale="en-US", timezone_id=CFG["timezone"] or "UTC", color_scheme="light",
            service_workers="block", accept_downloads=False)
        page = ctx.new_page()
        ctx.on("page", lambda p: p.close())                     # close any popups the site opens
        page.set_default_timeout(20000)
        res = {"viewport": "phone" if phone else "desktop"}
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=35000)
            res["status"] = resp.status if resp else None
            try:
                page.wait_for_load_state("load", timeout=15000)
            except Exception:
                pass
            try:
                page.wait_for_load_state("networkidle", timeout=7000)
            except Exception:
                pass
            res["final_url"] = page.url
            page.wait_for_timeout(800)
            res["consent_clicks"] = page.evaluate(CONSENT_JS)
            if res["consent_clicks"]:
                page.wait_for_timeout(900)
            page.evaluate(SCROLL_JS, vp["cap"])
            try:
                page.wait_for_load_state("networkidle", timeout=4000)
            except Exception:
                pass
            page.wait_for_timeout(1000)                         # entrance animations
            res["overlay"] = page.evaluate(OVERLAY_JS)
            page.wait_for_timeout(200)
            # late content (WebGL scenes, fade-ins waiting for a pointer): nudge and wait, twice
            for _ in range(2):
                if detail(Image.open(io.BytesIO(page.screenshot(type="jpeg", quality=60)))) >= 0.04:
                    break
                for k in range(6):
                    page.mouse.move(vp["w"] * (0.2 + 0.12 * k), vp["h"] * (0.3 + 0.08 * k))
                    page.wait_for_timeout(120)
                page.wait_for_timeout(3000)
            facts = page.evaluate(PAGE_FACTS_JS)
            res["facts"] = facts
            res["rendered"] = self.rendered_fonts(page, facts["marked"]) if not phone else {}
            # consent scripts often inject their banner seconds after scrolling: hide again, last thing
            again = page.evaluate(OVERLAY_JS)
            res["overlay"]["hidden"] += again["hidden"]
            if again["hidden"]:
                page.wait_for_timeout(300)
            cap_h = min(facts["docH"], vp["cap"])
            first = page.screenshot(type="png", timeout=30000)
            res["first_png"] = first
            res["screens"] = self.screens(page, vp, first)
            res["cap_h"] = max(cap_h, vp["h"])
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(400)
            # dark pass: re-emulate the colour scheme on the loaded page; keep only if it changes
            hint = page.evaluate(DARK_HINT_JS) or "dark" in (facts.get("metaScheme") or "")
            res["dark_hint"] = bool(hint)
            if hint:
                page.emulate_media(color_scheme="dark")
                page.wait_for_timeout(700)
                res["dark_png"] = page.screenshot(type="png", timeout=30000)
        finally:
            try:
                page.close()
            finally:
                ctx.close()
        return res

    def capture(self, site, outdir):
        """Full pipeline for one site row. Returns a result dict; never raises for page problems."""
        self.ensure()
        self.count += 1
        url = site["url"]
        out = {"site_id": site["id"], "captures": [], "status": "captured", "reason": None}
        t0 = time.time()
        try:
            d = self.shoot(url, DESKTOP, outdir, "desktop")
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
            if "Target" in msg and "closed" in msg:
                self.stop()
            return dict(out, status="failed", reason=msg)
        out["final_url"] = d.get("final_url")
        f = d["facts"]
        verdict = judge(d)
        if verdict:
            out["status"], out["reason"] = verdict
            # keep a small first-screen image of junk for spot-checking the filter
            png_to_webp(d["first_png"], os.path.join(outdir, "rejected.webp"))
            return out
        # robots for a cross-domain redirect target
        if self.fetcher and out["final_url"]:
            from harvest import domain_of
            if domain_of(out["final_url"]) != domain_of(url) and not self.fetcher.allowed(out["final_url"]):
                return dict(out, status="blocked", reason="robots.txt (redirect target)")
        try:
            p = self.shoot(out["final_url"] or url, PHONE, outdir, "phone")
        except Exception as e:
            p = {"error": f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"}
        for res, name in ((d, "desktop"), (p, "phone")):
            if "first_png" not in res:
                continue
            first = png_to_webp(res["first_png"], os.path.join(outdir, f"{name}.webp"))
            screens = [{"path": f"{name}.webp", "y": 0}]
            for k, (y, png) in enumerate(res["screens"][1:], start=1):
                png_to_webp(png, os.path.join(outdir, f"{name}-s{k}.webp"))
                screens.append({"path": f"{name}-s{k}.webp", "y": y})
            ph = phash(first)
            cap = {"viewport": name, "scheme": "light", "first": f"{name}.webp", "full": None, "screens": screens,
                   "width": res["facts"]["vw"], "height": res["cap_h"], "full_height_px": None,
                   "page_height": res["facts"]["docH"], "phash": ph}
            cap["styles"] = build_styles(res["facts"], res.get("rendered") or {})
            cap["pixel_palette"] = pixel_palette(first)
            cap["flatness"] = round(flatness(first), 3)
            cap["parts"] = parts_to_fractions(res["facts"]["parts"], res["facts"]["vw"], res["cap_h"])
            out["captures"].append(cap)
            if res.get("dark_png"):
                dark = Image.open(io.BytesIO(res["dark_png"])).convert("RGB")
                dh = phash(dark)
                if hamming(dh, ph) >= 8:          # really changed
                    dark.save(os.path.join(outdir, f"{name}-dark.webp"), "WEBP", quality=WEBP_Q, method=4)
                    out["captures"].append({"viewport": name, "scheme": "dark", "first": f"{name}-dark.webp",
                                            "full": None, "screens": [{"path": f"{name}-dark.webp", "y": 0}],
                                            "width": res["facts"]["vw"], "height": res["facts"]["vh"],
                                            "phash": dh, "pixel_palette": pixel_palette(dark)})
        if p.get("error"):
            out["phone_error"] = p["error"]
        dc = out["captures"][0]
        dc["detail"] = round(detail(Image.open(os.path.join(outdir, "desktop.webp"))), 4)
        if dc["flatness"] > 0.985:
            out["status"], out["reason"] = "junk", f"first screen is one flat colour ({dc['flatness']:.0%})"
        elif dc["detail"] < 0.012:      # 0.028 rejected real dark, sparse sites (Spyker 0.024)
            out["status"], out["reason"] = "junk", f"first screen nearly empty after waiting (detail {dc['detail']:.3f})"
        if out["status"] == "junk":
            os.replace(os.path.join(outdir, "desktop.webp"), os.path.join(outdir, "rejected.webp"))
        out["seconds"] = round(time.time() - t0, 1)
        return out


def parts_to_fractions(parts, W, H):
    out = []
    for p in parts:
        if p["y"] >= H or p["w"] < 30 or p["h"] < 20:
            continue
        x, y = max(0, p["x"]), max(0, p["y"])
        w, h = min(p["w"], W - x), min(p["h"], H - y)
        if w <= 0 or h <= 0:
            continue
        out.append({"kind": p["kind"], "bbox": [round(x / W, 4), round(y / H, 4), round(w / W, 4), round(h / H, 4)]})
    return out


def judge(d):
    """Junk filter on the desktop load. Returns (status, reason) or None."""
    f = d["facts"]
    text = (f.get("title") or "") + "\n" + (f.get("text") or "")
    short = f["totalChars"] < 1500
    st = d.get("status")
    if CHALLENGE.search(text[:1500]) and short:
        return "blocked", "bot challenge / captcha"
    if PARKED.search(text):
        return "junk", "parked domain"
    if st and st >= 400 and short:
        return "junk", f"HTTP {st}"
    if ERROR.search(text[:600]) and f["totalChars"] < 600:
        return "junk", "error page"
    if f["passwordInputs"] and f["totalChars"] < 900 and LOGIN.search(text):
        return "blocked", "login wall"
    if f["totalChars"] < 25 and f["imgs"] < 2 and not f["canvas"]:
        # web-component apps (Home Assistant, Lit) keep their text in shadow DOM, invisible to innerText:
        # only call it blank if the picture is nearly empty too
        if detail(Image.open(io.BytesIO(d["first_png"]))) < 0.02:
            return "junk", "blank page"
    if d.get("overlay", {}).get("covered", 0) > 0.6:
        return "blocked", "first screen covered by an overlay"
    return None


if __name__ == "__main__":
    # Manual test: python3 capture.py URL  → writes into data/test/ and prints a summary
    import sys
    c = Capturer()
    od = os.path.join(db.DATA, "test")
    r = c.capture({"id": 0, "url": sys.argv[1]}, od)
    for cap in r["captures"]:
        cap.pop("parts", None)
    print(json.dumps(r, indent=1, default=str)[:6000])
    c.close()
