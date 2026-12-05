# -*- coding: utf-8 -*-
"""grasshopper-revit-mcp, Revit side: build a house from a wise.revit-plan file (grmcp/plan.py) as native Revit elements.

Run from Dynamo with revit/wise_revit_run_local.dyn: Module = revit_plan,
Arguments = {"plan": "examples/villa_savoye/villa_savoye.plan.json", "mode": "build"}   (mode: dry | build | remove)

What it writes, everything tagged Comments = "wise:<stage>:<kind>:<id>" so a rerun replaces only its own work:
  levels            found by name (and moved) or created, with a floor plan view each ("<level> plan")
  materials, types  "WISE ..." materials (colour + render appearance), one-layer wall types, floor types per thickness
  walls             native Basic walls, straight or arc, with rectangular openings where the spec asks
  glazing           native curtain walls (straight or arc); strip windows embed in their host wall
  floors            native floors, with holes; ramps as sloped floors (slope arrow), landings at their offset
  columns           round pilotis as DirectShapes in the Columns category (no family needed)
  parapets          sloped ramp parapets as DirectShapes (Generic Models)
  stairs            a native spiral stair (StairsEditScope), one per level pair; DirectShape fallback if Revit refuses
  doors             the first loaded door family, if the model has one; else a door-sized wall opening
  rooms             native rooms with names
  cameras           perspective 3D views named as in the spec (D5 Sync turns Revit cameras into D5 scenes)

Every element is created in its own sub-step: one refusal is logged with Revit's message and the run goes on, so the
report lists exactly what failed and why (the lessons the repo keeps in revit/LESSONS.md). Never saves or closes.
"""
import json
import math
import os
import time
import traceback

import clr
clr.AddReference("RevitAPI")
import System  # noqa: E402
from System.Collections.Generic import List  # noqa: E402
import Autodesk.Revit.DB as DB  # noqa: E402
try:
    import Autodesk.Revit.DB.Visual as Visual  # noqa: E402
except Exception:  # pragma: no cover
    Visual = None

FT = 0.3048
APP = "grasshopper-revit-mcp"


def ft(m):
    return m / FT


def xyz(p, z=0.0):
    return DB.XYZ(ft(p[0]), ft(p[1]), ft(p[2] if len(p) > 2 else z))


def _id(e):
    i = e.Id if hasattr(e, "Id") else e
    return i.Value if hasattr(i, "Value") else i.IntegerValue


def _name(t):
    p = t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    return (p.AsString() if p else None) or getattr(t, "Name", "")


def _comment(el):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    return (p.AsString() or "") if p is not None else ""


def _tag(el, text):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if p is not None and not p.IsReadOnly:
        p.Set(text)


def curve(seg, z=0.0):
    if seg[0] == "line":
        return DB.Line.CreateBound(xyz(seg[1], z), xyz(seg[2], z))
    if seg[0] == "arc":
        return DB.Arc.Create(xyz(seg[1], z), xyz(seg[3], z), xyz(seg[2], z))  # end0, end1, point on arc
    raise ValueError("unknown segment " + str(seg[0]))


def loop(segs, z=0.0):
    c = List[DB.Curve]()
    for s in segs:
        c.Add(curve(s, z))
    return DB.CurveLoop.Create(c)


# ------------------------------------------------------------------ host: own transactions (Dynamo's one is closed)

def _doc():
    try:
        clr.AddReference("RevitServices")
        from RevitServices.Persistence import DocumentManager
        from RevitServices.Transactions import TransactionManager
        TransactionManager.Instance.ForceCloseTransaction()
        return DocumentManager.Instance.CurrentDBDocument
    except Exception:
        return None


import builtins  # noqa: E402

# A .NET class defined from Python can exist only once per process: Dynamo's reload would define it again and fail
# with "Duplicate type name within an assembly". Keep the first definition on builtins and reuse it.
_Swallow = getattr(builtins, "_wise_revit_plan_swallow", None)
if _Swallow is None:
    class _Swallow(DB.IFailuresPreprocessor):
        """Delete warnings (joins, overlaps) so a run never stops on a dialog; errors still roll the step back."""
        __namespace__ = "WiseRevitPlanV2"

        def PreprocessFailures(self, fa):
            for f in list(fa.GetFailureMessages()):
                if f.GetSeverity() == DB.FailureSeverity.Warning:
                    fa.DeleteWarning(f)
            return DB.FailureProcessingResult.Continue
    builtins._wise_revit_plan_swallow = _Swallow


