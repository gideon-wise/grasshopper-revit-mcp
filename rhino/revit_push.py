#! python3
# -*- coding: utf-8 -*-
"""OPTIONAL, NOT RUN YET. Grasshopper -> Revit through Rhino.Inside.Revit, in the Rhino that Rhino.Inside starts INSIDE Revit.
The default Revit route needs no Rhino in Revit: see revit/README.md. Starting Rhino inside Revit runs Rhino's licence check.

One push = one family:
  1. compile the family spec and build it on a new Grasshopper canvas (same atomic apply as the Rhino demos)
  2. read the plates, gap plates and massing straight off the canvas
  3. write to the open Revit model in one TransactionGroup:
       levels   one per plate, named "<PREFIX> L001", found by name and moved if they exist
       floors   native Floor elements, not structural, from each plate (Rhino.Inside converts the curves)
       massing  DirectShapes (Mass for skins, Generic Models for core, diagrid and spine)
     Everything this tool writes carries Comments = "wise:<stage>:<role>:<n>". Before writing, every element
     with that stage is deleted, so a rerun replaces its own elements and never duplicates (tracking = update).
  4. read back from Revit: counts, level elevations against the plates, floor areas against Grasshopper's areas.

Never saves the Revit model. Never touches elements without our Comments tag. Never changes Rhino's settings.
"""
import importlib
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import clr  # noqa: E402
clr.AddReference("RevitAPI")
clr.AddReference("RhinoInside.Revit")
import System  # noqa: E402
from System.Collections.Generic import List  # noqa: E402
import Autodesk.Revit.DB as DB  # noqa: E402
import Rhino  # noqa: E402
import scriptcontext as sc  # noqa: E402
from RhinoInside.Revit import Revit  # noqa: E402
from RhinoInside.Revit.Convert.Geometry import GeometryEncoder, ShapeEncoder  # noqa: E402

from grmcp import family as F, compile as C, variants as V  # noqa: E402
import wise_gh as W  # noqa: E402

for _m in (F, C, V, W):
    importlib.reload(_m)

APP_ID = "grasshopper-revit-mcp"
FT = 0.3048           # metres per foot (Revit's internal length unit is the foot)
SQFT = FT * FT

# output key -> (role, Revit category, how to write it)
MASSING = (("skin", "skin", DB.BuiltInCategory.OST_Mass),
           ("core", "core", DB.BuiltInCategory.OST_GenericModel),
           ("diagrid", "diagrid", DB.BuiltInCategory.OST_GenericModel))


class _Quiet(DB.IFailuresPreprocessor):
    """Delete warnings (overlapping massing, short curves) so no modal dialog blocks the run. Errors still fail."""
    __namespace__ = "WiseRevit"

    def PreprocessFailures(self, accessor):
        for f in list(accessor.GetFailureMessages()):
            if f.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(f)
        return DB.FailureProcessingResult.Continue


def _txn(doc, name):
    t = DB.Transaction(doc, name)
    opts = t.GetFailureHandlingOptions()
    try:
        opts.SetFailuresPreprocessor(_Quiet())
    except Exception:
        pass
    opts.SetClearAfterRollback(True)
    t.SetFailureHandlingOptions(opts)
    return t


def _comment(el):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    return (p.AsString() or "") if p is not None else ""


def _tag(el, text):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if p is not None and not p.IsReadOnly:
        p.Set(text)


def ours(doc, stage):
    """Elements this tool wrote for a stage (floors and DirectShapes), found by their Comments tag."""
    pre = "wise:%s:" % stage
    out = []
    for el in DB.FilteredElementCollector(doc).WhereElementIsNotElementType():
        try:
            if _comment(el).startswith(pre):
                out.append(el)
        except Exception:
            pass
    return out


def levels_named(doc, prefix):
    return {l.Name: l for l in DB.FilteredElementCollector(doc).OfClass(DB.Level) if l.Name.startswith(prefix + " ")}


def floor_type(doc):
    types = [t for t in DB.FilteredElementCollector(doc).OfClass(DB.FloorType) if not t.IsFoundationSlab]
    if not types:
        raise RuntimeError("the Revit model has no floor types")
    generic = [t for t in types if "generic" in (t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString() or "").lower()]
    return (generic or types)[0]


def _moved(geom, scale, origin):
    g = geom.Duplicate()
    g.Transform(Rhino.Geometry.Transform.Translation(origin[0], origin[1], origin[2]))
    if abs(scale - 1.0) > 1e-12:
        g.Transform(Rhino.Geometry.Transform.Scale(Rhino.Geometry.Point3d.Origin, scale))
    return g


