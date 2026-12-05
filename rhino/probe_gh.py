#! python3
"""Read-only probe: is Grasshopper loadable in this Rhino, and what is the document? Writes probe.json next to the demo output."""
import json, os, sys
import Rhino, scriptcontext as sc
out = {"rhino": str(Rhino.RhinoApp.Version), "python": sys.version.split()[0], "doc": sc.doc.Name, "path": sc.doc.Path,
       "units": str(sc.doc.ModelUnitSystem), "objects": sc.doc.Objects.Count, "modified": sc.doc.Modified}
try:
    ghp = Rhino.RhinoApp.GetPlugInObject("Grasshopper")
    out["gh_plugin_object"] = ghp is not None
    out["gh_editor_loaded"] = bool(ghp.IsEditorLoaded()) if ghp is not None else None
except Exception as e:
    out["gh_error"] = repr(e)
try:
    out["safe_mode"] = bool(Rhino.Runtime.HostUtils.RunningInSafeMode) if hasattr(Rhino.Runtime.HostUtils, "RunningInSafeMode") else "unknown"
except Exception as e:
    out["safe_mode"] = repr(e)
d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "shanghai", "out")
os.makedirs(d, exist_ok=True)
json.dump(out, open(os.path.join(d, "probe.json"), "w"), indent=1)
print("probe written", out)