class Run(object):
    def __init__(self, doc, stage, mode):
        self.doc, self.stage, self.mode = doc, stage, mode
        self.rep = {"stage": stage, "mode": mode, "steps": [], "failed": [], "made": {}}
        self.t0 = time.time()

    def tx(self, name, fn):
        """One transaction per step; a refusal is logged and the run goes on."""
        if self.mode == "dry":
            self.rep["steps"].append({"step": name, "dry": True})
            return None
        t = DB.Transaction(self.doc, "wise " + name)
        opts = t.GetFailureHandlingOptions()
        try:
            opts.SetFailuresPreprocessor(_Swallow())
            opts.SetClearAfterRollback(True)
            t.SetFailureHandlingOptions(opts)
        except Exception:
            pass
        t.Start()
        try:
            out = fn()
            st = t.Commit()
            ok = st == DB.TransactionStatus.Committed
            self.rep["steps"].append({"step": name, "ok": ok, "status": str(st)})
            if not ok:
                self.rep["failed"].append({"step": name, "why": "transaction " + str(st)})
            return out if ok else None
        except Exception as e:
            try:
                t.RollBack()
            except Exception:
                pass
            self.rep["steps"].append({"step": name, "ok": False})
            self.rep["failed"].append({"step": name, "why": str(e).split("\n")[0][:300]})
            return None

    def made(self, kind, n=1):
        self.rep["made"][kind] = self.rep["made"].get(kind, 0) + n

    def tagtext(self, kind, id_):
        return "wise:%s:%s:%s" % (self.stage, kind, id_)


# ------------------------------------------------------------------ cleanup

def ours(doc, stage):
    pre = "wise:%s:" % stage
    out = []
    for el in DB.FilteredElementCollector(doc).WhereElementIsNotElementType():
        try:
            if _comment(el).startswith(pre):
                out.append(el.Id)
        except Exception:
            pass
    return out


def remove(run, spec):
    doc = run.doc
    ids = ours(doc, run.stage)
    names = set(c["name"] for c in spec.get("cameras", []))
    names |= set("%s plan" % l["name"] for l in spec["levels"])
    views = [v.Id for v in DB.FilteredElementCollector(doc).OfClass(DB.View) if not v.IsTemplate and v.Name in names]
    active = doc.ActiveView.Id if hasattr(doc, "ActiveView") and doc.ActiveView is not None else None
    views = [v for v in views if v != active]

    def go():
        n = 0
        for i in list(ids) + views:
            try:
                if doc.GetElement(i) is not None:
                    doc.Delete(i)
                    n += 1
            except Exception:
                pass
        return n
    n = run.tx("remove previous", go)
    run.rep["removed"] = n or 0


# ------------------------------------------------------------------ materials and types

def material(run, m):
    doc = run.doc
    mat = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.Material) if x.Name == m["name"]), None)
    if mat is None:
        mat = doc.GetElement(DB.Material.Create(doc, m["name"]))
    r, g, b = m["rgb"]
    mat.Color = DB.Color(r, g, b)
    mat.UseRenderAppearanceForShading = False
    # a render appearance with the same colour, so renderers that read appearance assets (D5, Twinmotion) agree
    try:
        if mat.AppearanceAssetId == DB.ElementId.InvalidElementId:
            src = next((a for a in DB.FilteredElementCollector(doc).OfClass(DB.AppearanceAssetElement)
                        if (a.Name or "").lower().startswith("generic")), None) or \
                next(iter(DB.FilteredElementCollector(doc).OfClass(DB.AppearanceAssetElement)), None)
            if src is not None:
                dup = src.Duplicate(m["name"] + " appearance")
                mat.AppearanceAssetId = dup.Id
        run.rep.setdefault("appearance", []).append(m["name"])
    except Exception as e:
        run.rep.setdefault("warnings", []).append("appearance %s: %s" % (m["name"], str(e)[:120]))
    return mat.Id


