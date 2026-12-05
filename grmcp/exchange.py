"""Family -> Revit exchange file (wise.revit-exchange 1.0). Pure Python, no Rhino and no Revit needed.

The geometry comes from the same functions the Grasshopper script component runs (the oracle is embedded in it),
so the file carries exactly the plates Grasshopper builds: measured equal to 1e-7 on every floor in the live runs.

Revit reads the file with revit/revit_build.py (Dynamo, CPython 3). Nothing here talks to Rhino or the internet.

Schema 1.1, all lengths in metres, z up, origin already applied:
  levels   [{name, z, kind}]                                 kind = floor | gap
  floors   [{level, kind, index, area_m2, thickness, loop}]   loop = [["line", p0, p1] | ["arc", p0, pmid, p1]], closed
  massing  [{role, category,
             lofts:   [[loop, loop, ...], ...]     smooth solids: Revit lofts through these profiles (same segment count)
             members: [[p0, p1, radius], ...]      round members: Revit extrudes a circle along each
             solids:  [{v: [[x,y,z]...], f: [[i,j,k]...]}]   triangulated fallback, one per loft or member, outward
           }]
"""
import json
import math

from . import family as F
from . import gherkin, torso, tower, variants as V

SCHEMA = "wise.revit-exchange"
VERSION = "1.1"


# ---------------------------------------------------------------- small geometry helpers

def _xyz(pt, z, origin):
    return [round(pt[0] + origin[0], 6), round(pt[1] + origin[1], 6), round(z + origin[2], 6)]


def _arc3(cx, cy, r, a0, sw):
    p0 = (cx + r * math.cos(a0), cy + r * math.sin(a0))
    pm = (cx + r * math.cos(a0 + sw / 2.0), cy + r * math.sin(a0 + sw / 2.0))
    p1 = (cx + r * math.cos(a0 + sw), cy + r * math.sin(a0 + sw))
    return p0, pm, p1


def _loop(segs2d, z, origin):
    out = []
    for s in segs2d:
        out.append([s[0]] + [_xyz(q, z, origin) for q in s[1:]])
    return out


def _ring_mesh(rings, cap_bottom=True, cap_top=True):
    """Rings: list of equal-length closed point lists [(x,y,z)...], bottom to top. Triangulated skin plus fan caps."""
    v, f = [], []
    n = len(rings[0])
    for ring in rings:
        if len(ring) != n:
            raise ValueError("rings must have the same point count")
        v.extend([list(p) for p in ring])
    for j in range(len(rings) - 1):
        a, b = j * n, (j + 1) * n
        for i in range(n):
            i2 = (i + 1) % n
            f.append([a + i, a + i2, b + i2])
            f.append([a + i, b + i2, b + i])
    for cap, ring_i, flip in ((cap_bottom, 0, True), (cap_top, len(rings) - 1, False)):
        if not cap:
            continue
        ring = rings[ring_i]
        c = [sum(p[k] for p in ring) / n for k in range(3)]
        ci = len(v)
        v.append(c)
        base = ring_i * n
        for i in range(n):
            i2 = (i + 1) % n
            f.append([ci, base + i2, base + i] if flip else [ci, base + i, base + i2])
    return {"v": [[round(x, 6) for x in p] for p in v], "f": f}


def _prism(p0, p1, r, sides=4):
    """A thin closed prism along a member, for diagrid and spine members."""
    d = [p1[k] - p0[k] for k in range(3)]
    L = math.sqrt(sum(x * x for x in d))
    if L < 1e-9:
        return None
    d = [x / L for x in d]
    ref = (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = [d[1] * ref[2] - d[2] * ref[1], d[2] * ref[0] - d[0] * ref[2], d[0] * ref[1] - d[1] * ref[0]]
    lu = math.sqrt(sum(x * x for x in u))
    u = [x / lu for x in u]
    w = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]]
    rings = []
    for base in (p0, p1):
        ring = []
        for k in range(sides):
            a = 2 * math.pi * k / sides + math.pi / sides
            ring.append(tuple(base[m] + r * (math.cos(a) * u[m] + math.sin(a) * w[m]) for m in range(3)))
        rings.append(ring)
    return _ring_mesh(rings)


def _circle_loop(r, z, origin, cx=0.0, cy=0.0):
    """A full circle as two half arcs (Revit loops want bounded curves)."""
    return _loop([("arc",) + _arc3(cx, cy, r, 0.0, math.pi), ("arc",) + _arc3(cx, cy, r, math.pi, math.pi)], z, origin)


