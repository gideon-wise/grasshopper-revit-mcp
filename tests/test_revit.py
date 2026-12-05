"""Offline tests for the Revit leg: exchange files and revit/revit_build.py against a stand-in Revit API."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "revit"))

from grmcp import exchange as X, family as F  # noqa: E402

JOBS = [("turning_torso", "turning_torso", "RVT_torso", "TOR", (0.0, -550.0, 0.0), 54),
        ("gherkin", "gherkin", "RVT_gherkin", "GHK", (0.0, -300.0, 0.0), 41),
        ("shanghai_tower", "shanghai", "RVT_tower", "SHA", (0.0, 0.0, 0.0), 128)]


class ExchangeTests(unittest.TestCase):
    def test_valid_and_counts(self):
        for fam, name, stage, prefix, origin, n in JOBS:
            x = X.build(F.load(os.path.join(ROOT, "families", fam + ".family.json")), name, stage, prefix, origin)
            self.assertEqual(X.validate(x), [], name)
            self.assertEqual(len(x["levels"]), n, name)
            self.assertEqual(len(x["floors"]), n, name)

    def test_torso_top_floor_matches_ctbuh(self):
        x = X.build(F.load(os.path.join(ROOT, "families", "turning_torso.family.json")), "t", "s", "TOR")
        top = max(l["z"] for l in x["levels"] if l["kind"] == "floor")
        self.assertAlmostEqual(top, 178.8, delta=0.9)
        self.assertEqual(len([l for l in x["levels"] if l["kind"] == "gap"]), 9)

    def test_open_loop_is_caught(self):
        x = X.build(F.load(os.path.join(ROOT, "families", "gherkin.family.json")), "g", "s", "GHK")
        x["floors"][3]["loop"][0][1][0] += 0.5
        self.assertTrue(any("not closed" in e for e in X.validate(x)))

    def test_knob_override_outside_band_refused(self):
        with self.assertRaises(F.SpecError):
            X.build(F.load(os.path.join(ROOT, "families", "turning_torso.family.json")), "t", "s", "TOR", overrides={"side": 30})


class RevitBuildTests(unittest.TestCase):
    """revit_build.py run against tests/revit_stub.py: transactions, tags, rerun without duplicates, read-back."""

    @classmethod
    def setUpClass(cls):
        import revit_stub
        cls.doc, cls.model = revit_stub.install()
        import importlib
        import revit_build
        cls.R = importlib.reload(revit_build)      # bind to this stand-in, whatever ran before
        cls.tmp = tempfile.mkdtemp()
        cls.paths = []
        for fam, name, stage, prefix, origin, n in JOBS:
            p = os.path.join(cls.tmp, name + ".exchange.json")
            X.write(os.path.join(ROOT, "families", fam + ".family.json"), p, name, stage, prefix, origin)
            cls.paths.append(p)

    def test_build_rerun_remove(self):
        dry = self.R.build(self.paths[0], "dry", self.doc)
        self.assertEqual(dry["verdict"], "PASS")
        before = len(self.model["elements"])
        first = self.R.build_all(self.paths, "build", self.doc)
        self.assertTrue(all(r["verdict"] == "PASS" for r in first), json.dumps(first, default=str)[:800])
        n1 = len(self.model["elements"])
        # levels + floors + DirectShapes + slab types (270, 900 and 300 mm)
        self.assertEqual(n1 - before, (54 + 41 + 128) * 2 + 3 + 2 + 1 + 3)
        rb0 = first[0]["readback"]
        self.assertEqual(rb0["max_slab_thickness_error_m"], 0.0)
        second = self.R.build_all(self.paths, "build", self.doc)
        self.assertTrue(all(r["verdict"] == "PASS" for r in second))
        self.assertEqual(len(self.model["elements"]), n1, "a rerun must replace, not duplicate")
        rb = second[2]["readback"]
        self.assertEqual(rb["structural_floors"], 0)
        self.assertLess(abs(rb["floor_area_vs_exchange_worst"] - 1.0), 0.001)
        self.assertEqual(self.model.get("dups"), 3, "slab types are made once and reused")
        mass = next(st for st in second[0]["failed"] + [s for s in self.R.build(self.paths[0], "build", self.doc)["steps"]] if st["step"] == "massing")
        self.assertEqual(mass["geometry"]["spine"], {"smooth": 90, "triangulated": 0})
        self.assertEqual(mass["geometry"]["skin"], {"smooth": 9, "triangulated": 0})
        gone = self.R.build(self.paths[0], "remove", self.doc)
        self.assertEqual(gone["steps"][-1]["deleted"], 54 + 3)


class LoftFallbackTests(unittest.TestCase):
    def test_long_loft_falls_back_to_chunks_then_mesh(self):
        import revit_stub
        doc, model = revit_stub.install()
        import importlib
        import revit_build
        importlib.reload(revit_build)
        x = X.build(F.load(os.path.join(ROOT, "families", "shanghai_tower.family.json")), "s", "S", "SHA")
        g = x["massing"][0]
        model["max_loft"] = 17                      # one 128-profile loft refused, chunks of 16 (+1) accepted
        geo, smooth, mesh = revit_build.massing_geometry(g)
        self.assertEqual((smooth, mesh), (1, 0))
        self.assertEqual(len(geo), 8)
        model["max_loft"] = 1                       # every loft refused: triangulated fallback
        geo, smooth, mesh = revit_build.massing_geometry(g)
        self.assertEqual((smooth, mesh), (0, 1))


if __name__ == "__main__":
    unittest.main()