def set_appearance_colours(run, spec):
    """Second pass, outside the material transaction: edit each WISE appearance's diffuse colour."""
    doc = run.doc
    def go():
        n = 0
        for m in spec["materials"]:
            mat = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.Material) if x.Name == m["name"]), None)
            if mat is None or mat.AppearanceAssetId == DB.ElementId.InvalidElementId:
                continue
            with_scope = Visual.AppearanceAssetEditScope(doc)
            try:
                asset = with_scope.Start(mat.AppearanceAssetId)
                prop = asset.FindByName("generic_diffuse")
                if prop is not None:
                    if not hasattr(prop, "SetValueAsColor"):
                        prop = clr.Convert(prop, Visual.AssetPropertyDoubleArray4d)
                    r, g, b = m["rgb"]
                    prop.SetValueAsColor(DB.Color(r, g, b))
                    n += 1
                with_scope.Commit(True)
            except Exception:
                with_scope.Cancel()
                raise
        return n
    run.rep["appearance_colours"] = run.tx("appearance colours", go)


def basic_wall_base(doc):
    ts = [t for t in DB.FilteredElementCollector(doc).OfClass(DB.WallType) if t.Kind == DB.WallKind.Basic]
    gen = [t for t in ts if "generic" in _name(t).lower()]
    if not ts:
        raise RuntimeError("no basic wall types in the model")
    return (gen or ts)[0]


def wall_type(run, wt, mats):
    doc = run.doc
    t = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.WallType) if _name(x) == wt["name"]), None)
    if t is None:
        t = basic_wall_base(doc).Duplicate(wt["name"])
    cs = t.GetCompoundStructure()
    layer = DB.CompoundStructureLayer(ft(wt["thickness"]), DB.MaterialFunctionAssignment.Structure,
                                      mats.get(wt["material"], DB.ElementId.InvalidElementId))
    cs.SetLayers(List[DB.CompoundStructureLayer]([layer]))
    try:
        cs.SetNumberOfShellLayers(DB.ShellLayerType.Exterior, 0)
        cs.SetNumberOfShellLayers(DB.ShellLayerType.Interior, 0)
    except Exception:
        pass
    t.SetCompoundStructure(cs)
    try:
        t.get_Parameter(DB.BuiltInParameter.FUNCTION_PARAM).Set(1 if wt.get("function") == "Exterior" else 0)
    except Exception:
        pass
    return t.Id


def curtain_type(run, name, embed):
    doc = run.doc
    t = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.WallType) if _name(x) == name), None)
    if t is None:
        cws = [x for x in DB.FilteredElementCollector(doc).OfClass(DB.WallType) if x.Kind == DB.WallKind.Curtain]
        if not cws:
            raise RuntimeError("no curtain wall types in the model")
        low = lambda x: _name(x).lower().replace("_", " ")
        pick = [x for x in cws if "storefront" in low(x)] if embed else \
            ([x for x in cws if "glazing" in low(x)] or [x for x in cws if "curtain wall" in low(x) and "empty" not in low(x)])
        t = (pick or cws)[0].Duplicate(name)
    p = t.LookupParameter("Automatically Embed")
    if p is not None and not p.IsReadOnly:
        p.Set(1 if embed else 0)
    # vertical grid every 1.2 m with mullions, no horizontal grid: reads as steel strip glazing
    for bip, val in (("SPACING_LAYOUT_VERT", 1), ("SPACING_LAYOUT_HORIZ", 0)):
        try:
            t.get_Parameter(getattr(DB.BuiltInParameter, bip)).Set(val)
        except Exception:
            pass
    try:
        t.get_Parameter(DB.BuiltInParameter.SPACING_LENGTH_VERT).Set(ft(1.2))
    except Exception:
        pass
    try:
        mt = next(iter(DB.FilteredElementCollector(doc).OfClass(DB.MullionType)), None)
        if mt is not None:
            for bip in ("AUTO_MULLION_INTERIOR_VERT", "AUTO_MULLION_BORDER1_VERT", "AUTO_MULLION_BORDER2_VERT",
                        "AUTO_MULLION_BORDER1_HORIZ", "AUTO_MULLION_BORDER2_HORIZ"):
                try:
                    t.get_Parameter(getattr(DB.BuiltInParameter, bip)).Set(mt.Id)
                except Exception:
                    pass
    except Exception:
        pass
    return t.Id


