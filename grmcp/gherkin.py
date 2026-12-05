# -*- coding: utf-8 -*-
"""Diagrid tower family geometry (after Foster + Partners / Arup, 30 St Mary Axe), pure Python.

Like tower.py, this one module runs offline as the oracle and inside the Grasshopper script component.

Profile: radius r(z) peaks at r_max at height z_max. Below, it falls to r_base at z = 0; above, to r_top
at the top floor. Each side follows r = r_max - (r_max - r_end) * u**q, u in 0..1 from the peak, so the
profile is smooth (zero slope) at the widest floor. A dome continues from the top floor to the apex.
Plan: a circle with n triangular lightwells open to the perimeter (width in degrees at the glass, depth
in metres from the glass), rotating by twist_per_floor each floor (negative = clockwise seen from above).
Diagrid: rings of nodes every `node_storeys` floors, `nodes` per ring, alternate rings offset half a bay.

Kept IronPython 2.7 safe: no f-strings, no type hints.
"""
import math

DEG = math.pi / 180.0


def level_z(p, i):
    if i <= 0:
        return 0.0
    return p["ground_storey"] + (i - 1) * p["floor_to_floor"]


def top_z(p):
    return level_z(p, int(round(p["floors"])) - 1)


def radius_at(p, z):
    zt = top_z(p)
    zm = p["z_max_frac"] * zt
    if z <= zm:
        u = (zm - z) / zm if zm > 0 else 0.0
        return p["r_max"] - (p["r_max"] - p["r_base"]) * (max(0.0, min(1.0, u)) ** p["q_below"])
    if z <= zt:
        u = (z - zm) / (zt - zm) if zt > zm else 0.0
        return p["r_max"] - (p["r_max"] - p["r_top"]) * (max(0.0, min(1.0, u)) ** p["q_above"])
    # dome: quarter ellipse from the top floor to the apex, ending at the lens
    h = p["apex"] - zt
    v = min(1.0, (z - zt) / h) if h > 0 else 1.0
    return max(p.get("lens_radius", 1.2), p["r_top"] * math.sqrt(max(0.0, 1.0 - v * v)))


def check(p):
    if not (p["r_max"] > p["r_base"] > 0 and p["r_max"] > p["r_top"] > 0):
        raise ValueError("r_max must be the widest radius")
    n = int(round(p["lightwells"]))
    if n < 3:
        raise ValueError("need at least 3 lightwells")
    if p["lightwell_width_deg"] * n >= 300:
        raise ValueError("lightwells take up the whole perimeter")
    if p["lightwell_depth"] >= p["r_top"] - 1.0:
        raise ValueError("lightwells reach the centre on the top floor")
    if not (0.1 < p["z_max_frac"] < 0.9):
        raise ValueError("z_max_frac must be between 0.1 and 0.9")


def floors(p):
    n = int(round(p["floors"]))
    out = []
    for i in range(n):
        z = level_z(p, i)
        out.append({"index": i, "z": z, "r": radius_at(p, z), "rotation": p["twist_per_floor"] * i})
    return out


def plate_segments(p, r, rotation_deg):
    """Closed outline as segments, counter-clockwise: ('arc', cx, cy, r, a0, sweep) and ('line', x0, y0, x1, y1)."""
    n = int(round(p["lightwells"]))
    hw = p["lightwell_width_deg"] * DEG / 2.0
    d = p["lightwell_depth"]
    step = 2 * math.pi / n
    segs = []
    for k in range(n):
        c = rotation_deg * DEG + k * step              # centre line of lightwell k
        a_end = c - hw                                  # glass edge before the lightwell
        a_next = c + hw                                 # glass edge after it
        apex = (r - d)
        p0 = (r * math.cos(a_end), r * math.sin(a_end))
        ap = (apex * math.cos(c), apex * math.sin(c))
        p1 = (r * math.cos(a_next), r * math.sin(a_next))
        segs.append(("line", p0[0], p0[1], ap[0], ap[1]))
        segs.append(("line", ap[0], ap[1], p1[0], p1[1]))
        segs.append(("arc", 0.0, 0.0, r, a_next, step - 2 * hw))   # glass to the next lightwell
    return segs


