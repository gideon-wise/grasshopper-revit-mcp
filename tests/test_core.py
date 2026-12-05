"""Offline tests: no Rhino needed. python -m unittest discover tests"""
import json
import math
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

from grmcp import compile as C, family as F, ghjson as G, tower as T, variants as V  # noqa: E402

FAMILY = os.path.join(ROOT, "families", "shanghai_tower.family.json")
GHERKIN = os.path.join(ROOT, "families", "gherkin.family.json")


class TowerTests(unittest.TestCase):
    def test_plan_closes(self):
        arcs = T.plan_arcs(32, 110, 8, 37.0, 0.7)
        for i in range(6):
            cx, cy, r, a0, sw = arcs[i]
            nx, ny, nr, na0, _ = arcs[(i + 1) % 6]
            end = (cx + r * math.cos(a0 + sw), cy + r * math.sin(a0 + sw))
            start = (nx + nr * math.cos(na0), ny + nr * math.sin(na0))
            self.assertAlmostEqual(end[0], start[0], places=6)
            self.assertAlmostEqual(end[1], start[1], places=6)
        self.assertAlmostEqual(sum(a[4] for a in arcs), 2 * math.pi, places=6)

    def test_area_exact_matches_dense_polygon(self):
        exact = T.exact_plan_area(32, 110, 8)
        poly = T.polygon_area(T.plan_polygon(32, 110, 8, per_arc=400))
        self.assertAlmostEqual(exact / poly, 1.0, places=5)

    def test_bad_parameters_fail_loudly(self):
        with self.assertRaises(ValueError):
            T.plan_arcs(32, 20, 8)          # side radius smaller than the apothem

    def test_shanghai_metrics(self):
        m = T.metrics(F.values(F.load(FAMILY)))
        self.assertEqual(m["floor_count"], 128)
        self.assertAlmostEqual(m["top_level_z"], 583.4, delta=0.1)
        self.assertAlmostEqual(m["top_rotation_deg"], 120.0)
        self.assertAlmostEqual(m["top_scale"], 0.45, places=6)


class FamilyTests(unittest.TestCase):
    def test_gate_blocked_until_assumptions_approved(self):
        spec = F.load(FAMILY)
        r = F.check(spec)
        self.assertTrue(r["ok"])
        self.assertEqual(r["gate"], "blocked")
        for p in spec["parameters"].values():
            if p["basis"] == "assumed":
                p["approved"] = "test"
        self.assertEqual(F.check(spec)["gate"], "pass")

    def test_invariants_cannot_vary(self):
        spec = F.load(FAMILY)
        with self.assertRaises(F.SpecError):
            F.values(spec, {"floors": 100})
        with self.assertRaises(F.SpecError):
            F.values(spec, {"twist_deg": 300})      # outside its band

    def test_missing_source_is_an_error(self):
        spec = F.load(FAMILY)
        spec["parameters"]["twist_deg"].pop("source")
        self.assertFalse(F.check(spec)["ok"])


class VariantTests(unittest.TestCase):
    def test_seeded_and_in_band(self):
        spec = F.load(FAMILY)
        a, b = V.sample(spec, 8, 3), V.sample(spec, 8, 3)
        self.assertEqual(a, b)
        for v in a:
            for k, x in v["overrides"].items():
                lo, hi = spec["parameters"][k]["band"]
                self.assertTrue(lo - 1e-9 <= x <= hi + 1e-9, (k, x))

    def test_shortlist(self):
        r = V.shortlist(F.load(FAMILY), 12, 7, 3)
        self.assertEqual(len(r["picks"]), 3)
        self.assertTrue(set(r["front"]) <= set(v["id"] for v in r["variants"] if v["in_family"]))

    def test_identical_tower_is_fully_similar(self):
        vals = F.values(F.load(FAMILY))
        self.assertAlmostEqual(V.similarity(vals, vals), 1.0)


class GhJsonTests(unittest.TestCase):
    def test_compiled_definition_is_valid(self):
        d = C.tower_definition(F.load(FAMILY))
        self.assertEqual(G.validate(d), [])
        names = [c["name"] for c in d["components"]]
        self.assertIn("Python 3 Script", names)

    def test_invented_guid_rejected(self):
        d = {"schema": "1.0", "components": [{"id": 1, "name": "Loft", "componentGuid": "00000000-0000-4000-8000-000000000000"}]}
        self.assertTrue(any("resolve it by name" in e for e in G.validate(d)))

    def test_script_without_outputs_rejected(self):
        c = G.python3(1, "s", "#! python 3\nclass Script_Instance: pass", ["a"], [], 0, 0)
        self.assertTrue(any("no outputs" in e for e in G.validate({"schema": "1.0", "components": [c]})))

    def test_script_component_runs_with_stub_rhino(self):
        class Any(object):
            def __init__(self, *a, **k):
                self.items = []

            def Append(self, x):
                self.items.append(x)

        rg = types.ModuleType("Rhino.Geometry")
        for n in ("PolyCurve", "Plane", "Point3d", "Arc", "Circle", "Interval"):
            setattr(rg, n, Any)
        rg.Vector3d = types.SimpleNamespace(XAxis=1, YAxis=2)
        rh = types.ModuleType("Rhino")
        rh.Geometry = rg
        ghm = types.ModuleType("Grasshopper")
        ghm.Kernel = types.SimpleNamespace(GH_ScriptInstance=object)
        saved = {k: sys.modules.get(k) for k in ("Rhino", "Rhino.Geometry", "Grasshopper")}
        sys.modules.update({"Rhino": rh, "Rhino.Geometry": rg, "Grasshopper": ghm})
        try:
            spec = F.load(FAMILY)
            code = C.script_code(spec)
            g = {}
            exec(code, g)
            plates, levels, info = g["Script_Instance"]().RunScript(128, 4.594, 32, 110, 8, 120, 0.45, 1.0)
            self.assertEqual(len(plates), 128)
            self.assertEqual(len(plates[0].items), 6)
            self.assertAlmostEqual(levels[-1], 583.438, places=3)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


