#! python3
"""Inside Revit, in the Rhino that Rhino.Inside starts: _-RunPythonScript <repo>\\rhino\\revit_push_all.py
Pushes all three families into the open Revit project: levels, native floors and DirectShape massing.
Run it twice: the second run must replace, not duplicate (same counts)."""
import importlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import revit_push
importlib.reload(revit_push)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAM = os.path.join(ROOT, "families")
ONLY = os.environ.get("WISE_REVIT_ONLY", "")   # e.g. "turning_torso" to push one
JOBS = [("turning_torso", "turning_torso", "RVT_torso", "TOR", (0.0, -550.0, 0.0)),
        ("gherkin", "gherkin", "RVT_gherkin", "GHK", (0.0, -300.0, 0.0)),
        ("shanghai_tower", "shanghai", "RVT_tower", "SHA", (0.0, 0.0, 0.0))]
res = []
for fam, name, stage, prefix, origin in JOBS:
    if ONLY and ONLY not in (fam, name):
        continue
    r = revit_push.push(os.path.join(FAM, fam + ".family.json"), name, stage, prefix, origin)
    res.append({"name": name, "verdict": r["verdict"], "seconds": r.get("seconds"),
                "readback": next((s for s in r["steps"] if s["step"] == "readback"), None),
                "failed": [s for s in r["steps"] if not s.get("ok", True)]})
summary = {"run": time.strftime("%Y%m%d_%H%M%S"), "families": res,
           "verdict": "PASS" if res and all(x["verdict"] == "PASS" for x in res) else "FAIL"}
with open(os.path.join(ROOT, "examples", "revit_push_summary.json"), "w") as f:
    json.dump(summary, f, indent=2, default=str)
print("[grasshopper-revit-mcp] revit push all: " + summary["verdict"])