def plate_area(p, r):
    n = int(round(p["lightwells"]))
    w = p["lightwell_width_deg"] * DEG
    d = p["lightwell_depth"]
    notch = 0.5 * r * r * w - r * (r - d) * math.sin(w / 2.0)
    return math.pi * r * r - n * notch


def rings(p, count=60):
    """Profile circles (z, r) from base to apex, for the skin loft."""
    zt, za = top_z(p), p["apex"]
    zs = [zt * i / float(count) for i in range(count + 1)]
    zs += [zt + (za - zt) * i / 12.0 for i in range(1, 12)]
    return [(z, radius_at(p, z)) for z in zs]


def diagrid(p):
    """Lines ((x0,y0,z0),(x1,y1,z1)) between node rings every node_storeys floors."""
    nf = int(round(p["floors"]))
    m = int(round(p["nodes"]))
    s = int(round(p["node_storeys"]))
    levels = list(range(0, nf, s))
    if levels[-1] != nf - 1:
        levels.append(nf - 1)
    bay = 2 * math.pi / m
    pts = []
    for j, lv in enumerate(levels):
        z = level_z(p, lv)
        r = radius_at(p, z)
        off = (bay / 2.0) * (j % 2)
        pts.append([(r * math.cos(off + i * bay), r * math.sin(off + i * bay), z) for i in range(m)])
    lines = []
    for j in range(len(pts) - 1):
        lo, hi = pts[j], pts[j + 1]
        sh = 0 if j % 2 == 0 else 1
        for i in range(m):
            lines.append((lo[i], hi[(i - 1 + sh) % m]))
            lines.append((lo[i], hi[(i + sh) % m]))
    return lines


def metrics(p):
    fl = floors(p)
    radii = [f["r"] for f in fl]
    wi = max(range(len(radii)), key=lambda i: radii[i])
    areas = [plate_area(p, r) for r in radii]
    return {
        "floor_count": len(fl),
        "top_level_z": fl[-1]["z"],
        "top_rotation_deg": fl[-1]["rotation"],
        "widest_diameter": 2 * radii[wi],
        "widest_level": wi,
        "base_diameter": 2 * radii[0],
        "top_diameter": 2 * radii[-1],
        "base_area": areas[0],
        "top_area": areas[-1],
        "total_plate_area": sum(areas),
        "diagrid_members": len(diagrid(p)),
    }


VIEWS = ("elevation", "plan")


def _plan_raster(p, n=80):
    """Plan of the widest floor, lightwells included, on an n x n grid."""
    fl = floors(p)
    f = max(fl, key=lambda x: x["r"])
    half = 1.2 * p["r_max"]
    hw = p["lightwell_width_deg"] * DEG / 2.0
    k = int(round(p["lightwells"]))
    step = 2 * math.pi / k
    grid = []
    for i in range(n):
        y = -half + (i + 0.5) * 2 * half / n
        row = []
        for j in range(n):
            x = -half + (j + 0.5) * 2 * half / n
            rr = math.hypot(x, y)
            inside = rr <= f["r"]
            if inside:
                a = math.atan2(y, x) - f["rotation"] * DEG
                da = (a + step / 2.0) % step - step / 2.0       # angle from the nearest lightwell centre line
                depth_here = f["r"] - p["lightwell_depth"] * (1.0 - abs(da) / hw) if abs(da) < hw else None
                if depth_here is not None and rr > depth_here:
                    inside = False
            row.append(1 if inside else 0)
        grid.append(row)
    return grid


def silhouette(p, view="elevation", rows=160, cols=80):
    """Elevation outline (height-normalised; the profile is round) or the plan of the widest floor."""
    if view == "plan":
        return _plan_raster(p, cols)
    za = p["apex"]
    half = 1.2 * p["r_max"]
    grid = []
    for r_ in range(rows):
        z = za * (1.0 - (r_ + 0.5) / rows)
        rad = radius_at(p, z)
        grid.append([1 if abs(-half + (c + 0.5) * 2 * half / cols) <= rad else 0 for c in range(cols)])
    return grid


def iou(g1, g2):
    inter = union = 0
    for r1, r2 in zip(g1, g2):
        for a, b in zip(r1, r2):
            inter += a & b
            union += a | b
    return inter / float(union) if union else 1.0
