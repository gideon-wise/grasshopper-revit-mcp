#! python3
"""After the demos: one picture of all families and their variants, and a NEW Rhino file. Never overwrites."""
import importlib, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import Rhino, scriptcontext as sc
import wise_gh as W
importlib.reload(W)
stamp = time.strftime("%Y%m%d_%H%M%S")
out = os.path.join(ROOT, "examples")
print(W.capture_view(os.path.join(out, "all_families_%s.png" % stamp), "Perspective", 2000, 1200, ["WISE::GH_"]))
path = os.path.join(out, "all_families_%s.3dm" % stamp)
opts = Rhino.FileIO.FileWriteOptions(); opts.UpdateDocumentPath = False; opts.SuppressAllInput = True
print("saved %s: %s" % (sc.doc.WriteFile(path, opts), path))
