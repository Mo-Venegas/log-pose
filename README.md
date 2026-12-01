# Log Pose Studio

*The name is a working title.*

Log Pose Studio is a private web app for working out your design taste from real designs, not adjectives. It finds website and app designs on its own and captures each one at laptop and phone size. You like or dislike them, write notes, and pin or box the exact part you mean. Over time it spots what your likes have in common, proposes rules for you to confirm, and exports your taste per use case as a zip. Any person or AI can turn that zip into a design guide.

![Discover, dark mode](media/discover-dark.png)

## Why

When an AI builds an interface from a vague brief, it reaches for the same safe defaults every time. "Make it clean and modern" doesn't help. A record of 200 real designs you reacted to does, especially with notes on what you liked about each one. This app collects that record without you having to gather screenshots by hand.

## What it does

- **Discover:** an endless feed of designs taken from public galleries and communities, captured fresh by the app. Each scrolled screen is its own page, at its true ratio.
- **The viewer:** like, dislike or skip, then write notes on the whole design. You can also pin a spot or draw a box, each with its own note. The same verdict tapped again takes it back.
- **Sessions:** a dozen designs from one theme (tables, forms, dark, editorial…), ending in a summary card.
- **Slop Hunt:** generated "AI default" pages are mixed into the feed and revealed after you react. Your record of spotting them shows which AI tells you notice.
- **Taste:** rules and anti-rules proposed from your ratings by plain statistics, which you confirm or reject. Also tendencies (fonts, light or dark, corners, density).
- **Projects:** capture your own apps and rate them like any other design. Their notes become a fix list.
- **Export:** a zip of Markdown, JSON and images, one profile per use case. No AI is called at runtime; turning a profile into a guide is up to you or your AI.

![The viewer, light mode](media/viewer-light.png)

<img src="media/phone-dark.png" alt="The viewer on a phone" width="280">

## Run it

You need Python 3.10 or newer and a few hundred MB of disk.

```
git clone https://github.com/Mo-Venegas/log-pose.git && cd log-pose
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium        # the browser the app captures with
python3 server.py
```

Open http://127.0.0.1:8701. The first designs appear after a few minutes: each site is fetched politely, one at a time.

**Try it without reading any gallery:** `python3 tools/demo.py` captures the 40 built-in sample pages and adds a few made-up ratings, then `LPS_HARVEST=0 python3 server.py` opens it in demo mode. Nothing leaves your machine except font requests from those sample pages.

## Settings

Copy `config.example.json` to `config.json` and change what you need. Every setting can also be set as an environment variable (`LPS_PORT=8801`).

| Setting | Default | What it does |
| --- | --- | --- |
| `app_name` | Log Pose Studio | The name in the header and the tab |
| `host`, `port` | 127.0.0.1, 8701 | Where it listens. Use `0.0.0.0` to open it from your phone on the same network |
| `trusted_networks` | this machine only | Who may rate, mark, export and add projects. Everyone else gets a read-only view |
| `proxy_networks` | none | A reverse proxy's address range; its `X-Real-IP` header is then trusted |
| `harvest` | true | false = demo mode |
| `theme_toggle` | true | The light/dark button in the header (key T) |
| `timezone` | the system's | For dates on the pages and the capture browser, e.g. `Europe/Berlin` |
| `buffer` | 150 | Unrated designs kept ready; capturing pauses above this |
| `contact` | empty | A URL or email added to the fetcher's User-Agent, so site owners can reach you |
| `data_dir`, `exports_dir` | `data`, `exports` | Where the database, captures and zips go |

Reaching it from your phone: set `host` to `0.0.0.0` and add your home network (for example `192.168.1.0/24`) to `trusted_networks`. Don't expose it to the internet without a login in front of it. Read-only visitors can't change anything, but the captures are other people's work, kept for your private reference.

## Tests

```
python3 tests/smoke.py            # every page opens on an empty database; the read-only guard holds
python3 tests/check_contrast.py   # every text colour passes WCAG 2.2 in dark and light mode
python3 tests/check_scrub.py      # nothing personal or secret in the files git would publish
```

`check_scrub.py` also reads `tests/private-words.txt` if you create one: your own names, hostnames and addresses, one regular expression per line. That file is git-ignored.

## How it behaves

- **Polite:** one fetch and one browser at a time, at least 10 seconds between requests to the same host, and robots.txt honoured. Galleries supply links only; the app captures the live sites itself and never downloads a gallery's screenshots. It never logs in anywhere and never accepts cookie banners (it picks "reject" or "necessary only", or hides the banner).
- **Steady:** nothing moves while you use it. New designs wait behind a "New" pill, and the feed only grows at the bottom.
- **Local:** your ratings, notes and captures stay in `data/`. Exports include your own Projects only if you tick the box.

More in [docs/](docs/): [How It Works](docs/how-it-works.md), [Design Sources](docs/sources.md), [Export Format](docs/export-format.md), [Design Notes](docs/design-notes.md), and the [Design Primer](docs/primer.md) that goes into every export.

## How this was built

Directed by its owner and written with Claude (Anthropic) in Claude Code. The owner set the goals, made every design call and tested it on their own phone; Claude wrote the code, the checks and these docs. The app's rules came from the owner's verdicts on real designs, written down as they went.

## Licence

MIT, see [LICENSE](LICENSE). The bundled fonts (Schibsted Grotesk, IBM Plex Mono) are under the SIL Open Font License 1.1; their licence files are in `static/fonts/`.
