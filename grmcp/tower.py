# -*- coding: utf-8 -*-
"""Twisting-tower family geometry, pure Python (standard library only).

The same functions run in three places, so every number can be checked against one source:
  1. here, offline, as the oracle for asserts, variants and silhouettes;
  2. inside the Grasshopper Python 3 script component (the source of this module is embedded);
  3. in tests.

Plan: a rounded equilateral triangle made of two tangent families of arcs, after Gensler's
description of the Shanghai Tower: three large "side" circles and three small "corner" circles.
  apothem  a   distance from the plan centre to the middle of each side
  bulge    Rl  radius of the large side circles (larger = flatter sides)
  corner   rc  radius of the corner arcs
Rotation is linear with height. Plan scale follows an exponential curve from 1 at the base to
top_scale at the top (k = 0 gives a straight taper).

Kept IronPython 2.7 safe: no f-strings, no type hints.
"""
import math

DEG = math.pi / 180.0


def _norm(a):
    while a <= -math.pi:
        a += 2 * math.pi
    while a > math.pi:
        a -= 2 * math.pi
    return a


def plan_arcs(apothem, bulge, corner, rotation_deg=0.0, scale=1.0):
    """Return the plan as 6 arcs [(centre_x, centre_y, radius, start_angle, sweep)], counter-clockwise.

    Raises ValueError when the parameters cannot form the shape (so a bad variant fails loudly).
    """
    a = apothem * scale
    rl = bulge * scale
    rc = corner * scale
    if a <= 0 or rc <= 0:
        raise ValueError("apothem and corner must be positive")
    if rl <= a:
        raise ValueError("bulge (side radius) must be larger than the apothem")
    c = rl - a                      # side circle centre sits this far behind the plan centre
    if rc >= rl:
        raise ValueError("corner radius must be smaller than the side radius")
    # corner centre distance p from the plan centre, on the corner bisector:
    # |P - C_i| = rl - rc, angle between corner and side normal is 60 degrees
    disc = c * c - 4.0 * (c * c - (rl - rc) ** 2)
    if disc < 0:
        raise ValueError("no tangent corner for these parameters")
    p = (-c + math.sqrt(disc)) / 2.0
    if p <= 0:
        raise ValueError("corner radius too large for this apothem and bulge")
    rot = rotation_deg * DEG
    arcs = []
    for k in range(3):
        # corner k points at 90 + 120k degrees; side k sits between corner k and corner k+1
        ck = rot + (90.0 + 120.0 * k) * DEG
        sk = ck + 60.0 * DEG                     # outward normal of side k
        # side circle centre: opposite the side normal
        scx, scy = -c * math.cos(sk), -c * math.sin(sk)
        # corner centres
        p0x, p0y = p * math.cos(ck), p * math.sin(ck)
        ck1 = ck + 120.0 * DEG
        p1x, p1y = p * math.cos(ck1), p * math.sin(ck1)
        # tangent points: from the side centre through each corner centre, out to radius rl
        t0 = math.atan2(p0y - scy, p0x - scx)
        t1 = math.atan2(p1y - scy, p1x - scx)
        # corner k arc: from its tangent with side k-1 to its tangent with side k
        sprev = ck - 60.0 * DEG
        pcx, pcy = -c * math.cos(sprev), -c * math.sin(sprev)
        u_in = math.atan2(p0y - pcy, p0x - pcx)    # direction of tangent with side k-1, seen from corner centre
        u_out = t0
        arcs.append((p0x, p0y, rc, u_in, _norm(u_out - u_in) % (2 * math.pi)))
        arcs.append((scx, scy, rl, t0, _norm(t1 - t0) % (2 * math.pi)))
    return arcs


def arc_points(arc, n):
    cx, cy, r, a0, sw = arc
    return [(cx + r * math.cos(a0 + sw * i / float(n)), cy + r * math.sin(a0 + sw * i / float(n))) for i in range(n + 1)]


def plan_polygon(apothem, bulge, corner, rotation_deg=0.0, scale=1.0, per_arc=12):
    """Closed polygon (first point not repeated) sampling the 6 arcs."""
    pts = []
    for arc in plan_arcs(apothem, bulge, corner, rotation_deg, scale):
        ap = arc_points(arc, per_arc)
        pts.extend(ap[:-1])
    return pts


