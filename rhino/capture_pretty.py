#! python3
"""Presentation capture of everything on WISE::GH_ layers: Arctic display, plate curves hidden, then restored."""
import importlib, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import Rhino, scriptcontext as sc
import wise_gh as W
importlib.reload(W)
W.hide_gh_preview()
view = sc.doc.Views.ActiveView
vp = view.ActiveViewport
old_mode = vp.DisplayMode
mode = Rhino.Display.DisplayModeDescription.FindByName("Arctic")
hidden = []
for i in range(sc.doc.Layers.Count):
    lay = sc.doc.Layers[i]
    if lay.FullPath.startswith("WISE::GH_") and lay.Name == "plates" and lay.IsVisible:
        lay.IsVisible = False
        lay.CommitChanges() if hasattr(lay, "CommitChanges") else None
        hidden.append(i)
if mode is not None:
    vp.DisplayMode = mode
stamp = time.strftime("%Y%m%d_%H%M%S")
res = W.capture_view(os.path.join(ROOT, "examples", "both_families_arctic_%s.png" % stamp), vp.Name, 2400, 1350, ["WISE::GH_"], hide_preview=False)
vp.DisplayMode = old_mode
for i in hidden:
    sc.doc.Layers[i].IsVisible = True
sc.doc.Views.Redraw()
print(res)
