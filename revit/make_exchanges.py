#!/usr/bin/env python3
"""Write the Revit exchange files for the three demo families. Plain Python 3, no Rhino, no Revit, no network.

    python revit/make_exchanges.py            -> examples/<name>/revit/<name>.exchange.json

Then in Revit: open revit/wise_revit_build.dyn in Dynamo (see revit/README.md).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from grmcp import exchange as X  # noqa: E402

# (family file, example name, stage, level prefix, origin in metres): the same layout as the Rhino demos
JOBS = [("turning_torso", "turning_torso", "RVT_torso", "TOR", (0.0, -550.0, 0.0)),
        ("gherkin", "gherkin", "RVT_gherkin", "GHK", (0.0, -300.0, 0.0)),
        ("shanghai_tower", "shanghai", "RVT_tower", "SHA", (0.0, 0.0, 0.0))]


def main():
    for fam, name, stage, prefix, origin in JOBS:
        out = os.path.join(ROOT, "examples", name, "revit")
        os.makedirs(out, exist_ok=True)
        r = X.write(os.path.join(ROOT, "families", fam + ".family.json"), os.path.join(out, name + ".exchange.json"),
                    name, stage, prefix, origin)
        e = r["expected"]
        print("%-14s levels %3d  floors %3d  massing %s  -> %s" % (name, e["levels"], e["floors"], e["massing"],
                                                                   os.path.relpath(r["saved"], ROOT)))


if __name__ == "__main__":
    main()
