# Changelog

## 1.0.0 (2026-12-01)

First public version.

- Discover feed, viewer with notes, pins and boxes, Sessions, Slop Hunt, Board, Taste, Projects, Export, Library.
- Settings file (`config.json`) and `LPS_*` environment variables; nothing personal hard-coded.
- Demo mode (`harvest: false`): only the built-in sample pages.
- Light mode beside the default dark one, remembered per browser (button in the header, or T).
- Fonts bundled; pages make no requests to font services.
- `tools/demo.py`: demo data (the sample pages plus made-up ratings).
- Tests: smoke test, contrast test (both themes), scrub test for personal data and secrets.
