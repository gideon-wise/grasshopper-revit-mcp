"""wise.revit-plan: a building described as a floor-plan spec that Revit can build natively.

One JSON file, metres, project coordinates (x east, y north, z up). The Revit side (revit/revit_plan.py) turns it into
levels, walls, curtain glazing, floors (flat and sloped), round columns, a spiral stair, parapets, doors, rooms and
perspective cameras. This file also draws the plans (plan_png) so a person can check the spec before Revit sees it.

Every value carries a basis in `notes`: published (with source), derived (worked out from published values) or
assumed. The spec is a study, not a survey.
"""
import json
import math

VERSION = "1.0"
SCHEMA = "wise.revit-plan"


# ------------------------------------------------------------------ helpers

def line(p0, p1):
    return ["line", list(p0), list(p1)]


def arc(p0, pm, p1):
    return ["arc", list(p0), list(pm), list(p1)]


def rect(x0, y0, x1, y1):
    return [line((x0, y0), (x1, y0)), line((x1, y0), (x1, y1)), line((x1, y1), (x0, y1)), line((x0, y1), (x0, y0))]


def arc_mid(c, r, a0, a1):
    am = 0.5 * (a0 + a1)
    pt = lambda a: (round(c[0] + r * math.cos(math.radians(a)), 4), round(c[1] + r * math.sin(math.radians(a)), 4))
    return pt(a0), pt(am), pt(a1)


def seg_len(s):
    if s[0] == "line":
        return math.dist(s[1][:2], s[2][:2])
    p0, pm, p1 = [complex(*p[:2]) for p in s[1:4]]
    # circumcircle
    a, b, c = p0, pm, p1
    d = 2 * (a.real * (b.imag - c.imag) + b.real * (c.imag - a.imag) + c.real * (a.imag - b.imag))
    ux = ((abs(a) ** 2) * (b.imag - c.imag) + (abs(b) ** 2) * (c.imag - a.imag) + (abs(c) ** 2) * (a.imag - b.imag)) / d
    uy = ((abs(a) ** 2) * (c.real - b.real) + (abs(b) ** 2) * (a.real - c.real) + (abs(c) ** 2) * (b.real - a.real)) / d
    o = complex(ux, uy)
    r = abs(a - o)
    ang = lambda p: math.atan2((p - o).imag, (p - o).real)
    t0, tm, t1 = ang(a), ang(b), ang(c)
    sweep = (t1 - t0) % (2 * math.pi)
    if not ((tm - t0) % (2 * math.pi) < sweep):
        sweep = 2 * math.pi - sweep
    return r * sweep


# ------------------------------------------------------------------ Villa Savoye