def floor_type(run, thickness, mats, mat_name, cache):
    doc = run.doc
    key = (round(thickness, 3), mat_name)
    if key in cache:
        return cache[key]
    name = "WISE slab %d mm %s" % (int(round(thickness * 1000)), (mat_name or "").replace("WISE ", ""))
    t = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.FloorType) if _name(x) == name), None)
    if t is None:
        base = [x for x in DB.FilteredElementCollector(doc).OfClass(DB.FloorType) if not x.IsFoundationSlab]
        gen = [x for x in base if "generic" in _name(x).lower()]
        t = (gen or base)[0].Duplicate(name)
    cs = t.GetCompoundStructure()
    lay = DB.CompoundStructureLayer(ft(thickness), DB.MaterialFunctionAssignment.Structure,
                                    mats.get(mat_name, DB.ElementId.InvalidElementId))
    cs.SetLayers(List[DB.CompoundStructureLayer]([lay]))
    try:
        cs.SetNumberOfShellLayers(DB.ShellLayerType.Exterior, 0)
        cs.SetNumberOfShellLayers(DB.ShellLayerType.Interior, 0)
        cs.VariableLayerIndex = -1
    except Exception:
        pass
    t.SetCompoundStructure(cs)
    cache[key] = t.Id
    return t.Id


# ------------------------------------------------------------------ levels and views

def levels(run, spec):
    doc = run.doc
    have = {l.Name: l for l in DB.FilteredElementCollector(doc).OfClass(DB.Level)}
    out = {}
    for l in spec["levels"]:
        lv = have.get(l["name"])
        if lv is None:
            lv = DB.Level.Create(doc, ft(l["z"]))
            lv.Name = l["name"]
            run.made("levels")
        else:
            lv.Elevation = ft(l["z"])
        out[l["name"]] = lv.Id
    vft = next((v for v in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType)
                if v.ViewFamily == DB.ViewFamily.FloorPlan), None)
    views = {v.Name for v in DB.FilteredElementCollector(doc).OfClass(DB.ViewPlan)}
    if vft is not None:
        for l in spec["levels"]:
            nm = "%s plan" % l["name"]
            if nm not in views:
                vp = DB.ViewPlan.Create(doc, vft.Id, out[l["name"]])
                vp.Name = nm
                run.made("plan views")
    return out


# ------------------------------------------------------------------ geometry builders

def build_walls(run, spec, lv, wtypes):
    doc = run.doc
    made = {}
    for w in spec["walls"]:
        def one(w=w):
            el = DB.Wall.Create(doc, curve(w["curve"]), wtypes[w["type"]], lv[w["level"]], ft(w["height"]),
                                ft(w.get("base_offset", 0.0)), False, False)
            _tag(el, run.tagtext("wall", w["id"]))
            try:
                el.get_Parameter(DB.BuiltInParameter.WALL_TOP_IS_ATTACHED)  # leave unattached
            except Exception:
                pass
            return el.Id
        i = run.tx("wall " + w["id"], one)
        if i is not None:
            made[w["id"]] = i
            run.made("walls")
    return made


def build_glazing(run, spec, lv, cw_embed, cw_free):
    doc = run.doc
    for g in spec["glazing"]:
        def one(g=g):
            tid = cw_embed if g.get("host") else cw_free
            el = DB.Wall.Create(doc, curve(g["curve"]), tid, lv[g["level"]], ft(g["height"]),
                                ft(g.get("base_offset", 0.0)), False, False)
            _tag(el, run.tagtext("glazing", g["id"]))
            return el.Id
        if run.tx("glazing " + g["id"], one) is not None:
            run.made("curtain walls")


def _wall_xy(seg, along):
    (x0, y0), (x1, y1) = seg[1][:2], seg[2][:2]
    L = math.hypot(x1 - x0, y1 - y0)
    t = max(0.0, min(1.0, along / L))
    return (x0 + t * (x1 - x0), y0 + t * (y1 - y0))


def build_openings(run, spec, lv, walls):
    doc = run.doc
    zlev = {l["name"]: l["z"] for l in spec["levels"]}
    wspec = {w["id"]: w for w in spec["walls"]}
    for k, o in enumerate(spec["openings"]):
        w = wspec[o["wall"]]
        if o["wall"] not in walls or w["curve"][0] != "line":
            run.rep["failed"].append({"step": "opening %d" % k, "why": "host wall missing or curved"})
            continue
        z0 = zlev[w["level"]] + o["base"]
        if "segment" in o:
            p0, p1 = o["segment"][1][:2], o["segment"][2][:2]
        else:
            p0, p1 = _wall_xy(w["curve"], o["along"][0]), _wall_xy(w["curve"], o["along"][1])

        def one(o=o, p0=p0, p1=p1, z0=z0):
            host = doc.GetElement(walls[o["wall"]])
            el = doc.Create.NewOpening(host, xyz(p0, z0), xyz(p1, z0 + o["height"]))
            return el.Id
        if run.tx("opening %d %s" % (k, o["kind"]), one) is not None:
            run.made("wall openings")