class GherkinTests(unittest.TestCase):
    def test_published_numbers(self):
        from grmcp import gherkin
        m = gherkin.metrics(F.values(F.load(GHERKIN)))
        self.assertEqual(m["floor_count"], 41)
        self.assertAlmostEqual(m["top_level_z"], 167.1, places=6)
        self.assertAlmostEqual(m["widest_diameter"], 56.15, places=3)
        self.assertEqual(m["widest_level"], 17)
        self.assertAlmostEqual(m["top_rotation_deg"], -200)
        self.assertEqual(m["diagrid_members"], 720)

    def test_diameter_at_level_38_matches_secondary_source(self):
        from grmcp import gherkin
        v = F.values(F.load(GHERKIN))
        self.assertAlmostEqual(2 * gherkin.radius_at(v, gherkin.level_z(v, 38)), 30.0, delta=0.1)

    def test_plate_area_exact(self):
        from grmcp import gherkin
        v = F.values(F.load(GHERKIN))
        pts = []
        for s in gherkin.plate_segments(v, 28.0, 13.0):
            if s[0] == "line":
                pts.append((s[1], s[2]))
            else:
                _, cx, cy, r, a0, sw = s
                pts += [(cx + r * math.cos(a0 + sw * i / 400.0), cy + r * math.sin(a0 + sw * i / 400.0)) for i in range(400)]
        self.assertAlmostEqual(T.polygon_area(pts) / gherkin.plate_area(v, 28.0), 1.0, places=5)

    def test_compiles_and_variants(self):
        spec = F.load(GHERKIN)
        self.assertEqual(G.validate(C.definition(spec)), [])
        r = V.shortlist(spec, 12, 7, 3)
        self.assertEqual(len(r["picks"]), 3)


class TorsoTests(unittest.TestCase):
    TORSO = os.path.join(ROOT, "families", "turning_torso.family.json")

    def test_published_numbers(self):
        from grmcp import torso
        m = torso.metrics(F.values(F.load(self.TORSO)))
        self.assertEqual(m["levels"], 54)
        self.assertEqual(m["floor_count"], 45)
        self.assertAlmostEqual(m["top_level_z"], 178.8, delta=0.9)
        self.assertAlmostEqual(m["total_twist_deg"], -90.0)
        self.assertAlmostEqual(m["height_to_crown"], 190.0, delta=0.1)
        self.assertTrue(400 <= m["base_area"] <= 560)
        self.assertEqual(m["spine_members"], 90)

    def test_compiles(self):
        self.assertEqual(G.validate(C.definition(F.load(self.TORSO))), [])


class BandEdgeTests(unittest.TestCase):
    def test_all_families_build_at_band_edges(self):
        for f in ("shanghai_tower", "gherkin", "turning_torso"):
            spec = F.load(os.path.join(ROOT, "families", f + ".family.json"))
            self.assertEqual(V.edge_check(spec), [], f)

    def test_bad_band_is_caught(self):
        spec = F.load(os.path.join(ROOT, "families", "turning_torso.family.json"))
        spec["parameters"]["side"]["band"] = [17.0, 20.0]
        self.assertTrue(any(x["knob"] == "side" for x in V.edge_check(spec)))


class ServerTests(unittest.TestCase):
    def test_tools_list_and_family_call(self):
        import gh_revit_mcp as S
        r = S.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [t["name"] for t in r["result"]["tools"]]
        self.assertIn("gh_apply", names)
        self.assertIn("family_variants", names)
        r = S.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                      "params": {"name": "family_check", "arguments": {"path": FAMILY}}})
        body = json.loads(r["result"]["content"][0]["text"])
        self.assertEqual(body["gate"], "blocked")

    def test_rhino_unreachable_is_reported_not_raised(self):
        import gh_revit_mcp as S
        S.PORT = 1   # nothing listens there
        r = S.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "gh_status", "arguments": {}}})
        self.assertTrue(r["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
