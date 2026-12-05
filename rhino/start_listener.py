#! python3
"""In Rhino 8: _-RunPythonScript <repo>\\rhino\\start_listener.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gh_listener
gh_listener.start()
