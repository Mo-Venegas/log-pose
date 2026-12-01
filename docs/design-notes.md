# Design Notes

**The idea:** a ship's wrist compass that learns each island and points to the next (the "log pose"). Its materials give the app its colours, each in one place, as on the real object:

| Material | Where | Colour |
| --- | --- | --- |
| Leather strap | The top bar and the viewer's bar, with brass rivets at the ends | #3b2a1f to #4a3527 |
| Wood case | Each card's top strip; frame numbers in dark ink | #b48a68 |
| Brass | Rims, labels, counts, the progress-bar bezel | #e6c983 (dark mode), #74520f (light mode, as text) |
| Dial glass | Anything selected: a mint gradient with dark text | #93dcc8 |
| Needle red | Likes, pins, the main action; a small red-and-white needle before headings | #f0627f (dark), #ad2346 (light) |
| Sea blue | "Not this" marks | #7ab4e8 (dark), #285f99 (light) |

**Rules the look follows:**
- **The content is the brightest thing.** The screenshots are what you came for, so the chrome is a dark, warm, low-saturation charcoal and stays calmer than them. Warmth sits in a few placed materials, never as a tint over everything.
- **Dark first.** Dark is the default. Light mode is "the compass by day": warm paper and dark ink, with the materials kept in their places. It's a separate palette, not an inversion.
- **Measured, not eyeballed.** Every text colour passes WCAG 2.2 (4.5:1) on the surface it sits on, in both modes: `tests/check_contrast.py`.
- **Nothing moves under your hand.** New items wait behind a pill; pages never reload by themselves.
- **Everything can be taken back.** Tap the same verdict again to undo it, and an Undo shows after every change.
- **Fill the width.** Grids of cards fill a wide screen; phones get one column and a bottom bar for Like, Dislike, Skip, Pin and Box.
- **Labels in Title Case, sentences in sentence case.** Hover effects only where there's a mouse.

**Type:** Schibsted Grotesk for text, IBM Plex Mono for numbers, IDs and labels. Both are bundled.