def villa_savoye():
    """Villa Savoye, Poissy (Le Corbusier and Pierre Jeanneret, 1928 to 1931), as a plan study.

    Published: 4.75 m column grid (Wikipedia; Cite de l'architecture), salon about 84 m2 (Cite) and about 19 ft 6 in x 46 ft
    with a 12 ft ceiling (Salant 2005), entrance hall about 60 m2, hanging garden about 110 m2, solarium about 70 m2 (Cite),
    terrace glass wall of two panes about 14 ft wide x 10 ft high, one sliding (Salant), ground-floor curve set by a car's
    turning circle (Wikipedia, Cite), garage, chauffeur and staff rooms on the ground floor, ramp in the middle of the plan
    from the hall to the roof, a spiral stair beside it, five points (pilotis, roof garden, free plan, strip window,
    free facade).
    Secondary (graphical-scale estimates): box about 21.5 x 19 m and about 6.9 m high (archwhispers, plansmanage).
    Assumed here: everything else, listed in notes.
    """
    G = 4.75
    xs = [0.0, G, 2 * G, 3 * G, 4 * G]                  # 5 x 5 pilotis, 4 bays each way = 19.0 m
    ys = [0.0, G, 2 * G, 3 * G, 4 * G]
    CANT = 1.25                                        # box overhang beyond the end column lines (derived: 21.5 - 19.0)/2
    T = 0.30                                           # facade wall thickness (assumed)
    X0, X1 = -T / 2, 4 * G + T / 2                     # outer faces of the box
    Y0, Y1 = -CANT - T / 2, 4 * G + CANT + T / 2
    Z1, ZR = 3.50, 6.50                                # first floor and roof finished levels (assumed)
    BOX_TOP = 6.90                                     # box top, about 6.9 m (secondary)
    spec = {"schema": SCHEMA, "version": VERSION, "name": "villa_savoye", "title": "Villa Savoye, Poissy (study)",
            "units": "m", "stage": "savoye",
            "levels": [{"name": "SAV 00 Ground", "z": 0.0}, {"name": "SAV 01 First", "z": Z1},
                       {"name": "SAV 02 Roof", "z": ZR}],
            "wall_types": [
                {"name": "WISE render 300", "thickness": 0.30, "material": "WISE white render", "function": "Exterior"},
                {"name": "WISE render 200 green", "thickness": 0.20, "material": "WISE dark green render", "function": "Exterior"},
                {"name": "WISE partition 120", "thickness": 0.12, "material": "WISE white render", "function": "Interior"},
                {"name": "WISE screen 150", "thickness": 0.15, "material": "WISE white render", "function": "Exterior"},
                {"name": "WISE parapet 100", "thickness": 0.10, "material": "WISE white render", "function": "Interior"}],
            "materials": [{"name": "WISE white render", "rgb": [242, 240, 234]},
                          {"name": "WISE dark green render", "rgb": [46, 70, 52]},
                          {"name": "WISE concrete slab", "rgb": [200, 198, 192]},
                          {"name": "WISE tile floor", "rgb": [226, 222, 214]}],
            "walls": [], "glazing": [], "openings": [], "floors": [], "columns": [], "stairs": [], "parapets": [],
            "doors": [], "rooms": [], "cameras": [], "notes": []}
    W, GL, OP, FL = spec["walls"], spec["glazing"], spec["openings"], spec["floors"]
    note = spec["notes"].append

    def wall(id_, lvl, seg, typ, height, base=0.0, kind="wall"):
        W.append({"id": id_, "level": lvl, "curve": seg, "type": typ, "height": round(height, 3),
                  "base_offset": round(base, 3), "kind": kind})

    # ---------------- pilotis: 25 round columns, 0.30 m (assumed diameter)
    for i, x in enumerate(xs):
        for j, y in enumerate(ys):
            spec["columns"].append({"id": "P%d%d" % (i, j), "level": "SAV 00 Ground", "center": [x, y], "d": 0.30,
                                    "height": round(Z1 - 0.30, 3)})
    note("pilotis: 5 x 5 on the published 4.75 m grid; 0.30 m diameter assumed; box overhangs 1.25 m at the two "
         "end facades (derived from the 21.5 x 19 m secondary footprint)")

    # ---------------- ground floor: U-shaped enclosure, curved glass front set by the car's turning circle
    gx0, gx1, gyb = 2.4, 16.6, 19.0
    R = (gx1 - gx0) / 2.0                                  # 7.1 m radius (assumed from the bay geometry)
    cx, cy = (gx0 + gx1) / 2.0, R
    g_arc = arc_mid((cx, cy), R, 180.0, 360.0)            # from west side round the front (south) to the east side
    # the glass runs the whole curve; the entrance door sits on its axis
    GL.append({"id": "G-curve", "level": "SAV 00 Ground", "curve": arc(g_arc[0], g_arc[1], g_arc[2]),
               "base_offset": 0.0, "height": 3.20, "kind": "curtain"})
    wall("W-g-west", "SAV 00 Ground", line((gx0, cy), (gx0, gyb)), "WISE render 200 green", 3.20)
    wall("W-g-east", "SAV 00 Ground", line((gx1, cy), (gx1, gyb)), "WISE render 200 green", 3.20)
    wall("W-g-back", "SAV 00 Ground", line((gx0, gyb), (gx1, gyb)), "WISE render 200 green", 3.20)
    note("ground floor: glazed curve radius 7.1 m (assumed) so a car can drive round it under the box without "
         "reversing (published idea, no radius published); service walls dark green (assumed)")
    # ground-floor partitions: hall in front, garage at the back east, chauffeur and staff rooms at the back west
    wall("W-g-hallback", "SAV 00 Ground", line((gx0, 13.2), (gx1, 13.2)), "WISE partition 120", 3.20)
    wall("W-g-garage", "SAV 00 Ground", line((9.5, 13.2), (9.5, gyb)), "WISE partition 120", 3.20)
    wall("W-g-staff", "SAV 00 Ground", line((gx0, 16.1), (9.5, 16.1)), "WISE partition 120", 3.20)
    OP.append({"wall": "W-g-back", "along": [10.2, 15.9], "base": 0.0, "height": 2.5, "kind": "garage door"})
    spec["doors"].append({"wall": "W-g-hallback", "at": 11.8, "width": 0.9, "height": 2.1})
    spec["doors"].append({"wall": "W-g-hallback", "at": 5.0, "width": 0.8, "height": 2.1})
    spec["rooms"] += [{"name": "Entrance hall", "level": "SAV 00 Ground", "point": [12.5, 6.0]},
                      {"name": "Garage", "level": "SAV 00 Ground", "point": [13.0, 16.1]},
                      {"name": "Chauffeur", "level": "SAV 00 Ground", "point": [6.0, 17.6]},
                      {"name": "Staff and laundry", "level": "SAV 00 Ground", "point": [6.0, 14.6]}]
    FL.append({"id": "F-ground", "level": "SAV 00 Ground", "type_thickness": 0.15, "offset": 0.0,
               "loops": [[g_arc_seg for g_arc_seg in [arc(g_arc[0], g_arc[1], g_arc[2]), line(g_arc[2], (gx1, gyb)),
                                                     line((gx1, gyb), (gx0, gyb)), line((gx0, gyb), g_arc[0])]]],
               "material": "WISE tile floor"})

    # ---------------- ramp: the promenade, 4 flights of 9 m, 1.4 m wide, in the middle of the plan
    rw, rx0 = 1.40, 8.10
    ry0, ry1 = 2.60, 11.60                                # flight run 9.0 m (secondary: about 1.5 x 9 m)
    land = (ry1, ry1 + 1.40)
    lanes = [(rx0, rx0 + rw), (rx0 + rw, rx0 + 2 * rw)]
    flights = [("R1", lanes[0], 0.0, Z1 / 2, +1), ("R2", lanes[1], Z1 / 2, Z1, -1),
               ("R3", lanes[0], Z1, Z1 + (ZR - Z1) / 2, +1), ("R4", lanes[1], Z1 + (ZR - Z1) / 2, ZR, -1)]
    for fid, (a, b), z0, z1, d in flights:
        y_from, y_to = (ry0, ry1) if d > 0 else (ry1, ry0)
        lvl = "SAV 00 Ground" if z0 < Z1 - 1e-6 else "SAV 01 First"
        base = z0 - (0.0 if lvl == "SAV 00 Ground" else Z1)
        FL.append({"id": "F-" + fid, "level": lvl, "type_thickness": 0.20, "offset": round(base, 3),
                   "loops": [rect(a, min(y_from, y_to), b, max(y_from, y_to))],
                   "slope": {"arrow": [[(a + b) / 2, y_from], [(a + b) / 2, y_to]], "rise": round(z1 - z0, 3)},
                   "material": "WISE concrete slab", "kind": "ramp"})
        for side_x in (a, b) if fid in ("R1", "R3") else (b,):
            spec["parapets"].append({"id": "PA-%s-%.2f" % (fid, side_x), "p0": [side_x, y_from, z0], "p1": [side_x, y_to, z1],
                                     "height": 1.0, "thickness": 0.10})
    for k, (zl, lvl, base) in enumerate([(Z1 / 2, "SAV 00 Ground", Z1 / 2), (Z1 + (ZR - Z1) / 2, "SAV 01 First", (ZR - Z1) / 2)]):
        FL.append({"id": "F-landing%d" % k, "level": lvl, "type_thickness": 0.20, "offset": round(base, 3),
                   "loops": [rect(lanes[0][0], land[0], lanes[1][1], land[1])], "material": "WISE concrete slab", "kind": "landing"})
    note("ramp: 4 flights of 9.0 m (secondary figure 1.5 x 9 m), 1.4 m wide (assumed), slopes 19% for the first two and "
         "17% for the last two (derived from the assumed levels); low white parapets 1.0 m")

    # ---------------- spiral stair beside the ramp, ground to roof
    spec["stairs"].append({"id": "S-spiral", "kind": "spiral", "base_level": "SAV 00 Ground", "top_level": "SAV 02 Roof",
                           "center": [7.00, 2.40], "radius": 0.95, "width": 0.80, "start_angle": 90.0, "clockwise": False})
    note("spiral stair: beside the ramp (published), centre, radius and width assumed")

    # ---------------- first floor: the box
    zb = -0.30                                             # box walls start at the slab soffit
    for k, seg in enumerate(rect(0.0 - 0.0, Y0 + T / 2, 4 * G, Y1 - T / 2)):
        wall("W-box-%d" % k, "SAV 01 First", seg, "WISE render 300", BOX_TOP - Z1 - zb, base=zb, kind="facade")
    note("box: walls on the column lines in x, overhanging 1.25 m in y; top at 6.90 m (secondary); strip window "
         "band sill +1.00 m, 1.10 m high (assumed)")
    sill, sh = 1.00, 1.10
    yfront, yback = Y0 + T / 2, Y1 - T / 2
    TX0, TY1 = 11.0, 14.0                                  # hanging garden: x 11..19, y front..14 (about 120 m2)
    # strip windows: glazed in front of rooms, open (no glass) where they frame the hanging garden
    strips = [("front-west", line((0.6, yfront), (TX0 - 0.6, yfront)), "curtain"),
              ("front-terrace", line((TX0 + 0.3, yfront), (4 * G - 0.6, yfront)), "open"),
              ("east-terrace", line((4 * G, yfront + 0.6), (4 * G, TY1 - 0.3)), "open"),
              ("east-salon", line((4 * G, TY1 + 0.3), (4 * G, yback - 0.6)), "curtain"),
              ("back", line((4 * G - 0.6, yback), (0.6, yback)), "curtain"),
              ("west", line((0.0, yback - 0.6), (0.0, yfront + 0.6)), "curtain")]
    host = {"front": "W-box-0", "east": "W-box-1", "back": "W-box-2", "west": "W-box-3"}
    for name, seg, kind in strips:
        hw = host[name.split("-")[0]]
        if kind == "curtain":
            GL.append({"id": "G-strip-" + name, "level": "SAV 01 First", "curve": seg, "base_offset": sill,
                       "height": sh, "kind": "curtain", "host": hw})
        else:
            OP.append({"wall": hw, "segment": seg, "base": sill, "height": sh, "kind": "strip opening"})
    # salon glass wall to the hanging garden: published as two panes about 4.27 m wide x 3.05 m high (Salant); here 2 x 3.85 m to fit the assumed 8 m garden
    GL.append({"id": "G-salon-terrace", "level": "SAV 01 First", "curve": line((TX0 + 0.15, TY1), (4 * G - 0.15, TY1)),
               "base_offset": 0.0, "height": 3.05, "kind": "curtain"})
    # first-floor partitions
    wall("W-1-terrace-w", "SAV 01 First", line((TX0, yfront), (TX0, TY1)), "WISE partition 120", ZR - Z1)
    wall("W-1-salon-w", "SAV 01 First", line((4.75, TY1), (4.75, yback)), "WISE partition 120", ZR - Z1)
    wall("W-1-salon-s", "SAV 01 First", line((4.75, TY1), (TX0, TY1)), "WISE partition 120", ZR - Z1)
    wall("W-1-corr", "SAV 01 First", line((5.80, yfront), (5.80, TY1)), "WISE partition 120", ZR - Z1)
    wall("W-1-bed1", "SAV 01 First", line((0.0, 4.50), (5.80, 4.50)), "WISE partition 120", ZR - Z1)
    wall("W-1-bed2", "SAV 01 First", line((0.0, 8.60), (5.80, 8.60)), "WISE partition 120", ZR - Z1)
    wall("W-1-bath", "SAV 01 First", line((3.20, 8.60), (3.20, 11.30)), "WISE partition 120", ZR - Z1)
    wall("W-1-bath2", "SAV 01 First", line((0.0, 11.30), (3.20, 11.30)), "WISE partition 120", ZR - Z1)
    for w_, at in (("W-1-corr", 2.5), ("W-1-corr", 6.5), ("W-1-corr", 11.5), ("W-1-salon-s", 2.6), ("W-1-bath", 1.4)):
        spec["doors"].append({"wall": w_, "at": at, "width": 0.85, "height": 2.10})
    spec["rooms"] += [{"name": "Salon", "level": "SAV 01 First", "point": [10.0, 17.0]},
                      {"name": "Kitchen", "level": "SAV 01 First", "point": [2.4, 17.0]},
                      {"name": "Son's bedroom", "level": "SAV 01 First", "point": [3.0, 1.5]},
                      {"name": "Guest bedroom", "level": "SAV 01 First", "point": [3.0, 6.5]},
                      {"name": "Master bathroom", "level": "SAV 01 First", "point": [1.6, 10.0]},
                      {"name": "Master bedroom", "level": "SAV 01 First", "point": [4.3, 12.6]}]
    wall("W-1-kitchen", "SAV 01 First", line((0.0, TY1), (4.75, TY1)), "WISE partition 120", ZR - Z1)
    note("first floor: salon about %.0f m2 behind a two-pane glass wall to the hanging garden; the garden about %.0f m2; "
         "bedroom and kitchen layout simplified (assumed)" % ((4 * G - 4.75) * (yback - TY1), (4 * G - TX0) * (TY1 - yfront)))
    # first floor slab with holes for the ramp and the stair
    ramp_hole = rect(lanes[0][0], ry0, lanes[1][1], land[1])
    stair_hole = rect(7.00 - 1.05, 2.40 - 1.05, 7.00 + 1.05, 2.40 + 1.05)
    FL.append({"id": "F-first", "level": "SAV 01 First", "type_thickness": 0.30, "offset": 0.0,
               "loops": [rect(0.0 - T / 2, Y0, 4 * G + T / 2, Y1), ramp_hole, stair_hole], "material": "WISE tile floor"})

    # ---------------- roof: slab over the rooms (not over the hanging garden), solarium screens
    roof_outline = [line((X0, Y0), (TX0, Y0)), line((TX0, Y0), (TX0, TY1)), line((TX0, TY1), (X1, TY1)),
                    line((X1, TY1), (X1, Y1)), line((X1, Y1), (X0, Y1)), line((X0, Y1), (X0, Y0))]
    FL.append({"id": "F-roof", "level": "SAV 02 Roof", "type_thickness": 0.30, "offset": 0.0,
               "loops": [roof_outline, ramp_hole, stair_hole], "material": "WISE concrete slab"})
    # solarium: a sweeping curved screen on the west half and a straight wall with the framed opening
    sc = arc_mid((5.0, 5.2), 4.6, 120.0, 260.0)
    wall("W-sol-curve", "SAV 02 Roof", arc(sc[0], sc[1], sc[2]), "WISE screen 150", 3.0, kind="solarium")
    wall("W-sol-front", "SAV 02 Roof", line((sc[2][0], sc[2][1]), (TX0 - 0.3, sc[2][1])), "WISE screen 150", 3.0, kind="solarium")
    wall("W-sol-back", "SAV 02 Roof", line((sc[0][0], sc[0][1]), (sc[0][0], 13.0)), "WISE screen 150", 2.2, kind="solarium")
    OP.append({"wall": "W-sol-front", "along": [1.2, 3.6], "base": 0.9, "height": 1.3, "kind": "framed opening"})
    note("roof: solarium screens curved on plan (published), about 3.0 m high with a framed opening (assumed shape)")
    # parapet round the roof
    for k, seg in enumerate(roof_outline):
        if k in (1, 2):
            continue
        W.append({"id": "W-roof-par-%d" % k, "level": "SAV 02 Roof", "curve": seg, "type": "WISE parapet 100",
                  "height": BOX_TOP - ZR, "base_offset": 0.0, "kind": "parapet"})

    # ---------------- site: lawn, and a gravel drive that runs under the box, round the curve (illustrative)
    spec["materials"] += [{"name": "WISE lawn", "rgb": [96, 128, 72]}, {"name": "WISE gravel", "rgb": [198, 192, 178]}]
    FL.append({"id": "F-site-lawn", "level": "SAV 00 Ground", "type_thickness": 0.10, "offset": -0.06,
               "loops": [rect(-60.0, -70.0, 80.0, 70.0)], "material": "WISE lawn", "kind": "site"})
    FL.append({"id": "F-site-drive", "level": "SAV 00 Ground", "type_thickness": 0.05, "offset": -0.01,
               "loops": [[line((-3.0, -4.0), (7.0, -4.0)), line((7.0, -4.0), (7.0, -60.0)), line((7.0, -60.0), (12.0, -60.0)),
                          line((12.0, -60.0), (12.0, -4.0)), line((12.0, -4.0), (22.0, -4.0)), line((22.0, -4.0), (22.0, 23.0)),
                          line((22.0, 23.0), (-3.0, 23.0)), line((-3.0, 23.0), (-3.0, -4.0))]],
               "material": "WISE gravel", "kind": "site"})
    note("site: lawn and a gravel drive under the box are illustrative, not the real garden")

    # ---------------- cameras: the promenade, in the order Le Corbusier meant it to be walked
    eye = 1.60
    spec["cameras"] = [
        {"name": "WISE 01 arrival", "eye": [24.0, -16.0, 1.4], "target": [9.5, 6.0, 3.6], "fov": 60},
        {"name": "WISE 02 under the pilotis", "eye": [17.8, 2.0, eye], "target": [6.0, -1.0, 1.4], "fov": 70},
        {"name": "WISE 03 entrance hall", "eye": [9.5, 0.9, eye], "target": [9.5, 10.0, 2.4], "fov": 75},
        {"name": "WISE 04 ramp", "eye": [8.8, 3.2, 0.3 + eye], "target": [8.8, 11.6, Z1 / 2 + eye], "fov": 75},
        {"name": "WISE 05 salon", "eye": [6.2, 19.0, Z1 + eye], "target": [16.0, 9.0, Z1 + 1.3], "fov": 75},
        {"name": "WISE 06 hanging garden", "eye": [18.2, 13.2, Z1 + eye], "target": [9.0, 3.0, Z1 + 2.2], "fov": 75},
        {"name": "WISE 07 ramp to the roof", "eye": [8.8, 3.2, Z1 + 0.3 + eye], "target": [8.8, 11.6, ZR + eye], "fov": 75},
        {"name": "WISE 08 solarium", "eye": [6.5, 9.0, ZR + eye], "target": [6.0, -4.0, ZR + 1.4], "fov": 70},
        {"name": "WISE 09 aerial", "eye": [40.0, -30.0, 24.0], "target": [9.5, 9.5, 3.0], "fov": 45}]
    return spec


