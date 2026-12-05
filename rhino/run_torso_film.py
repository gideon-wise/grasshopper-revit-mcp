#! python3
"""In Rhino 8, for a screen recording: _-RunPythonScript <repo>\\rhino\\run_torso_film.py

Same run as run_torso_demo.py (Turning Torso family: build, checks, slider sweep, bake, variants), but slowed down
and redrawn after every step so a recording shows the Grasshopper canvas and the Rhino viewport changing live.
Needs an empty metres document (the demo refuses to touch anything else).
"""
import importlib
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import Rhino  # noqa: E402
import scriptcontext as sc  # noqa: E402
import Grasshopper as gh  # noqa: E402

PAUSE = 0.35          # seconds held after each visible change


def pump(pause=PAUSE):
    sc.doc.Views.Redraw()
    canvas = gh.Instances.ActiveCanvas
    if canvas is not None:
        canvas.Refresh()
    end = time.time() + pause
    while time.time() < end:
        Rhino.RhinoApp.Wait()
        time.sleep(0.02)


def frame_view():
    view = sc.doc.Views.Find("Perspective", False)
    if view is None:
        return
    sc.doc.Views.ActiveView = view
    view.Maximized = True
    vp = view.ActiveViewport
    vp.SetCameraLocations(Rhino.Geometry.Point3d(230.0, -550.0, 95.0), Rhino.Geometry.Point3d(-170.0, -1160.0, 300.0))
    for name in ("Arctic", "Shaded"):
        mode = Rhino.Display.DisplayModeDescription.FindByName(name)
        if mode is not None:
            vp.DisplayMode = mode
            break
    view.Redraw()


import run_demo  # noqa: E402
importlib.reload(run_demo)
W = run_demo.W

_apply, _solve, _bake = W.apply, W.solve_doc, W.bake


def apply_slow(*a, **k):
    r = _apply(*a, **k)
    pump(1.5)
    return r


def solve_slow(*a, **k):
    r = _solve(*a, **k)
    pump()
    return r


def bake_slow(*a, **k):
    r = _bake(*a, **k)
    pump(0.15)
    return r


W.apply, W.solve_doc, W.bake = apply_slow, solve_slow, bake_slow
frame_view()
pump(1.0)
try:
    run_demo.run(os.path.join(ROOT, "families", "turning_torso.family.json"), "turning_torso", "GH_torso",
                 origin=(0.0, -550.0), variant_spacing=150.0)
finally:
    W.apply, W.solve_doc, W.bake = _apply, _solve, _bake
    frame_view()
    pump(0.5)
