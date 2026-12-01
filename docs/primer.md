# Design primer: a starting point for someone who designs by ear

*Written for people who design by ear: the categories and checklists that books, guidelines and working
designers use, so there is a starting point before taste takes over.*

**How sure is each part?** Lines marked ✅ were checked against a source on 2026-11-08 (links at the bottom).
Lines marked ◇ are well-known guidance written from memory: check the source before treating them as exact.
This page gives you a vocabulary and a checklist. Your taste (the app's exports) decides the look; these basics
keep it usable.

## 1. How designers actually approach a screen

1. **Purpose first.** One sentence: who is this screen for and what do they do here? Everything else serves that.
2. **Content before chrome.** List the real things on the screen (real names, real numbers) and **rank them**.
   The ranking *is* the design: rank 1 gets the most visual weight, rank 5 gets the least.
3. **Layout and hierarchy.** Place things by rank, then make the ranking visible with size, weight, colour and
   position (top-left reads first in left-to-right languages) ◇.
4. **Type.** Pick one or two families, set a body size, and build a small scale of sizes from it.
5. **Spacing.** Use a fixed spacing scale; related things sit closer together than unrelated things (proximity) ◇.
6. **Colour last, and with jobs.** Neutrals carry most of the screen; a few colours each mean something
   (selected, primary action, success, error). This is the same rule as `DIRECTION.md` ("colour has jobs").
7. **States.** Empty, loading, error, too much content, hover/focus/pressed, disabled. AI-made screens usually
   show only the happy path.
8. **Check.** Squint test (does rank 1 still stand out when blurred?) ◇, contrast check, phone width, keyboard.

## 2. Vocabulary

**Parts of a screen** (the app's Parts themes and the export's `parts/` folders): navigation · top of page (hero) · content
blocks/sections · cards and lists · tables · forms and settings · search and filters · empty states · detail pages ·
onboarding · pricing · footers.

**Properties of a style** (the app's pin and box chips):

| Chip | What it covers | Words designers use |
|---|---|---|
| colour | palette, roles, contrast | neutrals, accent, semantic colours, contrast ratio |
| type | families, sizes, weights | typeface, type scale, x-height, line length, leading (line spacing) |
| layout | arrangement on the page | grid, columns, alignment, hierarchy, whitespace |
| density | how much fits on one screen | compact vs comfortable, information density |
| spacing | gaps and padding | spacing scale, rhythm, proximity, grouping |
| shape | corners, borders, shadows | radius, stroke, elevation |
| imagery | photos, illustration, icons | art direction, icon style, aspect ratio |
| motion | animation, transitions | easing, duration, reduced motion |
| copy | the words | microcopy, labels, tone, sentence case |
| vibe | the overall feeling | mood, personality, "feels like…" |

## 3. Starting-point checklist for a new screen

**Hierarchy**
- [ ] One clear rank-1 item per screen. If everything is bold, nothing is.
- [ ] Use weight and colour, not just size, to show rank; de-emphasise secondary text by making it lighter in
      colour rather than smaller ◇ (Refactoring UI's main point).

**Type**
- [ ] Body text 15–25 px on the web ✅ (Practical Typography). Dense tools often use 13–14 px,
      which is fine for data-heavy panels; long reading text should sit higher.
- [ ] Line length 45–90 characters ✅ (Practical Typography; Bringhurst's classic ideal is about 66 ◇).
- [ ] Line spacing 120–145% of the font size ✅.
- [ ] A small type scale (5 to 7 sizes), not a new size for every element ◇.
- [ ] At most two families; a second one only when it has a job (headings, numbers, code) ◇.

**Spacing and layout**
- [ ] A spacing scale (for example 4, 8, 12, 16, 24, 32, 48, 64 px; Material uses an 8 dp grid ◇).
- [ ] Group related items: less space inside a group than between groups ◇.
- [ ] Align to a few edges; don't centre everything (centred everything is an AI tell, see `DIRECTION.md`).

**Colour**
- [ ] Text contrast at least **4.5:1**, large text (24 px, or 19 px bold) at least **3:1** ✅ (WCAG 2.2 SC 1.4.3, AA).
- [ ] Icons, borders of inputs and focus rings at least **3:1** against what's next to them ✅ (SC 1.4.11).
- [ ] Every colour has a job; colour is never the only signal (add text or an icon) ◇.

**Controls**
- [ ] Click/tap targets at least **24×24 CSS px**, or spaced so a 24 px circle around each doesn't overlap a
      neighbour ✅ (WCAG 2.2 SC 2.5.8, AA). For thumbs, 44 px is the comfortable size (WCAG AAA 2.5.5 ✅;
      Apple's guidelines say 44 pt ◇).
- [ ] Controls look like controls (outlined or filled, not bare text) ◇.
- [ ] Visible focus for keyboard users ◇.

**States and content**
- [ ] Empty, loading, error and "lots of data" versions of the screen exist.
- [ ] Real nouns and counts in the copy ("3 decisions waiting"), Title Case for labels and sentence case for sentences, no marketing voice (`DIRECTION.md` rule 9).

## 4. The ten usability heuristics (Nielsen Norman Group)

The most-cited checklist for judging an interface, unchanged in substance since 1994 ✅. Titles confirmed in
the sources are marked ✅; the rest are from memory ◇:

1. Visibility of system status ✅: always show what's going on (saving, loading, fresh or stale data).
2. Match between the system and the real world ◇: the user's words, not the system's.
3. User control and freedom ◇: an obvious way out, undo.
4. Consistency and standards ◇: the same thing looks and works the same everywhere.
5. Error prevention ◇: make the mistake hard to make.
6. Recognition rather than recall ✅: show options; don't make people remember them.
7. Flexibility and efficiency of use ◇: shortcuts for experts (keyboard keys), simple paths for everyone.
8. Aesthetic and minimalist design ◇: every extra element competes with the important ones.
9. Help users recognise, diagnose and recover from errors ✅: plain words, the exact problem, a way forward.
10. Help and documentation ✅: best if not needed; if needed, short and task-focused.

## 5. Laws of UX worth knowing (◇, from Jon Yablonski's *Laws of UX*)

- **Jakob's law:** people expect your app to work like the others they use. Be different on purpose, not by accident.
- **Fitts's law:** bigger and closer targets are faster to hit. Put the main action where the hand already is.
- **Hick's law:** more choices means slower decisions. Fewer options per screen.
- **Aesthetic-usability effect:** people forgive more in things that look good. That's why taste matters,
  and also why a pretty screen can hide usability problems.

## 6. Where this comes from, and what to read first

| Source | Good for | Free online? |
|---|---|---|
| [Butterick's *Practical Typography*](https://practicaltypography.com/) — start with [Typography in ten minutes](https://practicaltypography.com/typography-in-ten-minutes.html) and the [summary of key rules](https://practicaltypography.com/summary-of-key-rules.html) | Type: sizes, line length, spacing | Yes |
| [WCAG 2.2, Target Size (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) and the contrast criteria | Hard accessibility minimums | Yes |
| Nielsen Norman Group, *10 Usability Heuristics* (nngroup.com) | Judging whether an interface works | Yes |
| Wathan & Schoger, *Refactoring UI* ◇ | Practical visual fixes for developers who design: hierarchy, spacing, colour | Paid book; some free articles |
| Robert Bringhurst, *The Elements of Typographic Style* ◇ | The classic on type | Paid book |
| Jon Yablonski, *Laws of UX* (lawsofux.com) ◇ | Psychology behind layout choices | Website free |
| Steve Krug, *Don't Make Me Think* ◇ | Plain-language usability | Paid book |
| Don Norman, *The Design of Everyday Things* ◇ | Why things are easy or hard to use | Paid book |
| Material Design, Apple Human Interface Guidelines, GOV.UK Design System ◇ | Worked examples of whole systems (the board captures their pages) | Yes |

Secondary sources used for checking: [DAISY KB on target size](https://kb.daisy.org/publishing/docs/wcag/target-size-minimum.html),
[Deque on target size](https://dequeuniversity.com/rules/axe/4.6/target-size), [BOIA on WCAG 2.2 target size](https://www.boia.org/blog/understanding-target-size-under-wcag-2.2-and-how-it-affects-people-with-disabilities),
[The Decision Lab on Nielsen's heuristics](https://thedecisionlab.com/reference-guide/design/nielsens-heuristics),
[CIRCA (U of Alberta) on the 10 heuristics](https://circa.cs.ualberta.ca/index.php/CIRCA:10_Usability_Heuristics_-_Nielson,_Jakob).

## 7. How this plugs into the app

- The chips table above is the meaning of the board's pin/box chips; the Parts list is its session themes.
- The export zip includes this file as `primer.md`, so a design guide built from your taste also carries these
  basics (taste decides the look; the checklist keeps it usable).
- Next refinement, once you have rated a few hundred designs: check which checklist items your likes break on purpose
  (for example dense 13 px tool text) and note them as your deliberate exceptions.