# ------------------------------------------------------------------ checks

def validate(spec):
    """Static checks a person can read before Revit runs: returns a list of problems (empty = fine)."""
    probs = []
    lv = {l["name"] for l in spec["levels"]}
    ids = set()
    for group in ("walls", "glazing", "floors", "columns", "stairs"):
        for e in spec.get(group, []):
            if "level" in e and e["level"] not in lv:
                probs.append("%s %s: unknown level %s" % (group, e.get("id"), e["level"]))
            if e.get("id") in ids:
                probs.append("duplicate id %s" % e.get("id"))
            ids.add(e.get("id"))
    wt = {t["name"] for t in spec["wall_types"]}
    for w in spec["walls"]:
        if w["type"] not in wt:
            probs.append("wall %s: unknown type %s" % (w["id"], w["type"]))
        if w["height"] <= 0:
            probs.append("wall %s: height %.2f" % (w["id"], w["height"]))
        if seg_len(w["curve"]) < 0.05:
            probs.append("wall %s: too short" % w["id"])
    walls = {w["id"] for w in spec["walls"]}
    for d in spec["doors"]:
        if d["wall"] not in walls:
            probs.append("door on unknown wall %s" % d["wall"])
    for o in spec["openings"]:
        if o["wall"] not in walls:
            probs.append("opening on unknown wall %s" % o["wall"])
    for g in spec["glazing"]:
        if g.get("host") and g["host"] not in walls:
            probs.append("glazing %s: unknown host %s" % (g["id"], g["host"]))
    for f in spec["floors"]:
        for lp in f["loops"]:
            # closed loop: each end meets the next start
            for a, b in zip(lp, lp[1:] + lp[:1]):
                if math.dist(a[-1][:2], b[1][:2]) > 1e-3:
                    probs.append("floor %s: loop not closed at %s" % (f["id"], a[-1]))
                    break
        if f.get("slope"):
            run = math.dist(*[p[:2] for p in f["slope"]["arrow"]])
            s = f["slope"]["rise"] / run
            if s > 0.25:
                probs.append("floor %s: slope %.0f%% is steeper than a usable ramp" % (f["id"], 100 * s))
    return probs


