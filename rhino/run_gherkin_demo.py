#! python3
"""In Rhino 8: _-RunPythonScript <repo>\\rhino\\run_gherkin_demo.py
Diagrid tower family after 30 St Mary Axe, built 300 m in front of the Shanghai row (y = -300)."""
import importlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_demo
importlib.reload(run_demo)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
run_demo.run(os.path.join(ROOT, "families", "gherkin.family.json"), "gherkin", "GH_gherkin", origin=(0.0, -300.0), variant_spacing=150.0)
