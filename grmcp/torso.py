# -*- coding: utf-8 -*-
"""Segmented twisting tower family geometry (after Santiago Calatrava's Turning Torso), pure Python.

Like tower.py and gherkin.py, this module is the offline oracle and runs inside the Grasshopper script.

Stack: `cubes` segments of `levels_per_cube` levels. In each cube the first level is the cantilevered
conical slab (a recessed "gap" level, plant and structure); the rest are housing floors.
Rotation is applied per level, linearly from 0 at level 0 to `twist_total` at the top level
(negative = clockwise seen from above). Plates do not scale with height.
Plan: a square of side `side` centred on the core, plus a triangular point of length `apex` on one side.
The three other walls bulge outward by `bulge` (sagitta). The point is where the spine attaches.
Core: circular, inner diameter `core_inner`, wall thickness tapering linearly from `wall_base` to `wall_top`.
Spine: a steel exoskeleton `spine_offset` beyond the point, following the twist, braced to each cube by
two horizontals (top of cube) and two diagonals (cube top to cube base), one each side of the point.

Kept IronPython 2.7 safe: no f-strings, no type hints.
"""
import math

DEG = math.pi / 180.0


def n_levels(p):
    return int(round(p["cubes"])) * int(round(p["levels_per_cube"]))


def level_z(p, i):
    return i * p["floor_to_floor"]


def rotation(p, i):
    L = n_levels(p)
    return p["twist_total"] * i / float(L - 1) if L > 1 else 0.0


def is_gap(p, i):
    return i % int(round(p["levels_per_cube"])) == 0


def check(p):
    if p["side"] <= 0 or p["apex"] <= 0:
        raise ValueError("side and apex must be positive")
    if p["bulge"] < 0 or p["bulge"] >= p["side"] / 2.0:
        raise ValueError("bulge must be between 0 and half the side")
    if p["gap_recess"] < 0 or p["gap_recess"] >= p["side"] / 2.0 - 1.0:
        raise ValueError("gap recess too deep")
    r_core = p["core_inner"] / 2.0 + max(p["wall_base"], p["wall_top"])
    if r_core >= p["side"] / 2.0 - 1.0:
        raise ValueError("core does not fit inside the square")
    if int(round(p["levels_per_cube"])) < 2 or int(round(p["cubes"])) < 2:
        raise ValueError("need at least 2 cubes of 2 levels")


def _rot(pt, deg):
    a = deg * DEG
    c, s = math.cos(a), math.sin(a)
    return (pt[0] * c - pt[1] * s, pt[0] * s + pt[1] * c)


def plate_segments(p, rot_deg, scale=1.0):
    """Closed outline, counter-clockwise: ('arc3', p0, pmid, p1) for curved walls, ('line', p0, p1) for the point."""
    h = p["side"] / 2.0 * scale
    a = p["apex"] * scale
    b = p["bulge"] * scale
    A, B, C, D = (-h, -h), (h, -h), (h, h), (-h, h)
    T = (h + a, 0.0)
    segs = [
        ("arc3", A, (0.0, -h - b), B),     # front wall, bulges outward (-y)
        ("line", B, T),                     # point
        ("line", T, C),
        ("arc3", C, (0.0, h + b), D),       # back wall (+y)
        ("arc3", D, (-h - b, 0.0), A),      # end wall (-x)
    ]
    out = []
    for s in segs:
        out.append((s[0],) + tuple(_rot(q, rot_deg) for q in s[1:]))
    return out


def _segment_area(chord, sag):
    if sag <= 0:
        return 0.0
    R = (chord * chord / 4.0 + sag * sag) / (2.0 * sag)
    th = 2.0 * math.asin(min(1.0, chord / (2.0 * R)))
    return 0.5 * R * R * (th - math.sin(th))


def plate_area(p, scale=1.0):
    h = p["side"] / 2.0 * scale
    a = p["apex"] * scale
    b = p["bulge"] * scale
    return (2 * h) ** 2 + 0.5 * (2 * h) * a + 3 * _segment_area(2 * h, b)


def levels(p):
    out = []
    for i in range(n_levels(p)):
        gap = is_gap(p, i)
        s = 1.0 - (p["gap_recess"] / (p["side"] / 2.0)) if gap else 1.0
        out.append({"index": i, "z": level_z(p, i), "rotation": rotation(p, i), "gap": gap, "scale": s})
    return out


