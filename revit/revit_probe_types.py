# -*- coding: utf-8 -*-
"""Read-only: list what the open Revit model offers for building a house (types, families, levels, views).

The plan builder (revit_plan.py) picks its types from this, so a run never guesses a family name.
Writes <repo>/examples/_probe/revit_types.json and returns the same dict. Changes nothing in the model.
"""
import json
import os

import clr
clr.AddReference("RevitAPI")
import Autodesk.Revit.DB as DB  # noqa: E402


def _doc():
    clr.AddReference("RevitServices")
    from RevitServices.Persistence import DocumentManager
    return DocumentManager.Instance.CurrentDBDocument


def _name(el):
    p = el.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    return (p.AsString() if p else None) or getattr(el, "Name", "")


def _symbols(doc, bic):
    out = []
    for s in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(bic):
        out.append({"family": s.FamilyName, "type": _name(s), "id": s.Id.IntegerValue if hasattr(s.Id, "IntegerValue") else s.Id.Value})
    return out


def run(repo=None, doc=None, **_):
    doc = doc or _doc()
    rep = {"title": doc.Title, "path": doc.PathName, "is_family": doc.IsFamilyDocument}
    walls = []
    for t in DB.FilteredElementCollector(doc).OfClass(DB.WallType):
        w = None
        try:
            w = round(t.Width * 0.3048, 4)
        except Exception:
            pass
        embed = t.LookupParameter("Automatically Embed")
        walls.append({"type": _name(t), "kind": str(t.Kind), "width_m": w,
                      "auto_embed": (embed.AsInteger() if embed is not None else None)})
    rep["wall_types"] = walls
    rep["floor_types"] = [_name(t) for t in DB.FilteredElementCollector(doc).OfClass(DB.FloorType)]
    rep["roof_types"] = [_name(t) for t in DB.FilteredElementCollector(doc).OfClass(DB.RoofType)]
    rep["stairs_types"] = [_name(t) for t in DB.FilteredElementCollector(doc).OfClass(DB.Architecture.StairsType)]
    rep["railing_types"] = [_name(t) for t in DB.FilteredElementCollector(doc).OfClass(DB.Architecture.RailingType)]
    cats = {"doors": DB.BuiltInCategory.OST_Doors, "windows": DB.BuiltInCategory.OST_Windows,
            "furniture": DB.BuiltInCategory.OST_Furniture, "columns": DB.BuiltInCategory.OST_Columns,
            "structural_columns": DB.BuiltInCategory.OST_StructuralColumns,
            "plumbing": DB.BuiltInCategory.OST_PlumbingFixtures, "casework": DB.BuiltInCategory.OST_Casework,
            "lighting": DB.BuiltInCategory.OST_LightingFixtures, "planting": DB.BuiltInCategory.OST_Planting,
            "entourage": DB.BuiltInCategory.OST_Entourage, "generic": DB.BuiltInCategory.OST_GenericModel,
            "specialty": DB.BuiltInCategory.OST_SpecialityEquipment}
    rep["families"] = {k: _symbols(doc, v) for k, v in cats.items()}
    rep["levels"] = [{"name": l.Name, "z_m": round(l.Elevation * 0.3048, 4)} for l in DB.FilteredElementCollector(doc).OfClass(DB.Level)]
    rep["materials"] = sorted(m.Name for m in DB.FilteredElementCollector(doc).OfClass(DB.Material))
    rep["view3d"] = [v.Name for v in DB.FilteredElementCollector(doc).OfClass(DB.View3D) if not v.IsTemplate]
    rep["units_length"] = str(doc.GetUnits().GetFormatOptions(DB.SpecTypeId.Length).GetUnitTypeId().TypeId)
    app = doc.Application
    rep["revit"] = "%s %s" % (app.VersionName, app.VersionBuild)
    try:
        rep["library_paths"] = dict(app.GetLibraryPaths())
    except Exception:
        rep["library_paths"] = None
    if repo:
        out = os.path.join(repo, "examples", "_probe")
        if not os.path.isdir(out):
            os.makedirs(out)
        with open(os.path.join(out, "revit_types.json"), "w") as f:
            json.dump(rep, f, indent=1)
    return {"counts": {k: len(v) for k, v in rep["families"].items()}, "wall_types": len(walls),
            "revit": rep["revit"], "title": rep["title"], "written": bool(repo)}