def _member(a, b, r, origin):
    return [list(_shift([a], origin)[0]), list(_shift([b], origin)[0]), r]


def _shift(pts, origin):
    return [(p[0] + origin[0], p[1] + origin[1], p[2] + origin[2]) for p in pts]


# ---------------------------------------------------------------- per family

def _tower(p, prefix, origin, per_arc=8):
    levels, floors, rings, profiles = [], [], [], []
    for k, fl in enumerate(tower.floors(p)):
        name = "%s L%03d" % (prefix, k + 1)
        arcs = tower.plan_arcs(p["apothem"], p["bulge"], p["corner"], fl["rotation"], fl["scale"])
        segs = [("arc",) + _arc3(*a) for a in arcs]
        levels.append({"name": name, "z": round(fl["z"] + origin[2], 6), "kind": "floor"})
        loop = _loop(segs, fl["z"], origin)
        floors.append({"level": name, "kind": "floor", "index": fl["index"],
                       "area_m2": tower.exact_plan_area(p["apothem"], p["bulge"], p["corner"], fl["scale"]),
                       "thickness": p["slab_thickness"], "loop": loop})
        profiles.append(loop)
        ring = []
        for a in arcs:
            ring.extend([(x, y, fl["z"]) for x, y in tower.arc_points(a, per_arc)[:-1]])
        rings.append(_shift(ring, origin))
    massing = [{"role": "skin", "category": "Mass", "lofts": [profiles], "solids": [_ring_mesh(rings)]}]
    return levels, floors, massing


def _gherkin(p, prefix, origin, n=48):
    levels, floors = [], []
    for k, fl in enumerate(gherkin.floors(p)):
        name = "%s L%02d" % (prefix, k)
        segs = []
        for s in gherkin.plate_segments(p, fl["r"], fl["rotation"]):
            if s[0] == "line":
                segs.append(("line", (s[1], s[2]), (s[3], s[4])))
            else:
                segs.append(("arc",) + _arc3(*s[1:]))
        levels.append({"name": name, "z": round(fl["z"] + origin[2], 6), "kind": "floor"})
        floors.append({"level": name, "kind": "floor", "index": fl["index"], "area_m2": gherkin.plate_area(p, fl["r"]),
                       "thickness": p["slab_thickness"], "loop": _loop(segs, fl["z"], origin)})
    rings, profiles = [], []
    for z, r in gherkin.rings(p):
        rings.append(_shift([(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z) for i in range(n)], origin))
        profiles.append(_circle_loop(r, z, origin))
    lines = gherkin.diagrid(p)
    meshes = [m for m in (_prism(_shift([a], origin)[0], _shift([b], origin)[0], p["member_radius"]) for a, b in lines) if m]
    massing = [{"role": "skin", "category": "Mass", "lofts": [profiles], "solids": [_ring_mesh(rings)]},
               {"role": "diagrid", "category": "GenericModel", "members": [_member(a, b, p["member_radius"], origin) for a, b in lines],
                "solids": meshes}]
    return levels, floors, massing


