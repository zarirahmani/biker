# Biker Demo — Presentation Prep

What's here:
- `01-outline.md` — slide-by-slide structure and what goes on each one.
- `02-script.md` — spoken narration for the Loom recording, timed to ~6-7 min.
- `architecture-diagrams.html` — two diagrams (agent request flow, and the
  cost-mechanism comparison). Open it in a browser.

None of this was built *in* Figma/Keynote/Loom/Motion — I can't operate those
apps directly. This is the content to build them from.

## Figma

- Open `architecture-diagrams.html` in a browser, screenshot each `<figure>`
  at high resolution, and trace/rebuild it in Figma as vector shapes — the
  SVG is deliberately simple (rects, lines, one arc, text) so it's fast to
  recreate with real Figma components instead of a pasted screenshot.
- For the phone mockup (slide 3), a screen recording or screenshot of the
  actual PWA at `bike.biker-app.uk` is more convincing than a redrawn mock —
  it's real, working software, so don't fake it.
- Keep one consistent accent color across every slide — the diagrams use
  `#2f6fed` for "the option that wins"; reuse that exact color everywhere
  (buttons, highlighted route line, etc.) so it reads as one system.

## Keynote (Magic Move)

Magic Move animates elements that are **the same object, same name/position
pattern, across two consecutive slides** — it's not "add a transition," it's
"literally reuse the object." Two places it's worth using here:

1. **Slides 4 → 5 → 6**: keep the architecture diagram's boxes in the exact
   same Keynote object across all three slides, just add/highlight different
   parts each time (grey out everything except the box you're explaining).
   Magic Move will smoothly zoom/refocus instead of hard-cutting.
2. **Fig. 2's two panels (slide 6)**: if you rebuild the cost diagram as two
   separate Keynote slides (one per panel) instead of one image, Magic Move
   between them makes the "same two roads, cost flips" point *land* — the
   quiet path visibly growing thicker and changing color as the slide
   transitions is a much stronger visual argument than a static side-by-side.

To use it: duplicate the slide, move/restyle the shared objects on the new
slide, then set the transition to Magic Move. Keynote does the interpolation.

## Loom

- Record in two passes: screen + voice for the slides (script in
  `02-script.md`), and a **separate** clean capture of the live demo on your
  phone (screen-mirror it, or just film the phone screen — either is fine).
  Stitching two clean takes beats one long take with a fumbled demo in the
  middle.
- Loom's built-in trim is enough to cut dead air between takes — you don't
  need to leave the room for retakes, just pause, redo the line, trim later.
- Keep total runtime under ~7 minutes if this is for a course review — the
  script is already budgeted to that length; don't pad it.

## Apple Motion / After Effects (optional — hero opening only)

Only worth the time if you're already comfortable in one of these — this is
the one piece I'd cut first if you're short on time, since the technical
content (slides 5-6) is what actually gets evaluated.

If you do it: the strongest motif given the actual product is a route line
drawing itself across a stylized London map, ending on the title card — it's
literally what the app does, so it doesn't feel like generic stock motion.
Keep it under 5 seconds; a long intro before content starts reads as padding
in a course submission.
