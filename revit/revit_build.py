# -*- coding: utf-8 -*-
"""grasshopper-revit-mcp, Revit side: build a family in Revit from a wise.revit-exchange file.

Runs inside Revit with no Rhino at all: from Dynamo (CPython 3 Python Script node, see revit/README.md),
or any Revit Python host that exposes the Revit API (pyRevit, RevitPythonShell).

What it writes, all tagged Comments = "wise:<stage>:<kind>:<n>" (floors, DirectShapes):
  levels    one per exchange level, found by name and moved, or created (no plan views are made)
  floors    native Floor elements, not structural, from the exact plate outlines (arcs + lines), on floor types
            'WISE slab <mm> mm' (one concrete layer at the family's slab thickness, made once and reused)
  massing   DirectShapes: Mass for skins, Generic Models for core, diagrid and spine. Smooth Revit solids
            (lofts through the floor profiles, round extruded members); triangulated only where Revit refuses one

Rules it keeps:
  - only elements carrying our tag for this stage are ever deleted, and they are deleted before writing,
    so a rerun replaces its own elements and never duplicates
  - levels are never deleted (other elements may be hosted on them); stale ones are reported
  - never saves, syncs or closes the model
  - mode "dry" reads the file and the model and reports what it would do, writing nothing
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

FT = 0.3048          # metres per foot, Revit's internal length unit
SQFT = FT * FT
APP_ID = "grasshopper-revit-mcp"
SCHEMA = "wise.revit-exchange"
CATS = {"Mass": DB.BuiltInCategory.OST_Mass, "GenericModel": DB.BuiltInCategory.OST_GenericModel}


class _RolledBack(Exception):
    pass


# ---------------------------------------------------------------- host: Dynamo if present, plain transactions otherwise

class _Host(object):
    def __init__(self, doc=None):
        self.dynamo = False
        if doc is None:
            clr.AddReference("RevitServices")
            from RevitServices.Persistence import DocumentManager
            from RevitServices.Transactions import TransactionManager
            self.tm = TransactionManager.Instance
            doc = DocumentManager.Instance.CurrentDBDocument
            self.dynamo = True
        self.doc = doc
        self._t = None

    def begin(self, name):
        if self.dynamo:
            # Dynamo owns the outer transaction; a sub-transaction lets us roll our own work back on failure
            self.tm.EnsureInTransaction(self.doc)
            self._t = DB.SubTransaction(self.doc)
        else:
            self._t = DB.Transaction(self.doc, name)
        self._t.Start()

    def end(self):
        self._t.Commit()
        self._t = None
        if self.dynamo:
            self.tm.TransactionTaskDone()

    def abort(self):
        try:
            if self._t is not None and self._t.HasStarted() and not self._t.HasEnded():
                self._t.RollBack()
        finally:
            self._t = None
            if self.dynamo:
                self.tm.TransactionTaskDone()


# ---------------------------------------------------------------- reading the model

def _comment(el):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    return (p.AsString() or "") if p is not None else ""


def _tag(el, text):
    p = el.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if p is not None and not p.IsReadOnly:
        p.Set(text)


def ours(doc, stage):
    pre = "wise:%s:" % stage
    out = []
    for cls in (DB.Floor, DB.DirectShape):
        for el in DB.FilteredElementCollector(doc).OfClass(cls):
            if _comment(el).startswith(pre):
                out.append(el)
    return out


def levels_by_name(doc):
    return {l.Name: l for l in DB.FilteredElementCollector(doc).OfClass(DB.Level)}


def _type_name(t):
    return t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString() or ""


def floor_type(doc):
    """A base floor type to duplicate: generic if the template has one, else the first non-foundation type."""
    types = [t for t in DB.FilteredElementCollector(doc).OfClass(DB.FloorType) if not t.IsFoundationSlab]
    if not types:
        raise RuntimeError("the Revit model has no floor types")
    generic = [t for t in types if "generic" in _type_name(t).lower()]
    return (generic or types)[0], _type_name((generic or types)[0])


def concrete_material(doc):
    mats = [m for m in DB.FilteredElementCollector(doc).OfClass(DB.Material) if "concrete" in (m.Name or "").lower()]
    cast = [m for m in mats if "cast" in m.Name.lower()]
    return (cast or mats)[0].Id if (cast or mats) else DB.ElementId.InvalidElementId


def slab_type(doc, thickness_m, cache):
    """'WISE slab <mm> mm': one concrete layer of the family's slab thickness. Found by name or made once."""
    mm = int(round(thickness_m * 1000))
    name = "WISE slab %d mm" % mm
    if name in cache:
        return cache[name]
    t = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.FloorType) if _type_name(x) == name), None)
    if t is None:
        base, _ = floor_type(doc)
        t = base.Duplicate(name)
    cs = t.GetCompoundStructure()
    if cs is None or abs(cs.GetWidth() * FT - mm / 1000.0) > 1e-4 or cs.LayerCount != 1:
        # Revit refuses a fresh single-layer structure on floor types ("wrong EndCap condition"), so edit the
        # type's own structure: one structural concrete layer at the slab thickness, no shell layers.
        layer = DB.CompoundStructureLayer((mm / 1000.0) / FT, DB.MaterialFunctionAssignment.Structure, concrete_material(doc))
        cs.SetLayers(List[DB.CompoundStructureLayer]([layer]))
        for side in (DB.ShellLayerType.Exterior, DB.ShellLayerType.Interior):
            try:
                cs.SetNumberOfShellLayers(side, 0)
            except Exception:
                pass
        try:
            cs.VariableLayerIndex = -1
        except Exception:
            pass
        try:
            cs.StructuralMaterialIndex = 0
        except Exception:
            pass
        t.SetCompoundStructure(cs)
    cache[name] = t
    return t