def _torso(p, prefix, origin, n_core=32):
    levels, floors = [], []
    lpc = int(round(p["levels_per_cube"]))
    cube_rings, cube_profiles = {}, {}
    for lv in torso.levels(p):
        i = lv["index"]
        name = "%s L%02d%s" % (prefix, i, "g" if lv["gap"] else "")
        segs = []
        for s in torso.plate_segments(p, lv["rotation"], lv["scale"]):
            segs.append(("arc",) + tuple(s[1:]) if s[0] == "arc3" else ("line",) + tuple(s[1:]))
        kind = "gap" if lv["gap"] else "floor"
        levels.append({"name": name, "z": round(lv["z"] + origin[2], 6), "kind": kind})
        loop = _loop(segs, lv["z"], origin)
        floors.append({"level": name, "kind": kind, "index": i, "area_m2": torso.plate_area(p, lv["scale"]),
                       "thickness": p["gap_slab_thickness"] if lv["gap"] else p["slab_thickness"], "loop": loop})
        if not lv["gap"]:
            ring = [(x, y, lv["z"]) for x, y in torso._poly(p, lv["rotation"], 1.0)]
            cube_rings.setdefault(i // lpc, []).append(_shift(ring, origin))
            cube_profiles.setdefault(i // lpc, []).append(loop)
    keys = [k for k in sorted(cube_rings) if len(cube_rings[k]) > 1]
    core, core_profiles = [], []
    for z, r in torso.core_rings(p):
        core.append(_shift([(r * math.cos(2 * math.pi * i / n_core), r * math.sin(2 * math.pi * i / n_core), z) for i in range(n_core)], origin))
        core_profiles.append(_circle_loop(r, z, origin))
    lines = torso.spine(p)
    meshes = [m for m in (_prism(_shift([a], origin)[0], _shift([b], origin)[0], p["member_radius"]) for a, b in lines) if m]
    massing = [{"role": "skin", "category": "Mass", "lofts": [cube_profiles[k] for k in keys],
                "solids": [_ring_mesh(cube_rings[k]) for k in keys]},
               {"role": "core", "category": "GenericModel", "lofts": [core_profiles], "solids": [_ring_mesh(core)]},
               {"role": "spine", "category": "GenericModel", "members": [_member(a, b, p["member_radius"], origin) for a, b in lines],
                "solids": meshes}]
    return levels, floors, massing


BUILDERS = {"twisting-tower": _tower, "diagrid-tower": _gherkin, "segmented-twist-tower": _torso}


def build(spec, name, stage, prefix, origin=(0.0, 0.0, 0.0), overrides=None):
    """Exchange dict for one family. Overrides may change knobs inside their bands, like everywhere else."""
    fam = spec["family"]
    if fam not in BUILDERS:
        raise F.SpecError("no Revit exchange for family %s" % fam)
    p = F.values(spec, overrides)
    levels, floors, massing = BUILDERS[fam](p, prefix, tuple(origin))
    m = V.geometry(spec).metrics(p)
    return {"schema": SCHEMA, "version": VERSION, "family": fam, "name": name, "stage": stage, "prefix": prefix,
            "units": "m", "origin": list(origin), "source": spec.get("name"), "overrides": overrides or {},
            "expected": {"levels": len(levels), "floors": len(floors),
                         "housing_floors": len([f for f in floors if f["kind"] == "floor"]),
                         "massing": {g["role"]: len(g["solids"]) for g in massing}, "oracle": m},
            "levels": levels, "floors": floors, "massing": massing}


def validate(x):
    """Problems with an exchange dict, [] if it is fine. Revit gets nothing that fails here."""
    errs = []
    if x.get("schema") != SCHEMA:
        errs.append("not a %s file" % SCHEMA)
    names = [l["name"] for l in x.get("levels", [])]
    if len(set(names)) != len(names):
        errs.append("duplicate level names")
    for f in x.get("floors", []):
        if f["level"] not in names:
            errs.append("floor %s on unknown level %s" % (f["index"], f["level"]))
        loop = f["loop"]
        for a, b in zip(loop, loop[1:] + loop[:1]):
            gap = math.sqrt(sum((a[-1][k] - b[1][k]) ** 2 for k in range(3)))
            if gap > 1e-4:
                errs.append("floor %s %s: loop not closed (%.6f m)" % (f["level"], f["index"], gap))
                break
        for s in loop:
            L = math.sqrt(sum((s[-1][k] - s[1][k]) ** 2 for k in range(3)))
            if L < 0.01:
                errs.append("floor %s: segment shorter than 10 mm" % f["level"])
                break
    for g in x.get("massing", []):
        for prof in g.get("lofts", []):
            if len(set(len(l) for l in prof)) > 1:
                errs.append("massing %s: loft profiles have different segment counts" % g["role"])
        if "lofts" in g and len(g["lofts"]) != len(g["solids"]):
            errs.append("massing %s: one fallback solid per loft expected" % g["role"])
        for s in g["solids"]:
            nv = len(s["v"])
            if any(i < 0 or i >= nv for tri in s["f"] for i in tri):
                errs.append("massing %s: face index out of range" % g["role"])
                break
    return errs


def write(spec_path, out_path, name, stage, prefix, origin=(0.0, 0.0, 0.0), overrides=None):
    x = build(F.load(spec_path), name, stage, prefix, origin, overrides)
    errs = validate(x)
    if errs:
        raise F.SpecError("; ".join(errs[:5]))
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(x, f, separators=(",", ":"))
    return {"saved": out_path, "expected": x["expected"]}
