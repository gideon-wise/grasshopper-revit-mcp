---
name: family-variants
description: Generate variants that stay in a building family's design language, scored for novelty and similarity. Use after a family has passed its checks.
---

# family-variants

1. Invariants never change. Knobs move only inside their `band` (`family.values` refuses anything else).
2. `family_variants` samples a seeded Latin hypercube (same seed, same set), checks each one builds, and scores:
   - **novelty**: mean normalised distance of the knobs from the original;
   - **similarity**: silhouette IoU with the original from fixed views, height-normalised.
3. In family = similarity ≥ 0.75 and novelty ≥ 0.08. The Pareto front of (novelty, similarity) is the shortlist.
4. Build each pick in Grasshopper with `gh_set_slider`, solve, check the same asserts as the original (floor count, no errors, areas match the oracle), bake to `WISE::GH_variants::<id>` with an offset, then put the sliders back.
5. Gate: the person picks. Log why they rejected the others (it tunes the bands).

## Known weakness
Silhouette IoU is a blunt measure: on the twisting-tower family every variant scored 0.89 to 0.97. Add an image-embedding score (DINOv2 or an architecture CLIP) on clay renders from fixed cameras before trusting the front with families whose silhouettes are similar.