# ---------------------------------------------------------------- geometry

def _xyz(p):
    return DB.XYZ(p[0] / FT, p[1] / FT, p[2] / FT)


def curve_loop(loop):
    crvs = List[DB.Curve]()
    for s in loop:
        if s[0] == "line":
            crvs.Add(DB.Line.CreateBound(_xyz(s[1]), _xyz(s[2])))
        elif s[0] == "arc":
            crvs.Add(DB.Arc.Create(_xyz(s[1]), _xyz(s[3]), _xyz(s[2])))     # end0, end1, point on arc
        else:
            raise ValueError("unknown segment " + str(s[0]))
    return DB.CurveLoop.Create(crvs)


def shape(solids):
    """Triangulated fallback: DirectShape geometry from {v, f} meshes."""
    b = DB.TessellatedShapeBuilder()
    for s in solids:
        v = [_xyz(p) for p in s["v"]]
        b.OpenConnectedFaceSet(True)
        for tri in s["f"]:
            b.AddFace(DB.TessellatedFace(List[DB.XYZ]([v[i] for i in tri]), DB.ElementId.InvalidElementId))
        b.CloseConnectedFaceSet()
    b.Target = DB.TessellatedShapeBuilderTarget.AnyGeometry
    b.Fallback = DB.TessellatedShapeBuilderFallback.Mesh
    b.Build()
    return list(b.GetBuildResult().GetGeometricalObjects())


def _opts():
    return DB.SolidOptions(DB.ElementId.InvalidElementId, DB.ElementId.InvalidElementId)


def loft(profiles, chunk=None):
    """Smooth solid(s) through the profiles. If Revit refuses one loft, try overlapping chunks of `chunk` profiles."""
    if not chunk:
        return [DB.GeometryCreationUtilities.CreateLoftGeometry(List[DB.CurveLoop]([curve_loop(l) for l in profiles]), _opts())]
    out, i = [], 0
    while i < len(profiles) - 1:
        part = profiles[i:i + chunk + 1]
        out.append(DB.GeometryCreationUtilities.CreateLoftGeometry(List[DB.CurveLoop]([curve_loop(l) for l in part]), _opts()))
        i += chunk
    return out


def _unit(v):
    L = math.sqrt(sum(x * x for x in v))
    return [x / L for x in v], L


def member(p0, p1, r):
    """A round member: a circle at p0, square to the axis, extruded to p1."""
    d, L = _unit([p1[k] - p0[k] for k in range(3)])
    ref = (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0)
    u, _ = _unit([d[1] * ref[2] - d[2] * ref[1], d[2] * ref[0] - d[0] * ref[2], d[0] * ref[1] - d[1] * ref[0]])
    w = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]]

    def at(a):
        return [p0[k] + r * (math.cos(a) * u[k] + math.sin(a) * w[k]) for k in range(3)]
    loop = [["arc", at(0.0), at(math.pi / 2), at(math.pi)], ["arc", at(math.pi), at(1.5 * math.pi), at(2 * math.pi)]]
    return DB.GeometryCreationUtilities.CreateExtrusionGeometry(List[DB.CurveLoop]([curve_loop(loop)]), DB.XYZ(*d), L / FT)


