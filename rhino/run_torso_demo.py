#! python3
"""In Rhino 8: _-RunPythonScript <repo>\\rhino\\run_torso_demo.py
Segmented twisting tower family after the Turning Torso, in a third row (y = -550)."""
import importlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_demo
importlib.reload(run_demo)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
run_demo.run(os.path.join(ROOT, "families", "turning_torso.family.json"), "turning_torso", "GH_torso", origin=(0.0, -550.0), variant_spacing=150.0)
