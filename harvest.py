"""Harvester: reads public lists and feeds for site URLs and queues them.

Galleries supply links, never pictures. Every fetch goes through `Fetcher`, which:
  * makes one request at a time, with >= 10 s between requests to the same host;
  * honours robots.txt for our user agent (cached per host for a day);
  * uses a plain, honest user agent with no personal details.
A source is checked no more often than its `every` interval, and is paused for a day after
3 consecutive failures (sources table). See docs/sources.md for the verification notes.
"""
import gzip, json, random, re, threading, time, urllib.error, urllib.request
import xml.etree.ElementTree as ET
from html import unescape
from urllib.parse import urljoin, urlparse, urlunparse, parse_qsl, urlencode

import db

from config import CFG
UA = "LogPoseStudio/1.0 (personal design reference; reads public lists only" + (f"; {CFG['contact']}" if CFG["contact"] else "") + ")"
HOST_GAP = 10.0          # seconds between requests to one host (docs/sources.md)
DAY = 86400

# Links we never queue: social sites, app stores, code hosts, video, docs-only places.
SKIP_HOSTS = re.compile(
    r"(^|\.)(twitter|x|facebook|instagram|linkedin|youtube|youtu|tiktok|pinterest|reddit|github|gitlab|"
    r"bitbucket|codeberg|sr\.ht|apps\.apple|play\.google|chrome\.google|chromewebstore\.google|"
    r"news\.ycombinator|producthunt|medium|substack|dribbble|behance|mobbin|discord|t|wa|threads|bsky|"
    r"huggingface|arxiv|npmjs|pypi|docs\.google|drive\.google|notion|figma|loom|vimeo|archive|"
    r"wikipedia|amazon|gumroad|patreon|kickstarter|itch|steampowered|store\.steampowered)\.[a-z.]+$"
)
SKIP_EXT = re.compile(r"\.(pdf|zip|png|jpe?g|gif|webp|mp4|mov|svg|dmg|exe|tar|gz)$", re.I)
STRIP_PARAMS = re.compile(r"^(ref|via|utm_.*|source|src|fbclid|gclid|mc_.*|_ga)$", re.I)


# ---------- URL helpers ----------

def clean_url(url):
    """Drop tracking/ref params and fragments; keep the page a source points to."""
    p = urlparse(url.strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not STRIP_PARAMS.match(k)]
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path or "/", "", urlencode(q), ""))


def norm_key(url):
    """Dedupe key: host without www + path without trailing slash."""
    p = urlparse(url)
    host = p.netloc.lower().split(":")[0]
    host = host[4:] if host.startswith("www.") else host
    path = p.path.rstrip("/").lower()
    return host + path


def domain_of(url):
    h = urlparse(url).netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def acceptable(url):
    if not url:
        return False
    p = urlparse(url)
    host = p.netloc.lower().split(":")[0]
    if (SKIP_HOSTS.search(host) and not host.endswith(".github.io")) or SKIP_EXT.search(p.path):
        return False
    if host.startswith(("go.", "click.", "track.", "links.")):   # marketing redirect hosts (sponsor slots)
        return False
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", host) or host in ("localhost",) or "." not in host:
        return False
    return True


# ---------- polite fetching ----------

class Robots:
    """robots.txt per RFC 9309: pick the group for our product token (else '*'), then the
    longest matching rule wins, Allow wins ties; '*' and '$' wildcards supported.
    (urllib.robotparser drops a trailing '?' from rules and ignores wildcards, so it both over-
    and under-blocks: it read Awwwards' 'Disallow: /websites/?' as 'Disallow: /websites/'.)"""
    TOKEN = "designboard"

    def __init__(self, text=None, allow_all=False, disallow_all=False):
        self.allow_all, self.disallow_all = allow_all, disallow_all
        self.rules = []
        if text is not None:
            self._parse(text)

    def _parse(self, text):
        groups, cur, last_was_agent = [], None, False
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            k, v = (x.strip() for x in line.split(":", 1))
            k = k.lower()
            if k == "user-agent":
                if not last_was_agent:
                    cur = {"agents": [], "rules": []}
                    groups.append(cur)
                cur["agents"].append(v.lower())
                last_was_agent = True
            elif k in ("allow", "disallow") and cur is not None:
                last_was_agent = False
                if v:
                    cur["rules"].append((k == "allow", v))
            else:
                last_was_agent = False
        mine = [g for g in groups if any(a != "*" and a in self.TOKEN for a in g["agents"])]
        star = [g for g in groups if "*" in g["agents"]]
        for g in (mine or star):
            self.rules += g["rules"]

    @staticmethod
    def _match(pattern, path):
        rx = "".join(".*" if c == "*" else ("$" if c == "$" and i == len(pattern) - 1 else re.escape(c))
                     for i, c in enumerate(pattern))
        return re.match(rx, path) is not None

    def can_fetch(self, url):
        if self.disallow_all:
            return False
        if self.allow_all:
            return True
        p = urlparse(url)
        path = (p.path or "/") + ("?" + p.query if p.query else "")
        best = None
        for allow, pat in self.rules:
            if self._match(pat, path):
                ln = len(pat)
                if best is None or ln > best[0] or (ln == best[0] and allow):
                    best = (ln, allow)
        return True if best is None else best[1]