def massing_geometry(g):
    """Smooth geometry for one massing role, item by item, falling back to the triangulated solid only where needed.
    Returns (geometry objects, how many smooth, how many fell back)."""
    geo, smooth, fallback = [], 0, 0
    items = g.get("lofts") or g.get("members") or []
    if not items:
        return shape(g["solids"]), 0, len(g["solids"])
    for i, it in enumerate(items):
        made = None
        try:
            made = [member(*it)] if "members" in g else loft(it)
        except Exception:
            if "lofts" in g:
                for chunk in (16, 4):
                    try:
                        made = loft(it, chunk)
                        break
                    except Exception:
                        made = None
        if made:
            geo.extend(made)
            smooth += 1
        else:
            geo.extend(shape([g["solids"][i]]))
            fallback += 1
    return geo, smooth, fallback


# ---------------------------------------------------------------- the build

def load(path):
    with open(path, encoding="utf-8") as f:
        x = json.load(f)
    if x.get("schema") != SCHEMA:
        raise ValueError("%s is not a %s file" % (path, SCHEMA))
    return x


def build(path, mode="build", doc=None, massing=True):
    """mode: 'dry' (report only), 'build' (replace our elements for this stage), 'remove' (delete them).
    Returns a report dict and writes it next to the exchange file."""
    t0 = time.time()
    rep = {"exchange": path, "mode": mode, "steps": []}

    def step(label, ok=True, **kw):
        kw.update(step=label, ok=ok, t=round(time.time() - t0, 2))
        rep["steps"].append(kw)
        return ok

    host = None
    try:
        x = load(path)
        host = _Host(doc)
        doc = host.doc
        if doc is None or doc.IsFamilyDocument:
            step("revit", False, why="open a Revit project (not a family) first")
            return _finish(rep, path, t0)
        stage, prefix = x["stage"], x["prefix"]
        rep.update(name=x["name"], stage=stage, prefix=prefix, expected=x["expected"])
        step("revit", title=doc.Title, saved_path=doc.PathName or None, dynamo=host.dynamo)

        old = ours(doc, stage)
        lv_all = levels_by_name(doc)
        want = [l["name"] for l in x["levels"]]
        stale = sorted(n for n in lv_all if n.startswith(prefix + " ") and n not in want)
        step("read", existing_tagged=len(old), existing_levels=len([n for n in want if n in lv_all]), stale_levels=stale)

        if mode == "dry":
            step("dry_run", would_write={"levels": len(x["levels"]), "floors": len(x["floors"]),
                                         "directshapes": len(x["massing"]) if massing else 0},
                 would_delete=len(old))
            return _finish(rep, path, t0)

        host.begin("grasshopper-revit-mcp " + x["name"])
        try:
            ids = List[DB.ElementId]([e.Id for e in old])
            if ids.Count:
                doc.Delete(ids)
            step("clear", deleted=len(old))
            if mode == "remove":
                host.end()
                return _finish(rep, path, t0)

            made = moved = 0
            lv = {}
            for l in x["levels"]:
                z = l["z"] / FT
                el = lv_all.get(l["name"])
                if el is None:
                    el = DB.Level.Create(doc, z)
                    el.Name = l["name"]
                    made += 1
                elif abs(el.ProjectElevation - z) > 1e-7:
                    el.Elevation = z
                    moved += 1
                lv[l["name"]] = el
            step("levels", created=made, moved=moved, reused=len(x["levels"]) - made - moved)

            types, done, failed = {}, 0, []
            for f in x["floors"]:
                try:
                    ft = slab_type(doc, f.get("thickness", 0.3), types)
                    fl = DB.Floor.Create(doc, List[DB.CurveLoop]([curve_loop(f["loop"])]), ft.Id, lv[f["level"]].Id, False, None, 0.0)
                    off = fl.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM)
                    if off is not None and not off.IsReadOnly:
                        off.Set(0.0)
                    _tag(fl, "wise:%s:%s:%d" % (stage, f["kind"], f["index"]))
                    done += 1
                except Exception as e:
                    failed.append({"level": f["level"], "error": str(e)})
            step("floors", ok=not failed, created=done, failed=failed[:5], floor_types=sorted(types))
            if failed:
                raise _RolledBack("%d floors failed: nothing kept for %s, the previous elements are back" % (len(failed), x["name"]))

            if massing:
                made_ds, errs, how = {}, [], {}
                for g in x["massing"]:
                    try:
                        geo, n_smooth, n_mesh = massing_geometry(g)
                        how[g["role"]] = {"smooth": n_smooth, "triangulated": n_mesh}
                        ds = DB.DirectShape.CreateElement(doc, DB.ElementId(CATS[g["category"]]))
                        ds.ApplicationId = APP_ID
                        ds.ApplicationDataId = "%s:%s" % (stage, g["role"])
                        ds.SetShape(List[DB.GeometryObject](geo))
                        ds.SetName("%s %s" % (prefix, g["role"]))
                        _tag(ds, "wise:%s:%s:0" % (stage, g["role"]))
                        made_ds[g["role"]] = len(geo)
                    except Exception as e:
                        errs.append("%s: %s" % (g["role"], e))
                step("massing", ok=not errs, directshapes=made_ds, geometry=how, errors=errs)
            host.end()
        except _RolledBack as e:
            host.abort()
            step("rolled_back", False, why=str(e))
            return _finish(rep, path, t0)
        except Exception:
            host.abort()
            raise

        # read back from Revit, after the transaction
        try:
            doc.Regenerate()
        except Exception:
            pass
        mine = ours(doc, stage)
        floors = [e for e in mine if isinstance(e, DB.Floor)]
        dss = [e for e in mine if isinstance(e, DB.DirectShape)]
        by_tag = {}
        for e in floors:
            _, _, kind, i = _comment(e).split(":")
            by_tag[(kind, int(i))] = e
        ratios, struct, thick_err = [], 0, 0.0
        for f in x["floors"]:
            e = by_tag.get((f["kind"], f["index"]))
            if e is None:
                continue
            a = e.get_Parameter(DB.BuiltInParameter.HOST_AREA_COMPUTED).AsDouble() * SQFT
            ratios.append(a / f["area_m2"])
            sp = e.get_Parameter(DB.BuiltInParameter.FLOOR_PARAM_IS_STRUCTURAL)
            struct += 1 if (sp is not None and sp.AsInteger() == 1) else 0
            tp = e.get_Parameter(DB.BuiltInParameter.FLOOR_ATTR_THICKNESS_PARAM)
            if tp is not None:
                thick_err = max(thick_err, abs(tp.AsDouble() * FT - f.get("thickness", tp.AsDouble() * FT)))
        lv_all = levels_by_name(doc)
        z_err = max(abs(lv_all[l["name"]].ProjectElevation * FT - l["z"]) for l in x["levels"])
        worst = max(ratios, key=lambda r: abs(r - 1.0)) if ratios else None
        ok = (len(floors) == len(x["floors"]) and z_err < 1e-4 and worst is not None and abs(worst - 1.0) < 0.002
              and struct == 0 and thick_err < 0.0006 and (not massing or len(dss) == len(x["massing"])))
        step("readback", ok=ok, floors=len(floors), expected_floors=len(x["floors"]), directshapes=len(dss),
             expected_directshapes=len(x["massing"]) if massing else 0, levels=len([l for l in x["levels"] if l["name"] in lv_all]),
             max_level_error_m=round(z_err, 7), floor_area_vs_exchange_worst=round(worst, 6) if worst else None,
             structural_floors=struct, max_slab_thickness_error_m=round(thick_err, 6))
    except Exception:
        step("crash", False, error=traceback.format_exc())
    return _finish(rep, path, t0)


def _finish(rep, path, t0):
    rep["seconds"] = round(time.time() - t0, 2)
    rep["verdict"] = "PASS" if all(s.get("ok", True) for s in rep["steps"]) else "FAIL"
    try:
        out = os.path.splitext(path)[0] + ".revit_report_%s.json" % time.strftime("%Y%m%d_%H%M%S")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2, default=str)
        rep["report"] = out
    except Exception as e:
        rep["report_error"] = str(e)
    return rep


def build_all(paths, mode="build", doc=None, massing=True):
    """Several exchange files in one go (the Dynamo node calls this). Returns a short summary per file."""
    if isinstance(paths, str):
        paths = [p for p in paths.replace(";", "\n").splitlines() if p.strip()]
    res = []
    for p in paths:
        r = build(p.strip(), mode, doc, massing)
        rb = next((s for s in r["steps"] if s["step"] == "readback"), None)
        res.append({"name": r.get("name"), "verdict": r["verdict"], "seconds": r["seconds"], "readback": rb,
                    "failed": [s for s in r["steps"] if not s.get("ok", True)], "report": r.get("report")})
    return res