def push(family_file, name, stage, prefix, origin=(0.0, 0.0, 0.0), max_floors=None, massing=True, dry_run=False):
    """Build the family in Grasshopper and write it into the active Revit model. Returns a report dict."""
    rep = {"family_file": family_file, "name": name, "stage": stage, "prefix": prefix, "origin": list(origin),
           "max_floors": max_floors, "dry_run": dry_run, "steps": []}
    t0 = time.time()

    def step(label, ok=True, **kw):
        kw.update(step=label, ok=ok, t=round(time.time() - t0, 2))
        rep["steps"].append(kw)
        print("[grasshopper-revit-mcp] revit %s %s %s" % (name, label, "ok" if ok else "FAILED"))
        return ok

    try:
        doc = Revit.ActiveDBDocument
        if doc is None:
            step("revit", False, why="no Revit model is open: open or create a project first")
            return rep
        if doc.IsFamilyDocument:
            step("revit", False, why="the active Revit document is a family, not a project")
            return rep
        step("revit", title=doc.Title, path=doc.PathName or None,
             length_unit=str(doc.GetUnits().GetFormatOptions(DB.SpecTypeId.Length).GetUnitTypeId().TypeId))

        # Rhino.Inside converts from Rhino's model units; our family is in metres
        scale = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Meters, sc.doc.ModelUnitSystem)

        spec = F.load(family_file)
        chk = F.check(spec)
        if not step("rules", chk["ok"], gate=chk["gate"], errors=chk["errors"]):
            return rep
        defn = C.definition(spec)
        gh = W.new_document(name + "_revit")
        res = W.apply(defn, gh, solve=True)
        if not step("apply", res["ok"], objects=res.get("objects"), wires=res.get("wires"), errors=res.get("errors")):
            return rep
        refs = res["refs"]
        outs = defn["metadata"]["extensions"]["wisestack.family"]["outputs"]

        def get(key):
            if key not in outs:
                return []
            items, _ = W.output_items(gh, refs[str(outs[key][0])], outs[key][1])
            return [x for x in items if x is not None]

        msgs = W.messages(gh)
        plates = get("plates")
        gaps = get("gap_plates")
        areas = [float(a) for a in get("areas")]
        if not step("grasshopper", not msgs["errors"] and len(plates) > 0, plates=len(plates), gap_plates=len(gaps),
                    areas=len(areas), errors=msgs["errors"], rhino_units=str(sc.doc.ModelUnitSystem), scale_to_model=scale):
            return rep

        rows = [("floor", i, c) for i, c in enumerate(plates)] + [("gap", i, c) for i, c in enumerate(gaps)]
        rows.sort(key=lambda r: r[2].PointAtStart.Z)
        if max_floors:
            rows = rows[:int(max_floors)]
        exp_z = [r[2].PointAtStart.Z + origin[2] for r in rows]

        if dry_run:
            step("dry_run", would_write={"levels": len(rows), "floors": len([r for r in rows if r[0] == "floor"]),
                                         "gap_floors": len([r for r in rows if r[0] == "gap"])})
            return rep

        ft_type = floor_type(doc)
        group = DB.TransactionGroup(doc, "grasshopper-revit-mcp push " + name)
        group.Start()
        try:
            # 1. clear what we wrote last time for this stage (never anything else)
            t = _txn(doc, "wise clear " + stage)
            t.Start()
            old = ours(doc, stage)
            ids = List[DB.ElementId]([e.Id for e in old])
            if ids.Count:
                doc.Delete(ids)
            t.Commit()
            step("clear", cleared=len(old))

            # 2. levels: found by name and moved, or created
            t = _txn(doc, "wise levels " + stage)
            t.Start()
            existing = levels_named(doc, prefix)
            lv, made, moved = [], 0, 0
            for k, (kind, i, crv) in enumerate(rows):
                nm = "%s L%03d%s" % (prefix, k + 1, "g" if kind == "gap" else "")
                z_ft = exp_z[k] / FT
                lvl = existing.get(nm)
                if lvl is None:
                    lvl = DB.Level.Create(doc, z_ft)
                    lvl.Name = nm
                    made += 1
                elif abs(lvl.ProjectElevation - z_ft) > 1e-6:
                    lvl.Elevation = z_ft
                    moved += 1
                lv.append(lvl)
            t.Commit()
            step("levels", created=made, moved=moved, reused=len(rows) - made - moved)

            # 3. floors from the plates, Rhino.Inside converts the curves
            t = _txn(doc, "wise floors " + stage)
            t.Start()
            fl, failed = [], []
            for k, (kind, i, crv) in enumerate(rows):
                try:
                    loop = GeometryEncoder.ToCurveLoop(_moved(crv, scale, origin))
                    f = DB.Floor.Create(doc, List[DB.CurveLoop]([loop]), ft_type.Id, lv[k].Id, False, None, 0.0)
                    off = f.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM)
                    if off is not None and not off.IsReadOnly:
                        off.Set(0.0)
                    _tag(f, "wise:%s:%s:%d" % (stage, kind, i))
                    fl.append((kind, i, f))
                except Exception as e:
                    failed.append({"kind": kind, "index": i, "error": str(e)})
            t.Commit()
            step("floors", ok=not failed, created=len(fl), failed=failed[:5], floor_type=ft_type.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString())

            # 4. massing as DirectShapes
            shapes = []
            if massing:
                t = _txn(doc, "wise massing " + stage)
                t.Start()
                for key, role, cat in MASSING:
                    for j, g in enumerate(get(key)):
                        try:
                            geo = ShapeEncoder.ToShape(_moved(g, scale, origin))
                            ds = DB.DirectShape.CreateElement(doc, DB.ElementId(cat))
                            ds.ApplicationId = APP_ID
                            ds.ApplicationDataId = "%s:%s:%d" % (stage, role, j)
                            ds.SetShape(List[DB.GeometryObject](geo))
                            ds.SetName("%s %s %d" % (prefix, role, j))
                            _tag(ds, "wise:%s:%s:%d" % (stage, role, j))
                            shapes.append(role)
                        except Exception as e:
                            shapes.append("error %s %d: %s" % (role, j, e))
                t.Commit()
                errs = [s for s in shapes if s.startswith("error")]
                step("massing", ok=not errs, directshapes={r: shapes.count(r) for r in set(shapes) if not r.startswith("error")}, errors=errs[:5])

            group.Assimilate()
        except Exception:
            if group.HasStarted():
                group.RollBack()
            raise

        # 5. read back from Revit
        doc.Regenerate()
        mine = ours(doc, stage)
        floors = [e for e in mine if isinstance(e, DB.Floor)]
        dss = [e for e in mine if isinstance(e, DB.DirectShape)]
        lvls = levels_named(doc, prefix)
        z_err = max(abs(lvls[n].ProjectElevation * FT - z) for n, z in
                    zip(["%s L%03d%s" % (prefix, k + 1, "g" if r[0] == "gap" else "") for k, r in enumerate(rows)], exp_z))
        ratios = []
        for e in floors:
            kind, i = _comment(e).split(":")[2:4]
            if kind == "floor" and int(i) < len(areas) and areas[int(i)] > 0:
                a = e.get_Parameter(DB.BuiltInParameter.HOST_AREA_COMPUTED).AsDouble() * SQFT / (scale * scale)
                ratios.append(a / areas[int(i)])
        worst = max(ratios, key=lambda r: abs(r - 1.0)) if ratios else None
        exp_floors = len(rows)
        ok = (len(floors) == exp_floors and z_err < 0.001 and worst is not None and abs(worst - 1.0) < 0.01)
        step("readback", ok=ok, floors=len(floors), expected_floors=exp_floors, directshapes=len(dss),
             levels_with_prefix=len(lvls), max_level_error_m=round(z_err, 6), floor_area_vs_grasshopper_worst=worst,
             structural=[e.get_Parameter(DB.BuiltInParameter.FLOOR_PARAM_IS_STRUCTURAL).AsInteger() for e in floors[:1]])
    except Exception:
        step("crash", False, error=traceback.format_exc())
    finally:
        rep["seconds"] = round(time.time() - t0, 2)
        rep["verdict"] = "PASS" if all(s.get("ok", True) for s in rep["steps"]) else "FAIL"
        out = os.path.join(ROOT, "examples", name, "revit")
        if not os.path.isdir(out):
            os.makedirs(out)
        with open(os.path.join(out, "report_%s.json" % time.strftime("%Y%m%d_%H%M%S")), "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2, default=str)
        print("[grasshopper-revit-mcp] revit %s verdict %s" % (name, rep["verdict"]))
    return rep