def build_floors(run, spec, lv, mats):
    doc = run.doc
    cache = {}
    for f in spec["floors"]:
        def one(f=f):
            tid = floor_type(run, f["type_thickness"], mats, f.get("material"), cache)
            loops = List[DB.CurveLoop]([loop(lp) for lp in f["loops"]])
            if f.get("slope"):
                a, b = f["slope"]["arrow"]
                arrow = DB.Line.CreateBound(xyz(a), xyz(b))
                run_len = math.dist(a[:2], b[:2])
                el = DB.Floor.Create(doc, loops, tid, lv[f["level"]], False, arrow, f["slope"]["rise"] / run_len)
            else:
                el = DB.Floor.Create(doc, loops, tid, lv[f["level"]])
            p = el.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM)
            if p is not None and abs(f.get("offset", 0.0)) > 1e-6:
                p.Set(ft(f["offset"]))
            _tag(el, run.tagtext(f.get("kind", "floor"), f["id"]))
            return el.Id
        if run.tx("floor " + f["id"], one) is not None:
            run.made("ramps" if f.get("kind") == "ramp" else "floors")


def _ds(doc, bic, solids, tag):
    cid = DB.ElementId(bic)
    if not DB.DirectShape.IsValidCategoryId(cid, doc):
        cid = DB.ElementId(DB.BuiltInCategory.OST_GenericModel)
    ds = DB.DirectShape.CreateElement(doc, cid)
    ds.ApplicationId = APP
    ds.ApplicationDataId = tag
    ds.SetShape(List[DB.GeometryObject](solids))
    _tag(ds, tag)
    return ds


def _circle_loop(c, r, z):
    ctr = xyz(c, z)
    a1 = DB.Arc.Create(ctr, ft(r), 0.0, math.pi, DB.XYZ.BasisX, DB.XYZ.BasisY)
    a2 = DB.Arc.Create(ctr, ft(r), math.pi, 2 * math.pi, DB.XYZ.BasisX, DB.XYZ.BasisY)
    return DB.CurveLoop.Create(List[DB.Curve]([a1, a2]))


def build_columns(run, spec):
    doc = run.doc
    zlev = {l["name"]: l["z"] for l in spec["levels"]}
    for c in spec["columns"]:
        def one(c=c):
            z = zlev[c["level"]]
            sol = DB.GeometryCreationUtilities.CreateExtrusionGeometry(
                List[DB.CurveLoop]([_circle_loop(c["center"], c["d"] / 2.0, z)]), DB.XYZ.BasisZ, ft(c["height"]))
            return _ds(doc, DB.BuiltInCategory.OST_Columns, [sol], run.tagtext("column", c["id"])).Id
        if run.tx("column " + c["id"], one) is not None:
            run.made("columns")


def build_parapets(run, spec):
    doc = run.doc
    for p in spec["parapets"]:
        def one(p=p):
            (x, y0, z0), (_, y1, z1) = p["p0"], p["p1"]
            h, t = p["height"], p["thickness"]
            xa = x - t / 2.0
            pts = [(xa, y0, z0), (xa, y1, z1), (xa, y1, z1 + h), (xa, y0, z0 + h)]
            crv = List[DB.Curve]()
            for a, b in zip(pts, pts[1:] + pts[:1]):
                crv.Add(DB.Line.CreateBound(xyz(a), xyz(b)))
            sol = DB.GeometryCreationUtilities.CreateExtrusionGeometry(
                List[DB.CurveLoop]([DB.CurveLoop.Create(crv)]), DB.XYZ.BasisX, ft(t))
            return _ds(doc, DB.BuiltInCategory.OST_GenericModel, [sol], run.tagtext("parapet", p["id"])).Id
        if run.tx("parapet " + p["id"], one) is not None:
            run.made("parapets")


