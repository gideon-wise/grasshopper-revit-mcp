# -*- coding: utf-8 -*-
"""Variants that stay inside a family's design language.

1. Invariants are fixed. Knobs are sampled inside their bands (Latin hypercube, seeded: same seed, same variants).
2. Each variant is scored twice:
     novelty     mean normalised distance of its knobs from the original (0 = identical, 1 = opposite band edges)
     similarity  silhouette IoU with the original, averaged over fixed views (height-normalised)
3. A variant is "in family" when similarity >= min_similarity (default 0.75) and it builds (no geometry error).
4. The Pareto front of (novelty, similarity) is the shortlist a person picks from.
"""
import random

from . import family as fam
from . import gherkin
from . import torso
from . import tower

FAMILIES = {"twisting-tower": tower, "diagrid-tower": gherkin, "segmented-twist-tower": torso}


def geometry(spec):
    """The geometry module for a family spec."""
    try:
        return FAMILIES[spec["family"]]
    except KeyError:
        raise fam.SpecError("no geometry for family %r (known: %s)" % (spec.get("family"), ", ".join(FAMILIES)))


def edge_check(spec):
    """Build every knob at both ends of its band (others at their values). Returns the failures.

    Catches bands that contradict the geometry before anything reaches Grasshopper. The first
    Turning Torso run found its side band started below the size where the core fits.
    """
    geom = geometry(spec)
    fails = []
    for k in fam.knobs(spec):
        for v in spec["parameters"][k]["band"]:
            try:
                vals = fam.values(spec, {k: v})
                geom.check(vals)
                geom.metrics(vals)
            except (ValueError, fam.SpecError) as e:
                fails.append({"knob": k, "value": v, "error": str(e)})
    return fails


def latin_hypercube(n, dims, seed):
    rng = random.Random(seed)
    cols = []
    for _ in range(dims):
        cells = [(i + rng.random()) / n for i in range(n)]
        rng.shuffle(cells)
        cols.append(cells)
    return [[cols[d][i] for d in range(dims)] for i in range(n)]


def _round(spec, k, v):
    p = spec["parameters"][k]
    if p.get("integer"):
        return int(round(v))
    step = p.get("step")
    if step:
        v = round(v / step) * step
    return round(v, p.get("decimals", 3))


def sample(spec, n=12, seed=1, only=None):
    ks = [k for k in fam.knobs(spec) if (only is None or k in only)]
    rows = latin_hypercube(n, len(ks), seed)
    out = []
    for i, row in enumerate(rows):
        ov = {}
        for k, u in zip(ks, row):
            lo, hi = spec["parameters"][k]["band"]
            ov[k] = _round(spec, k, lo + u * (hi - lo))
        out.append({"id": "v%02d" % (i + 1), "overrides": ov})
    return out


def novelty(spec, overrides):
    ks = fam.knobs(spec)
    if not ks:
        return 0.0
    s = 0.0
    for k in ks:
        p = spec["parameters"][k]
        lo, hi = p["band"]
        if hi <= lo:
            continue
        v = overrides.get(k, p["value"])
        s += abs(v - p["value"]) / float(hi - lo)
    return s / len(ks)


def similarity(base_values, values, geom=tower):
    views = geom.VIEWS
    tot = 0.0
    for v in views:
        tot += geom.iou(geom.silhouette(base_values, v), geom.silhouette(values, v))
    return tot / len(views)


def score(spec, candidates, min_similarity=0.75, min_novelty=0.08):
    base = fam.values(spec)
    geom = geometry(spec)
    scored = []
    for c in candidates:
        r = dict(c)
        try:
            vals = fam.values(spec, c["overrides"])
            geom.check(vals)
            r["metrics"] = geom.metrics(vals)
            r["novelty"] = round(novelty(spec, c["overrides"]), 3)
            r["similarity"] = round(similarity(base, vals, geom), 3)
            r["in_family"] = r["similarity"] >= min_similarity and r["novelty"] >= min_novelty
            r["why"] = [] if r["in_family"] else (
                (["too far from the original (similarity %.2f < %.2f)" % (r["similarity"], min_similarity)] if r["similarity"] < min_similarity else [])
                + (["too close to the original (novelty %.2f < %.2f)" % (r["novelty"], min_novelty)] if r["novelty"] < min_novelty else []))
        except (ValueError, fam.SpecError) as e:
            r.update(in_family=False, why=["does not build: " + str(e)], novelty=None, similarity=None)
        scored.append(r)
    front = pareto([s for s in scored if s["in_family"]])
    for s in scored:
        s["on_front"] = s["id"] in front
    return scored


def pareto(items):
    """ids of items not dominated on (novelty up, similarity up)."""
    ids = []
    for a in items:
        dominated = False
        for b in items:
            if b is a:
                continue
            if b["novelty"] >= a["novelty"] and b["similarity"] >= a["similarity"] and (
                    b["novelty"] > a["novelty"] or b["similarity"] > a["similarity"]):
                dominated = True
                break
        if not dominated:
            ids.append(a["id"])
    return ids


def shortlist(spec, n=12, seed=1, pick=3, **kw):
    scored = score(spec, sample(spec, n, seed), **kw)
    front = sorted([s for s in scored if s["on_front"]], key=lambda s: -s["novelty"])
    rest = sorted([s for s in scored if s["in_family"] and not s["on_front"]], key=lambda s: -(s["novelty"] + s["similarity"]))
    picks = (front + rest)[:pick]
    return {"seed": seed, "sampled": n, "in_family": sum(1 for s in scored if s["in_family"]),
            "front": [s["id"] for s in front], "picks": [p["id"] for p in picks], "variants": scored}
