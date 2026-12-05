---
name: image-to-family
description: Turn photos, drawings or a building's name into a family spec (rules with sources) before any geometry. Use when recreating a real building parametrically.
---

# image-to-family

The vision model fills a schema; fixed code builds the graph (98% vs 68% execution success when models wrote low-level code directly, Zhu et al. 2026).

1. **Collect sources first.** Architect's papers, CTBUH, engineering papers. Quote the number and where it came from. Prefer primary sources.
2. **Fill the family spec** (`families/*.family.json`): each parameter has `value`, `basis`, `role` (knob or invariant), `range`, and for knobs a `band`. `measured` and `inferred` need a `source` that says how.
3. **Measure from images only what they can show.**
   - Floor count: count floor lines on a near-orthographic elevation (long lens).
   - Taper: silhouette width at height z over width at the base, after rectifying.
   - Twist: a corner on a helix projects as x(z) = r·sin(θ0 + kz); fit k from 2 to 3 views. Anything from one view is `inferred`, never `measured`.
   - Base size needs a scale: a site plan, a satellite image with a scale bar, or two known dimensions that agree.
4. **Write the invariants in words** (`invariants_note`): what makes it recognisable. These never vary.
5. **Asserts** for every published number (floor count, top height, total twist).
6. Run `family_check`. Show the person the open items (assumed and unknown). They approve or change them by name. That is the rules gate.

## Shanghai Tower example
`families/shanghai_tower.family.json`: 128 floors (CTBUH), 120° linear twist and ~55% exponential reduction (Gensler 2010), floor-to-floor inferred from the 583.4 m top occupied floor. Base size, side bulge, corner radius and taper curvature are not published: they are `assumed` and block the gate until approved.