def build_stairs(run, spec, lv):
    """Native spiral stairs, one per pair of consecutive levels. Needs no open transaction (StairsEditScope)."""
    doc = run.doc
    names = [l["name"] for l in spec["levels"]]
    zlev = {l["name"]: l["z"] for l in spec["levels"]}
    for s in spec["stairs"]:
        i0, i1 = names.index(s["base_level"]), names.index(s["top_level"])
        for k in range(i0, i1):
            b, t = names[k], names[k + 1]
            sid = "%s-%d" % (s["id"], k)
            if run.mode == "dry":
                run.rep["steps"].append({"step": "stair " + sid, "dry": True})
                continue
            try:
                scope = DB.StairsEditScope(doc, "wise spiral " + sid)
                stairs_id = scope.Start(lv[b], lv[t])
                tr = DB.Transaction(doc, "wise spiral run " + sid)
                try:
                    o = tr.GetFailureHandlingOptions()
                    o.SetFailuresPreprocessor(_Swallow())
                    tr.SetFailureHandlingOptions(o)
                except Exception:
                    pass
                tr.Start()
                st = doc.GetElement(stairs_id)
                h = zlev[t] - zlev[b]
                n_risers = max(2, int(math.ceil(h / 0.185)))
                try:
                    st.DesiredRisersNumber = n_risers
                except Exception:
                    pass
                tread = 0.25
                walk_r = s["radius"]
                included = min(2 * math.pi * 0.95, (n_risers - 1) * tread / walk_r)
                start = math.radians(s.get("start_angle", 0.0)) + k * included
                DB.Architecture.StairsRun.CreateSpiralRun(doc, stairs_id, xyz(s["center"], zlev[b]), ft(s["radius"]),
                                                          start, included, bool(s.get("clockwise", False)),
                                                          DB.Architecture.StairsRunJustification.Center)
                _tag(st, run.tagtext("stair", sid))
                tr.Commit()
                scope.Commit(_Swallow())
                run.made("stairs")
                run.rep["steps"].append({"step": "stair " + sid, "ok": True, "risers": n_risers,
                                         "turn_deg": round(math.degrees(included), 1)})
            except Exception as e:
                try:
                    if tr.HasStarted() and not tr.HasEnded():
                        tr.RollBack()
                except Exception:
                    pass
                try:
                    scope.Cancel()
                except Exception:
                    pass
                run.rep["failed"].append({"step": "stair " + sid, "why": str(e).split("\n")[0][:300]})
                _stair_fallback(run, s, sid, zlev[b], zlev[t])


def _stair_fallback(run, s, sid, z0, z1):
    """Helical steps as a DirectShape, so the walkthrough still has a stair when Revit refuses the native one."""
    doc = run.doc

    def one():
        n = max(2, int(math.ceil((z1 - z0) / 0.185)))
        sols = []
        c, r, w = s["center"], s["radius"], s["width"]
        turn = (n - 1) * 0.25 / r
        for i in range(n):
            a0 = math.radians(s.get("start_angle", 0.0)) + turn * i / n
            a1 = a0 + turn / n
            ri, ro = max(0.05, r - w / 2), r + w / 2
            pts = [(c[0] + ri * math.cos(a0), c[1] + ri * math.sin(a0)), (c[0] + ro * math.cos(a0), c[1] + ro * math.sin(a0)),
                   (c[0] + ro * math.cos(a1), c[1] + ro * math.sin(a1)), (c[0] + ri * math.cos(a1), c[1] + ri * math.sin(a1))]
            zi = z0 + (z1 - z0) * (i + 1) / n - 0.05
            crv = List[DB.Curve]()
            for a, b in zip(pts, pts[1:] + pts[:1]):
                crv.Add(DB.Line.CreateBound(xyz(a, zi), xyz(b, zi)))
            sols.append(DB.GeometryCreationUtilities.CreateExtrusionGeometry(
                List[DB.CurveLoop]([DB.CurveLoop.Create(crv)]), DB.XYZ.BasisZ, ft(0.05)))
        sols.append(DB.GeometryCreationUtilities.CreateExtrusionGeometry(
            List[DB.CurveLoop]([_circle_loop(c, 0.06, z0)]), DB.XYZ.BasisZ, ft(z1 - z0 + 1.0)))
        return _ds(doc, DB.BuiltInCategory.OST_Stairs, sols, run.tagtext("stair-fallback", sid)).Id
    if run.tx("stair fallback " + sid, one) is not None:
        run.made("stairs (fallback)")


