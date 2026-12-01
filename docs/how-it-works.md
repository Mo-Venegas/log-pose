# How It Works

One Python process does everything: a small web server (standard library only), a SQLite database and a background worker with one headless Chromium.

## The pipeline

1. **Harvest** (`harvest.py`). Each source is checked on its own schedule (daily for galleries, every few hours for Show HN). The app reads its public list or feed for site links and queues them. One request at a time, at least 10 seconds between requests to the same host. Robots.txt is read by its own parser, which follows RFC 9309, because Python's built-in one misreads some real files.
2. **Capture** (`capture.py`). For each queued site, the app checks that site's robots.txt, then opens it at 1440×900 (laptop) and 390×844 (phone). It rejects or necessary-only's any cookie banner, scrolls once to load lazy images, then saves the page **one screen at a time** (up to 8 laptop and 10 phone screens). If the site has a dark mode, it saves a dark first screen too. While the page is open it measures style facts: fonts (the ones really rendered), colours, sizes, corner radius, density and landmark parts.
3. **Junk filter.** Bot challenges, parked domains, error pages, login walls and near-blank pages are set aside, not shown. The Library's Rejected pile shows them with the reason, so the filter can be checked.
4. **Feed** (`store.py`, `extras.py`). Unrated designs, mixed by source and leaning toward sources whose designs you like (none drops out). About 1 in 15 is a generated sample page, and about 1 in 20 is an old like asked again.
5. **Taste** (`taste.py`, `patterns.py`). Plain statistics: a feature (dark background, serif headings, pill buttons, dense layout…) becomes a proposed rule when it shows up in at least 5 likes for a use case, in at least half of them, and at least 1.6 times as often as in everything captured. You decide each one: yes everywhere, only for this use case, or no.
6. **Export** (`export.py`). See [Export Format](export-format.md).

## Where things live

- `data/board.db`: sites, captures, style facts, reactions, marks, use cases, rules, sessions.
- `data/captures/<site id>/`: the screens as WebP.
- `exports/`: the zips.
- `slop/`: the generator and the 40 sample pages it made (`python3 slop/generate.py` makes a new set).

## Limits

- Sites that scroll sideways, or draw everything in WebGL, may come out as a single screen.
- Theme tags (dark, dense, editorial, minimal, playful, retro) are rough guesses; your chips and notes are what count.
- Style facts are measured from the live page and are usually right, but they haven't been audited at scale.