def polygon_area(pts):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def exact_plan_area(apothem, bulge, corner, scale=1.0):
    """Area from the arcs themselves (polygon of arc ends plus circular segments)."""
    arcs = plan_arcs(apothem, bulge, corner, 0.0, scale)
    ends = []
    seg = 0.0
    for cx, cy, r, a0, sw in arcs:
        ends.append((cx + r * math.cos(a0), cy + r * math.sin(a0)))
        seg += 0.5 * r * r * (sw - math.sin(sw))
    return polygon_area(ends) + seg


def scale_at(t, top_scale, taper_k):
    """Plan scale at height fraction t (0 base, 1 top). Exponential ease, k=0 is linear."""
    t = max(0.0, min(1.0, t))
    if abs(taper_k) < 1e-9:
        f = t
    else:
        f = (math.exp(taper_k * t) - 1.0) / (math.exp(taper_k) - 1.0)
    return 1.0 - (1.0 - top_scale) * f


def floors(p):
    """Per-floor list of dicts: index, z, t, scale, rotation. p is a dict of family values."""
    n = int(round(p["floors"]))
    f2f = float(p["floor_to_floor"])
    top = (n - 1) * f2f
    out = []
    for i in range(n):
        z = i * f2f
        t = z / top if top > 0 else 0.0
        out.append({
            "index": i, "z": z, "t": t,
            "scale": scale_at(t, p["top_scale"], p["taper_k"]),
            "rotation": p["twist_deg"] * t * (1 if p.get("twist_direction", "ccw") == "ccw" else -1),
        })
    return out


def metrics(p):
    """Numbers the Grasshopper result must match (the asserts' oracle)."""
    fl = floors(p)
    areas = [exact_plan_area(p["apothem"], p["bulge"], p["corner"], f["scale"]) for f in fl]
    return {
        "floor_count": len(fl),
        "top_level_z": fl[-1]["z"],
        "top_rotation_deg": fl[-1]["rotation"],
        "base_area": areas[0],
        "top_area": areas[-1],
        "total_plate_area": sum(areas),
        "top_scale": fl[-1]["scale"],
    }


VIEWS = (0.0, 40.0, 80.0)


def silhouette(p, view_deg=0.0, rows=160, cols=80):
    """Binary silhouette (rows x cols, height-normalised) seen from direction view_deg.

    Width at each height = projected extent of the plate perpendicular to the view.
    Columns span +-1.2 base half-widths so silhouettes of different towers compare fairly.
    """
    fl = floors(p)
    n = len(fl)
    base = plan_polygon(p["apothem"], p["bulge"], p["corner"], 0.0, 1.0, 8)
    v = view_deg * DEG
    ux, uy = -math.sin(v), math.cos(v)  # screen x axis
    half = max(abs(x * ux + y * uy) for x, y in base) * 1.2
    grid = []
    for r in range(rows):
        t = 1.0 - (r + 0.5) / rows
        i = min(n - 1, int(t * (n - 1) + 0.5))
        f = fl[i]
        poly = plan_polygon(p["apothem"], p["bulge"], p["corner"], f["rotation"], f["scale"], 6)
        xs = [x * ux + y * uy for x, y in poly]
        lo, hi = min(xs), max(xs)
        row = []
        for c in range(cols):
            x = -half + (c + 0.5) * 2 * half / cols
            row.append(1 if lo <= x <= hi else 0)
        grid.append(row)
    return grid


def iou(g1, g2):
    inter = union = 0
    for r1, r2 in zip(g1, g2):
        for a, b in zip(r1, r2):
            inter += a & b
            union += a | b
    return inter / float(union) if union else 1.0


def check(p):
    """Raise ValueError if this tower can't be built (base and top plans must both form)."""
    plan_arcs(p["apothem"], p["bulge"], p["corner"], 0.0, 1.0)
    plan_arcs(p["apothem"], p["bulge"], p["corner"], 0.0, p["top_scale"])