def build_doors(run, spec, lv, walls):
    doc = run.doc
    syms = list(DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(DB.BuiltInCategory.OST_Doors))
    single = [s for s in syms if any(k in (s.FamilyName or "").lower() for k in ("single", "sgl"))] or syms
    single.sort(key=lambda s: abs(s.get_Parameter(DB.BuiltInParameter.DOOR_WIDTH).AsDouble() * FT - 0.85)
                if s.get_Parameter(DB.BuiltInParameter.DOOR_WIDTH) else 9)
    wspec = {w["id"]: w for w in spec["walls"]}
    zlev = {l["name"]: l["z"] for l in spec["levels"]}
    for k, d in enumerate(spec["doors"]):
        w = wspec[d["wall"]]
        if d["wall"] not in walls:
            run.rep["failed"].append({"step": "door %d" % k, "why": "host wall missing"})
            continue
        p = _wall_xy(w["curve"], d["at"])

        def one(d=d, w=w, p=p):
            host = doc.GetElement(walls[d["wall"]])
            if single:
                sym = single[0]
                if not sym.IsActive:
                    sym.Activate()
                    doc.Regenerate()
                el = doc.Create.NewFamilyInstance(xyz(p, zlev[w["level"]]), sym, host, doc.GetElement(lv[w["level"]]),
                                                  DB.Structure.StructuralType.NonStructural)
                _tag(el, run.tagtext("door", k))
                return "door"
            (x0, y0), (x1, y1) = w["curve"][1][:2], w["curve"][2][:2]
            L = math.hypot(x1 - x0, y1 - y0)
            ux, uy = (x1 - x0) / L, (y1 - y0) / L
            a = (p[0] - ux * d["width"] / 2, p[1] - uy * d["width"] / 2)
            b = (p[0] + ux * d["width"] / 2, p[1] + uy * d["width"] / 2)
            z = zlev[w["level"]] + w.get("base_offset", 0.0) + 0.0
            doc.Create.NewOpening(host, xyz(a, z), xyz(b, z + d["height"]))
            return "opening"
        r = run.tx("door %d" % k, one)
        if r is not None:
            run.made("doors" if r == "door" else "door openings")
    run.rep["door_family"] = (single[0].FamilyName + " : " + _name(single[0])) if single else None


def build_rooms(run, spec, lv):
    doc = run.doc
    for r in spec["rooms"]:
        def one(r=r):
            room = doc.Create.NewRoom(doc.GetElement(lv[r["level"]]), DB.UV(ft(r["point"][0]), ft(r["point"][1])))
            room.Name = r["name"]
            _tag(room, run.tagtext("room", r["name"]))
            return room.Id
        if run.tx("room " + r["name"], one) is not None:
            run.made("rooms")


def build_cameras(run, spec):
    doc = run.doc
    vft = next((v for v in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType)
                if v.ViewFamily == DB.ViewFamily.ThreeDimensional), None)
    have = {v.Name: v for v in DB.FilteredElementCollector(doc).OfClass(DB.View3D) if not v.IsTemplate}
    for c in spec["cameras"]:
        def one(c=c):
            v = have.get(c["name"])            # the active view survives the cleanup: aim it again, do not duplicate
            if v is None:
                v = DB.View3D.CreatePerspective(doc, vft.Id)
            e, t = xyz(c["eye"]), xyz(c["target"])
            fwd = t.Subtract(e).Normalize()
            right = fwd.CrossProduct(DB.XYZ.BasisZ).Normalize()
            up = right.CrossProduct(fwd).Normalize()
            v.SetOrientation(DB.ViewOrientation3D(e, up, fwd))
            if v.Name != c["name"]:
                v.Name = c["name"]
            try:
                for bic in (DB.BuiltInCategory.OST_Cameras, DB.BuiltInCategory.OST_Levels, DB.BuiltInCategory.OST_Grids):
                    cid = DB.ElementId(bic)
                    if v.CanCategoryBeHidden(cid):
                        v.SetCategoryHidden(cid, True)
            except Exception:
                pass
            try:
                v.CropBoxActive = True
                v.CropBoxVisible = False
            except Exception:
                pass
            try:
                v.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
                v.DetailLevel = DB.ViewDetailLevel.Fine
            except Exception:
                pass
            return v.Id
        if run.tx("camera " + c["name"], one) is not None:
            run.made("cameras")


# ------------------------------------------------------------------ read-back

