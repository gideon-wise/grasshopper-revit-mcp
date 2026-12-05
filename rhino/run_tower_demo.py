#! python3
"""In Rhino 8: _-RunPythonScript <repo>\\rhino\\run_tower_demo.py
Twisting tower family after the Shanghai Tower, at the origin, variants every 150 m along x."""
import importlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_demo
importlib.reload(run_demo)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
run_demo.run(os.path.join(ROOT, "families", "shanghai_tower.family.json"), "shanghai", "GH_tower", origin=(0.0, 0.0), variant_spacing=150.0)
