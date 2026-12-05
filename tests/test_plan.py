import json
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from grmcp import plan as P  # noqa: E402


class TestVillaSavoyePlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = P.villa_savoye()

    def test_valid(self):
        self.assertEqual(P.validate(self.s), [])

    def test_grid_is_the_published_475(self):
        xs = sorted({c["center"][0] for c in self.s["columns"]})
        self.assertEqual(len(self.s["columns"]), 25)
        self.assertTrue(all(abs((b - a) - 4.75) < 1e-9 for a, b in zip(xs, xs[1:])))

    def test_ramp_flights_are_usable(self):
        ramps = [f for f in self.s["floors"] if f.get("kind") == "ramp"]
        self.assertEqual(len(ramps), 4)
        for f in ramps:
            run = math.dist(*[p[:2] for p in f["slope"]["arrow"]])
            self.assertLessEqual(f["slope"]["rise"] / run, 0.20)

    def test_ramp_climbs_to_the_roof(self):
        z = {l["name"]: l["z"] for l in self.s["levels"]}
        ramps = [f for f in self.s["floors"] if f.get("kind") == "ramp"]
        top = max(z[f["level"]] + f["offset"] + f["slope"]["rise"] for f in ramps)
        self.assertAlmostEqual(top, z["SAV 02 Roof"])

    def test_salon_and_garden_areas_near_published(self):
        rooms = {r["name"] for r in self.s["rooms"]}
        self.assertIn("Salon", rooms)
        notes = " ".join(self.s["notes"])
        self.assertIn("salon about", notes)

    def test_curve_closes_the_ground_floor(self):
        g = [f for f in self.s["floors"] if f["id"] == "F-ground"][0]
        self.assertEqual(g["loops"][0][0][0], "arc")

    def test_broken_spec_is_caught(self):
        bad = json.loads(json.dumps(self.s))
        bad["walls"][0]["type"] = "nope"
        bad["doors"].append({"wall": "missing", "at": 1, "width": 1, "height": 2})
        bad["floors"][0]["loops"][0][1][2] = [99, 99]
        probs = P.validate(bad)
        self.assertTrue(any("unknown type" in p for p in probs))
        self.assertTrue(any("unknown wall" in p for p in probs))
        self.assertTrue(any("not closed" in p for p in probs))

    def test_plan_png(self):
        d = tempfile.mkdtemp()
        out = P.plan_png(self.s, "SAV 01 First", os.path.join(d, "p.png"), px_per_m=10)
        self.assertTrue(os.path.getsize(out) > 1000)


if __name__ == "__main__":
    unittest.main()



class TestPlanServerTools(unittest.TestCase):
    def test_server_plan_tools(self):
        import importlib
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
        srv = importlib.import_module("gh_revit_mcp")
        d = tempfile.mkdtemp()
        out = os.path.join(d, "savoye.plan.json")
        res = srv.run_tool("plan_example", {"out": out})
        self.assertEqual(res["problems"], [])
        self.assertEqual(res["counts"]["columns"], 25)
        chk = srv.run_tool("plan_check", {"path": out})
        self.assertTrue(chk["ok"])
        self.assertEqual(chk["counts"]["cameras"], 9)
        png = os.path.join(d, "g.png")
        srv.run_tool("plan_drawing", {"path": out, "level": "SAV 00 Ground", "out": png})
        self.assertGreater(os.path.getsize(png), 1000)
        self.assertTrue({"plan_check", "plan_drawing", "plan_example"} <= {t[0] for t in srv.TOOLS})