def readback(run, spec):
    doc = run.doc
    pre = "wise:%s:" % run.stage
    counts = {}
    for el in DB.FilteredElementCollector(doc).WhereElementIsNotElementType():
        try:
            c = _comment(el)
        except Exception:
            continue
        if c.startswith(pre):
            k = c.split(":")[2]
            counts[k] = counts.get(k, 0) + 1
    rooms = []
    for r in DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_Rooms):
        if _comment(r).startswith(pre):
            nm = r.get_Parameter(DB.BuiltInParameter.ROOM_NAME)
            ar = r.get_Parameter(DB.BuiltInParameter.ROOM_AREA)
            rooms.append({"name": nm.AsString() if nm else None,
                          "area_m2": round(ar.AsDouble() * FT * FT, 2) if ar else None})
    run.rep["readback"] = {"by_kind": counts, "rooms": rooms}


# ------------------------------------------------------------------ entry

def _refresh(live):
    """Repaint the open view between steps so a screen recording shows the house going up. live = pause in seconds."""
    if not live:
        return
    try:
        clr.AddReference("RevitServices")
        from RevitServices.Persistence import DocumentManager
        DocumentManager.Instance.CurrentUIDocument.RefreshActiveView()
    except Exception:
        pass
    time.sleep(float(live))


def run(plan=None, mode="build", repo=None, doc=None, live=0, **_):
    t0 = time.time()
    path = plan if (plan and os.path.isabs(plan)) else os.path.join(repo or "", plan or "")
    with open(path) as f:
        spec = json.load(f)
    doc = doc or _doc()
    R = Run(doc, spec.get("stage", spec["name"]), mode)
    R.rep["plan"] = path
    try:
        if mode in ("build", "remove"):
            remove(R, spec)
            _refresh(live if mode == "remove" else 0)
        if mode == "remove":
            return _finish(R, path, t0)
        mats = {}
        lv = R.tx("levels and plan views", lambda: levels(R, spec)) or {}
        if mode == "dry":
            lv = {l.Name: l.Id for l in DB.FilteredElementCollector(doc).OfClass(DB.Level)}
            R.rep["would_build"] = {k: len(spec.get(k, [])) for k in ("walls", "glazing", "openings", "floors", "columns",
                                                                       "stairs", "parapets", "doors", "rooms", "cameras")}
            return _finish(R, path, t0)

        def mk_mats():
            for m in spec["materials"]:
                mats[m["name"]] = material(R, m)
            return True
        R.tx("materials", mk_mats)
        set_appearance_colours(R, spec)
        wtypes = {}

        def mk_types():
            for wt in spec["wall_types"]:
                wtypes[wt["name"]] = wall_type(R, wt, mats)
            return True
        R.tx("wall types", mk_types)
        cw = {}

        def mk_cw():
            cw["embed"] = curtain_type(R, "WISE strip glazing", True)
            cw["free"] = curtain_type(R, "WISE glass wall", False)
            return True
        R.tx("curtain types", mk_cw)
        build_columns(R, spec)
        _refresh(live)
        build_floors(R, spec, lv, mats)
        _refresh(live)
        walls = build_walls(R, spec, lv, wtypes)
        _refresh(live)
        build_openings(R, spec, lv, walls)
        build_glazing(R, spec, lv, cw.get("embed"), cw.get("free"))
        _refresh(live)
        build_parapets(R, spec)
        build_stairs(R, spec, lv)
        _refresh(live)
        build_doors(R, spec, lv, walls)
        build_rooms(R, spec, lv)
        build_cameras(R, spec)
        readback(R, spec)
    except Exception:
        R.rep["fatal"] = traceback.format_exc()
    return _finish(R, path, t0)


def _finish(R, path, t0):
    R.rep["seconds"] = round(time.time() - t0, 1)
    R.rep["verdict"] = "FAIL" if R.rep.get("fatal") else ("PASS" if not R.rep["failed"] else "PARTIAL")
    try:
        out = os.path.splitext(path)[0] + ".revit_report_%s.json" % time.strftime("%H%M%S")
        with open(out, "w") as f:
            json.dump(R.rep, f, indent=1, default=str)
        R.rep["report"] = out
    except Exception:
        pass
    short = {k: R.rep.get(k) for k in ("verdict", "made", "seconds", "report", "removed", "door_family")}
    short["failed"] = R.rep["failed"][:40]
    short["readback"] = R.rep.get("readback")
    if R.rep.get("fatal"):
        short["fatal"] = R.rep["fatal"][-1500:]
    return short