class Fetcher:
    """One request at a time, per-host gaps, robots.txt honoured. Shared by harvest and capture."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last = {}        # host -> time of last request
        self.robots = {}      # host -> (fetched_at, RobotFileParser or None)

    def _wait(self, host, gap=HOST_GAP):
        t = self.last.get(host, 0) + gap - time.time()
        if t > 0:
            time.sleep(t)
        self.last[host] = time.time()

    def _raw(self, url, timeout=25, accept="*/*"):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept,
                                                   "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(8_000_000)
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return r.status, r.geturl(), body

    def allowed(self, url):
        """robots.txt check for our UA token. Unreachable robots.txt (4xx) = allowed (RFC 9309);
        5xx or network error = treat as disallowed for now (rechecked after a day)."""
        p = urlparse(url)
        host = p.netloc.lower()
        cached = self.robots.get(host)
        if not cached or time.time() - cached[0] > DAY:
            verdict = None
            with self.lock:
                self._wait(host)
                try:
                    _, _, body = self._raw(f"{p.scheme}://{host}/robots.txt", timeout=15)
                    text = body.decode("utf-8", "ignore")
                    if "<html" in text[:500].lower():   # some sites serve an HTML page as robots.txt
                        text = ""
                    verdict = Robots(text)
                except urllib.error.HTTPError as e:
                    # RFC 9309: 4xx = no restrictions; 5xx = assume complete disallow for now
                    verdict = Robots(allow_all=True) if 400 <= e.code < 500 else Robots(disallow_all=True)
                except Exception:
                    verdict = None
            self.robots[host] = cached = (time.time(), verdict)
        rp = cached[1]
        if rp is None:
            return False
        return rp.can_fetch(url)

    def get(self, url, accept="*/*"):
        if not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        host = urlparse(url).netloc.lower()
        with self.lock:
            self._wait(host)
            status, final, body = self._raw(url, accept=accept)
        return final, body.decode("utf-8", "ignore")

    def resolve(self, url):
        """Follow redirects (e.g. Product Hunt /r/p/ links) and return the final URL."""
        if not self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        host = urlparse(url).netloc.lower()
        with self.lock:
            self._wait(host)
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.geturl()


# ---------- source readers: each yields dicts {url, title?, category?, ref?} ----------

def hrefs(html):
    return [unescape(h) for h in re.findall(r'href="(https?://[^"]+)"', html)]


def read_httpster(f, src, state):
    # Home page lists the latest; style/type pages rotate one per run for category tags.
    pages = [("https://httpster.net/", None)]
    cats = state.get("cats") or []
    if not cats:
        _, home = f.get("https://httpster.net/")
        cats = sorted(set(re.findall(r'href="(/(?:style|type)/[a-z0-9-]+/)"', home)))
        state["cats"] = cats
    if cats:
        i = state.get("cat_i", 0) % len(cats)
        state["cat_i"] = i + 1
        pages.append(("https://httpster.net" + cats[i], cats[i].strip("/").split("/")[-1]))
    for page, cat in pages:
        _, html = f.get(page)
        for m in re.finditer(r'<a class="Preview__ext" href="([^"]+)"', html):
            yield {"url": unescape(m.group(1)), "category": cat, "ref": page}


def read_awwwards(f, src, state):
    # Sites of the Day, newest pages first, then one older page per run to walk the archive.
    n = state.get("page", 2) + 1
    state["page"] = n if n < 40 else 2
    for page in ["https://www.awwwards.com/websites/sites_of_the_day/",
                 f"https://www.awwwards.com/websites/sites_of_the_day/?page={n}"]:
        _, html = f.get(page)
        for h in hrefs(html):
            if "awwwards.com" not in h:
                yield {"url": h, "ref": page}


def read_onepagelove(f, src, state):
    # The RSS feed is disallowed in their robots.txt; list pages are allowed.
    n = state.get("page", 1) + 1
    state["page"] = n if n < 60 else 1
    for page in ["https://onepagelove.com/", f"https://onepagelove.com/page/{n}"]:
        _, html = f.get(page)
        for h in hrefs(html):
            if "ref=onepagelove" in h:
                yield {"url": h, "ref": page}


def read_minimal(f, src, state):
    # RSS lists posts; each post page carries the site link as ?ref=minimal.gallery.
    _, xml = f.get("https://minimal.gallery/feed/")
    seen = set(state.get("seen", []))
    root = ET.fromstring(xml)
    for it in root.iter("item"):
        link = (it.findtext("link") or "").strip()
        if not link or link in seen:
            continue
        cats = [c.text for c in it.findall("category") if c.text and c.text != "Uncategorized"]
        try:
            _, html = f.get(link)
        except Exception:
            continue
        seen.add(link)
        for h in hrefs(html):
            if "ref=minimal.gallery" in h:
                yield {"url": h, "title": it.findtext("title"), "category": ",".join(cats).lower() or None,
                       "ref": link}
                break
    state["seen"] = list(seen)[-300:]


def read_hn(f, src, state):
    # Show HN posts from the last 10 days with some traction (points filter = light quality bar).
    since = int(time.time() - 10 * DAY)
    url = ("https://hn.algolia.com/api/v1/search?tags=show_hn&hitsPerPage=60"
           f"&numericFilters=points%3E15,created_at_i%3E{since}")
    _, body = f.get(url, accept="application/json")
    for h in json.loads(body).get("hits", []):
        if h.get("url"):
            title = re.sub(r"^Show HN:\s*", "", h.get("title") or "")
            yield {"url": h["url"], "title": title[:200],
                   "ref": f"https://news.ycombinator.com/item?id={h.get('objectID')}"}


def read_producthunt(f, src, state):
    # Atom feed; the outbound link is a /r/p/ redirect (allowed by their robots.txt), resolved here.
    _, xml = f.get("https://www.producthunt.com/feed", accept="application/atom+xml")
    ns = {"a": "http://www.w3.org/2005/Atom"}
    seen = set(state.get("seen", []))
    entries = ET.fromstring(xml).findall("a:entry", ns)
    for e in entries[:25]:
        content = unescape(e.findtext("a:content", "", ns))
        m = re.search(r'href="(https://www\.producthunt\.com/r/p/[^"]+)"', content)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        try:
            final = f.resolve(m.group(1))
        except Exception:
            continue
        yield {"url": final, "title": e.findtext("a:title", "", ns)[:200], "ref": m.group(1)}
    state["seen"] = list(seen)[-500:]


def read_selfhosted(f, src, state):
    # awesome-selfhosted "Demo" links: real app UI. Login walls are caught by the junk filter.
    _, md = f.get("https://raw.githubusercontent.com/awesome-selfhosted/awesome-selfhosted/master/README.md")
    demos = re.findall(r"^- \[([^\]]+)\]\([^)]*\) - .*?\[Demo\]\((https?://[^)]+)\)", md, re.M)
    random.shuffle(demos)
    for name, url in demos[:20]:          # a small sample per run; the README has ~380 demos
        yield {"url": url, "title": name, "category": "app-demo", "ref": "awesome-selfhosted"}


def read_design_systems(f, src, state):
    # awesome-design-systems README: design-system home pages. A sample per run.
    _, md = f.get("https://raw.githubusercontent.com/alexpate/awesome-design-systems/master/README.md")
    rows = re.findall(r"^\|\s*\[([^\]]+)\]\((https?://[^)]+)\)", md, re.M)
    random.shuffle(rows)
    for name, url in rows[:15]:
        yield {"url": url, "title": name, "category": "design-system", "ref": "awesome-design-systems"}


# Fixed starting list (see docs/sources.md): component and example pages, plus no-login demos.
SEEDS = [
    ("https://carbondesignsystem.com/", "IBM Carbon"),
    ("https://carbondesignsystem.com/components/data-table/usage/", "Carbon data table"),
    ("https://polaris-react.shopify.com/", "Shopify Polaris"),
    ("https://atlassian.design/", "Atlassian Design System"),
    ("https://primer.style/", "GitHub Primer"),
    ("https://m3.material.io/", "Material 3"),
    ("https://fluent2.microsoft.design/", "Microsoft Fluent 2"),
    ("https://spectrum.adobe.com/", "Adobe Spectrum"),
    ("https://design-system.service.gov.uk/", "GOV.UK Design System"),
    ("https://ant.design/components/table", "Ant Design table"),
    ("https://mantine.dev/", "Mantine"),
    ("https://www.radix-ui.com/", "Radix"),
    ("https://ui.shadcn.com/examples/dashboard", "shadcn/ui dashboard example"),
    ("https://ui.shadcn.com/examples/tasks", "shadcn/ui tasks example"),
    ("https://play.grafana.org/", "Grafana Play"),
    ("https://demo.home-assistant.io/", "Home Assistant demo"),
    ("https://plausible.io/plausible.io", "Plausible public dashboard"),
]


def read_seeds(f, src, state):
    for url, title in SEEDS:
        yield {"url": url, "title": title, "category": "design-system", "ref": "seed list"}


# id, kind, url, reader, check interval (s). Verified 2026-11-08: see docs/sources.md.
SOURCES = [
    ("httpster", "gallery", "https://httpster.net/", read_httpster, DAY),
    ("awwwards-sotd", "gallery", "https://www.awwwards.com/websites/sites_of_the_day/", read_awwwards, DAY),
    ("onepagelove", "gallery", "https://onepagelove.com/", read_onepagelove, DAY),
    ("minimal-gallery", "gallery", "https://minimal.gallery/feed/", read_minimal, DAY),
    ("hn-show", "community", "https://hn.algolia.com/api/v1/search?tags=show_hn", read_hn, 6 * 3600),
    # producthunt: off (2026-11-08). The feed works, but /r/p/ redirects and product pages answer
    # our honest UA with a Cloudflare challenge (403). read_producthunt is kept for a later API option.
    ("selfhosted-demos", "appui", "https://github.com/awesome-selfhosted/awesome-selfhosted", read_selfhosted, 3 * DAY),
    ("design-systems", "appui", "https://github.com/alexpate/awesome-design-systems", read_design_systems, 3 * DAY),
    ("seeds", "seed", "built-in list", read_seeds, 30 * DAY),
]


def state_path(sid):
    return f"{db.DATA}/harvest-state-{sid}.json"


def load_state(sid):
    try:
        return json.load(open(state_path(sid)))
    except (OSError, ValueError):
        return {}


def save_state(sid, st):
    with open(state_path(sid), "w") as fh:
        json.dump(st, fh)


def queue_site(con, rec, sid):
    url = clean_url(rec["url"])
    if not acceptable(url):
        return False
    key = norm_key(url)
    cur = con.execute(
        "INSERT OR IGNORE INTO sites(url, norm, domain, found_via, found_ref, category, title, found_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (url, key, domain_of(url), sid, rec.get("ref"), rec.get("category"), rec.get("title"), time.time()))
    return cur.rowcount == 1


def due_sources(con):
    now = time.time()
    out = []
    for sid, kind, url, reader, every in SOURCES:
        con.execute("INSERT OR IGNORE INTO sources(id, kind, url) VALUES(?,?,?)", (sid, kind, url))
        row = con.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
        if row["paused_until"] and row["paused_until"] > now:
            continue
        if row["last_checked"] and now - row["last_checked"] < every:
            continue
        out.append((sid, reader))
    con.commit()
    return out


def run_source(con, f, sid, reader, limit=None):
    """Read one source and queue what it lists. Returns the number of new sites."""
    st = load_state(sid)
    new = seen = 0
    try:
        for rec in reader(f, sid, st):
            seen += 1
            if queue_site(con, rec, sid):
                new += 1
            if limit and new >= limit:
                break
        con.execute("UPDATE sources SET last_checked=?, ok_count=ok_count+1, consecutive_fails=0, "
                    "last_error=NULL WHERE id=?", (time.time(), sid))
        con.commit()
        save_state(sid, st)
        db.log(con, "harvest", f"{sid}: {seen} links, {new} new")
    except Exception as e:
        row = con.execute("SELECT consecutive_fails FROM sources WHERE id=?", (sid,)).fetchone()
        fails = (row[0] or 0) + 1
        paused = time.time() + DAY if fails >= 3 else None
        con.execute("UPDATE sources SET last_checked=?, fail_count=fail_count+1, consecutive_fails=?, "
                    "paused_until=?, last_error=? WHERE id=?",
                    (time.time(), fails, paused, f"{type(e).__name__}: {e}"[:300], sid))
        con.commit()
        save_state(sid, st)
        db.log(con, "harvest-error", f"{sid}: {type(e).__name__}: {e}" + (" (paused 1 day)" if paused else ""))
    return new


if __name__ == "__main__":
    # Manual one-off: python3 harvest.py [source-id ...]  (respects the same gaps)
    import sys
    con = db.init()
    f = Fetcher()
    want = set(sys.argv[1:])
    for sid, reader in [(s[0], s[3]) for s in SOURCES if not want or s[0] in want]:
        run_source(con, f, sid, reader)