def floors(p):
    """Housing floors only (the plates the checks count)."""
    return [f for f in levels(p) if not f["gap"]]


def core_rings(p, count=12):
    L = n_levels(p)
    top = level_z(p, L - 1) + p["crown"]
    rings = []
    for i in range(count + 1):
        z = top * i / float(count)
        t = z / top
        rings.append((z, p["core_inner"] / 2.0 + p["wall_base"] + (p["wall_top"] - p["wall_base"]) * t))
    return rings


def spine(p):
    """Lines ((x,y,z),(x,y,z)): the spine itself level by level, plus 2 horizontals and 2 diagonals per cube."""
    h = p["side"] / 2.0
    tip = h + p["apex"] + p["spine_offset"]
    L = n_levels(p)
    n = int(round(p["levels_per_cube"]))
    pts = []
    for i in range(L):
        x, y = _rot((tip, 0.0), rotation(p, i))
        pts.append((x, y, level_z(p, i)))
    top = level_z(p, L - 1) + p["crown"]
    xt, yt = _rot((tip, 0.0), rotation(p, L - 1))
    lines = [(pts[i], pts[i + 1]) for i in range(L - 1)]
    lines.append((pts[-1], (xt, yt, top)))
    for c in range(int(round(p["cubes"]))):
        i0, i1 = c * n, min(L - 1, c * n + n - 1)
        for corner in ((h, -h), (h, h)):
            k1 = _rot(corner, rotation(p, i1))
            k0 = _rot(corner, rotation(p, i0))
            lines.append((pts[i1], (k1[0], k1[1], level_z(p, i1))))      # horizontal at the cube's top
            lines.append((pts[i1], (k0[0], k0[1], level_z(p, i0))))      # diagonal down to the cube's base
    return lines


def metrics(p):
    fl = floors(p)
    lv = levels(p)
    return {
        "levels": len(lv),
        "floor_count": len(fl),
        "plates_closed_planar": len(fl),
        "gap_levels": len(lv) - len(fl),
        "top_level_z": fl[-1]["z"],
        "top_rotation_deg": fl[-1]["rotation"] - fl[0]["rotation"],
        "total_twist_deg": lv[-1]["rotation"],
        "base_area": plate_area(p),
        "total_plate_area": plate_area(p) * len(fl),
        "height_to_crown": level_z(p, len(lv) - 1) + p["crown"],
        "spine_members": len(spine(p)),
    }


VIEWS = (0.0, 60.0, 120.0)


def _poly(p, rot_deg, scale=1.0, k=8):
    pts = []
    for s in plate_segments(p, rot_deg, scale):
        if s[0] == "line":
            pts.append(s[1])
        else:
            p0, pm, p1 = s[1], s[2], s[3]
            # quadratic Bezier through the mid point is close enough for silhouettes
            for i in range(k):
                t = i / float(k)
                cx, cy = 2 * pm[0] - 0.5 * (p0[0] + p1[0]), 2 * pm[1] - 0.5 * (p0[1] + p1[1])
                pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * cx + t * t * p1[0],
                            (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * cy + t * t * p1[1]))
    return pts


def silhouette(p, view_deg=0.0, rows=160, cols=80):
    lv = levels(p)
    v = view_deg * DEG
    ux, uy = -math.sin(v), math.cos(v)
    reach = p["side"] / 2.0 + p["apex"] + p["spine_offset"]
    half = 1.2 * reach
    grid = []
    for r in range(rows):
        t = 1.0 - (r + 0.5) / rows
        f = lv[min(len(lv) - 1, int(t * (len(lv) - 1) + 0.5))]
        xs = [x * ux + y * uy for x, y in _poly(p, f["rotation"], f["scale"], 4)]
        lo, hi = min(xs), max(xs)
        grid.append([1 if lo <= -half + (c + 0.5) * 2 * half / cols <= hi else 0 for c in range(cols)])
    return grid


def iou(g1, g2):
    inter = union = 0
    for r1, r2 in zip(g1, g2):
        for a, b in zip(r1, r2):
            inter += a & b
            union += a | b
    return inter / float(union) if union else 1.0
