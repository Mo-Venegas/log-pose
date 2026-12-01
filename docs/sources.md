# Design Sources

Galleries and communities have already filtered for quality. The app takes their **links** and captures the live sites itself. It never downloads their screenshots.

| Source | What it gives | How it's read |
| --- | --- | --- |
| Httpster | Type-led websites | Public list pages |
| Awwwards, Sites of the Day | Striking marketing sites | Public list pages (only paths robots.txt allows) |
| One Page Love | One-page sites | Public list pages (its feed is disallowed) |
| Minimal Gallery | Calm, minimal sites | Its RSS feed, then each post's outbound link |
| Hacker News, Show HN | Real products and tools | The public Algolia API |
| awesome-selfhosted | Live demos of self-hosted apps (real app screens, no login) | The list's README, "Demo" links only |
| awesome-design-systems | Design system sites | The list's README |
| A built-in list | Design systems' component pages and no-login demos (Carbon, Polaris, Primer, GOV.UK, Grafana Play…) | `SEEDS` in `harvest.py` |

**Tried and left out:** Reddit (its robots.txt disallows all crawling), and Land-book, Lapa Ninja, Siteinspire and Product Hunt (they answer an honest client with a bot challenge, which the app never tries to get past).

**Rules for every source:** one request at a time; at least 10 seconds between requests to the same host; robots.txt honoured for both the gallery and every captured site; a source that fails 3 times in a row is paused for a day. The fetcher's User-Agent says what it is (`LogPoseStudio/1.0`), plus your `contact` setting if you give one.

**Adding a source:** write a reader in `harvest.py` (a function that yields `{"url", "title", "category", "ref"}`) and add a row to `SOURCES`. Check the site's robots.txt and terms first.