def summary(spec):
    out = {"walls": len(spec["walls"]), "glazing": len(spec["glazing"]), "openings": len(spec["openings"]),
           "floors": len(spec["floors"]), "columns": len(spec["columns"]), "stairs": len(spec["stairs"]),
           "parapets": len(spec["parapets"]), "doors": len(spec["doors"]), "rooms": len(spec["rooms"]),
           "cameras": len(spec["cameras"])}
    out["wall_length_m"] = round(sum(seg_len(w["curve"]) for w in spec["walls"]), 2)
    return out


def write(spec, path):
    with open(path, "w") as f:
        json.dump(spec, f, indent=1)
    return path


# ------------------------------------------------------------------ drawing the plans (for people, and for the film)

def plan_png(spec, level, path, px_per_m=40, margin=3.0, cut=1.2, title=None, style="drawing"):
    """Draw one level as a plan: walls cut at `cut` m above the level, glazing thin, columns, floors outline, ramps."""
    from PIL import Image, ImageDraw, ImageFont
    pts = []
    for w in spec["walls"] + spec["glazing"]:
        pts += [w["curve"][1], w["curve"][-1]]
    for c in spec["columns"]:
        pts.append(c["center"])
    xs_, ys_ = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs_) - margin, max(xs_) + margin, min(ys_) - margin, max(ys_) + margin
    Wpx, Hpx = int((x1 - x0) * px_per_m), int((y1 - y0) * px_per_m)
    bg, ink, soft = ((247, 245, 240), (28, 30, 34), (150, 152, 156)) if style == "drawing" else ((18, 20, 26), (240, 240, 236), (120, 124, 130))
    im = Image.new("RGB", (Wpx, Hpx), bg)
    d = ImageDraw.Draw(im)
    P = lambda p: ((p[0] - x0) * px_per_m, (y1 - p[1]) * px_per_m)
    z = {l["name"]: l["z"] for l in spec["levels"]}[level]

    def draw_seg(s, width, fill, steps=48):
        if s[0] == "line":
            d.line([P(s[1]), P(s[2])], fill=fill, width=width)
            return
        a, b, c = [complex(*p[:2]) for p in s[1:4]]
        dd = 2 * (a.real * (b.imag - c.imag) + b.real * (c.imag - a.imag) + c.real * (a.imag - b.imag))
        ux = ((abs(a) ** 2) * (b.imag - c.imag) + (abs(b) ** 2) * (c.imag - a.imag) + (abs(c) ** 2) * (a.imag - b.imag)) / dd
        uy = ((abs(a) ** 2) * (c.real - b.real) + (abs(b) ** 2) * (a.real - c.real) + (abs(c) ** 2) * (b.real - a.real)) / dd
        o = complex(ux, uy); r = abs(a - o)
        t0 = math.atan2((a - o).imag, (a - o).real); tm = math.atan2((b - o).imag, (b - o).real); t1 = math.atan2((c - o).imag, (c - o).real)
        sw = (t1 - t0) % (2 * math.pi)
        if not ((tm - t0) % (2 * math.pi) < sw):
            sw = sw - 2 * math.pi
        poly = [P((o.real + r * math.cos(t0 + sw * k / steps), o.imag + r * math.sin(t0 + sw * k / steps))) for k in range(steps + 1)]
        d.line(poly, fill=fill, width=width)

    # floors of this level (outline only), ramps hatched by arrow
    for f in spec["floors"]:
        if f["level"] != level:
            continue
        for lp in f["loops"]:
            for s in lp:
                draw_seg(s, 1, soft)
        if f.get("slope"):
            a, b = f["slope"]["arrow"]
            d.line([P(a), P(b)], fill=soft, width=2)
            bx, by = P(b); ax, ay = P(a)
            ang = math.atan2(by - ay, bx - ax)
            for s_ in (2.6, -2.6):
                d.line([(bx, by), (bx - 12 * math.cos(ang + s_ / 6), by - 12 * math.sin(ang + s_ / 6))], fill=soft, width=2)
    tw = {t["name"]: t["thickness"] for t in spec["wall_types"]}
    for w in spec["walls"]:
        if w["level"] == level and w["base_offset"] <= cut <= w["base_offset"] + w["height"]:
            draw_seg(w["curve"], max(2, int(tw[w["type"]] * px_per_m)), ink)
    for o in spec["openings"]:
        pass
    for g in spec["glazing"]:
        if g["level"] == level:
            draw_seg(g["curve"], 3, (70, 120, 160) if style == "drawing" else (120, 180, 220))
    for c in spec["columns"]:
        if c["level"] == level or level != "SAV 00 Ground":
            r = c["d"] / 2 * px_per_m
            cx, cy = P(c["center"])
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=ink if c["level"] == level else None, outline=ink)
    for s in spec["stairs"]:
        cx, cy = P(s["center"]); r = s["radius"] * px_per_m
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ink, width=2)
        for k in range(12):
            a = 2 * math.pi * k / 12
            d.line([(cx, cy), (cx + r * math.cos(a), cy + r * math.sin(a))], fill=soft, width=1)
    try:
        font = ImageFont.truetype("/usr/share/fonts/opentype/inter/InterDisplay-Medium.otf", int(px_per_m * 0.42))
    except Exception:
        font = ImageFont.load_default()
    for r in spec["rooms"]:
        if r["level"] == level:
            x, y = P(r["point"])
            d.text((x, y), r["name"], fill=soft if style == "drawing" else (200, 200, 196), font=font, anchor="mm")
    if title:
        d.text((px_per_m * 0.8, px_per_m * 0.6), title, fill=ink, font=font)
    im.save(path)
    return path


if __name__ == "__main__":
    import sys
    s = villa_savoye()
    print(json.dumps(summary(s)))
    print("\n".join(validate(s)) or "valid")
    if len(sys.argv) > 1:
        write(s, sys.argv[1])
