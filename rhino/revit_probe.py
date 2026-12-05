#! python3
"""Inside Revit, in the Rhino that Rhino.Inside starts: _-RunPythonScript <repo>\\rhino\\revit_probe.py
Checks the Revit side without writing anything: imports, the open model, units, and that a transaction can start here."""
import json, os, sys, traceback
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
r = {}
try:
    import clr
    clr.AddReference("RevitAPI")
    clr.AddReference("RhinoInside.Revit")
    import Autodesk.Revit.DB as DB
    import Rhino, scriptcontext as sc
    from RhinoInside.Revit import Revit
    import RhinoInside.Revit as RIR
    r["rhino"] = str(Rhino.RhinoApp.Version)
    r["rhino_units"] = str(sc.doc.ModelUnitSystem)
    r["rir_assembly"] = str(clr.GetClrType(Revit).Assembly.GetName().Version)
    app = Revit.ActiveDBApplication
    r["revit"] = "%s %s" % (app.VersionName, app.SubVersionNumber) if app else None
    doc = Revit.ActiveDBDocument
    r["doc"] = doc.Title if doc else None
    if doc:
        r["family_doc"] = doc.IsFamilyDocument
        r["length_unit"] = str(doc.GetUnits().GetFormatOptions(DB.SpecTypeId.Length).GetUnitTypeId().TypeId)
        r["levels"] = DB.FilteredElementCollector(doc).OfClass(DB.Level).GetElementCount()
        r["floor_types"] = [t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString() for t in DB.FilteredElementCollector(doc).OfClass(DB.FloorType)][:8]
        t = DB.Transaction(doc, "wise probe")
        r["txn_start"] = str(t.Start())
        r["txn_rollback"] = str(t.RollBack())
except Exception:
    r["error"] = traceback.format_exc()
out = os.path.join(ROOT, "examples", "revit_probe.json")
with open(out, "w") as f:
    json.dump(r, f, indent=2)
print("[grasshopper-revit-mcp] revit probe: " + json.dumps(r))
