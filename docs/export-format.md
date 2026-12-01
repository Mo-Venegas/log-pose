# Export Format

The Export tab builds `exports/design-taste-YYYY-MM-DD.zip`. It holds plain Markdown, JSON Lines and WebP images: no files for any particular AI tool, so a person or any AI can read it. Each use case is its own **profile**, meant to become its own design guide.

```
README.md                  what the zip is and how to turn a profile into a guide
profiles/<profile>/
  profile.md               confirmed rules, anti-rules, measured tendencies, notes, open questions
  board.webp               a contact sheet of the liked designs
references/rNNNN/
  reference.md             URL, verdict, notes, profiles, every pin and box note, style facts
  desktop.webp, phone.webp first screens (a Full export adds every screen)
  marks-*.webp             pins and boxes drawn on, numbered like the notes (red = like, blue = not this)
  crop-N.webp              mark N up close
parts/<part>/liked|disliked/   the same crops grouped by page part (navigation, tables, forms…)
slop/tells.md, slop/examples/  AI-made pages you disliked and the tells you pinned
projects/                  only if you tick it: your own apps' fix lists
primer.md                  the design basics (docs/primer.md)
data/*.jsonl, data/schema.md   every record, with each field explained
```

**Lite** (the default) has first screens and crops; **Full** adds every saved screen. Use cases with nothing rated get no profile.

The zip's own README explains how to read the evidence and how to turn a profile into a guide: one profile per guide, rules before tendencies, measured values turned into concrete tokens, 3 to 6 reference images with one line each, and an Avoid section from the anti-rules and slop tells.

The screenshots in an export are other people's work, captured for private reference. Don't publish them.
