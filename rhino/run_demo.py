#! python3
# -*- coding: utf-8 -*-
"""Shared end-to-end runner: family spec -> Grasshopper definition -> checks -> sweep -> variants -> bake.

Launchers call run(...): run_tower_demo.py (Shanghai), run_gherkin_demo.py (30 St Mary Axe),
run_both_demo.py (both, then one picture and one Rhino file).
It never saves over your Rhino or Grasshopper files: everything goes to new files in examples\\<name>\\out\\.
"""
import importlib
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import Rhino
import scriptcontext as sc

from grmcp import tower, gherkin, torso, ghjson, family as F, compile as C, variants as V
import wise_gh as W

# Rhino keeps modules loaded between runs: reload so edits on disk are what runs
for _m in (tower, gherkin, torso, ghjson, F, C, V, W):
    importlib.reload(_m)

GEOM = {"twisting-tower": tower, "diagrid-tower": gherkin, "segmented-twist-tower": torso}


def _feature(family, vals):
    """How to track rotation on the plates: (mode, period in degrees)."""
    if family == "twisting-tower":
        return "max", 120.0
    if family == "segmented-twist-tower":
        return "max", 360.0
    return "min", 360.0 / int(round(vals["lightwells"]))


def run(family_file, name, stage, origin=(0.0, 0.0), variant_spacing=150.0, seed=7, picks=3):
    out = os.path.join(ROOT, "examples", name, "out")
    if not os.path.isdir(out):
        os.makedirs(out)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    report = {"family_file": family_file, "started": stamp, "steps": []}
    t0 = time.time()

    def step(label, **kw):
        kw["step"] = label
        kw["t"] = round(time.time() - t0, 2)
        report["steps"].append(kw)
        print("[grasshopper-revit-mcp] %s %s %s" % (name, label, "ok" if kw.get("ok", True) else "FAILED"))

    try:
        spec = F.load(family_file)
        fam = spec["family"]
        geom = GEOM[fam]
        chk = F.check(spec)
        step("rules", ok=chk["ok"], gate=chk["gate"], open=chk["open"], errors=chk["errors"])
        if not chk["ok"]:
            return report

        us = sc.doc.ModelUnitSystem
        if str(us) != "Meters":
            if sc.doc.Objects.Count == 0 and not sc.doc.Path:
                sc.doc.AdjustModelUnitSystem(Rhino.UnitSystem.Meters, False)
                step("units", ok=True, changed_from=str(us))
            else:
                step("units", ok=False, why="document is %s and not empty: open an empty metres document" % us)
                return report

        defn = C.definition(spec)
        with open(os.path.join(out, "%s.wise.ghjson" % name), "w", encoding="utf-8") as f:
            json.dump(defn, f, indent=2)

        doc = W.new_document(name)
        res = W.apply(defn, doc, solve=True)
        step("apply", ok=res["ok"], objects=res.get("objects"), wires=res.get("wires"), undo=res.get("undo_record"),
             errors=res.get("errors"), solve=res.get("solve"))
        if not res["ok"]:
            return report
        refs = res["refs"]
        outs = defn["metadata"]["extensions"]["wisestack.family"]["outputs"]

        def get(key):
            return W.output_items(doc, refs[str(outs[key][0])], outs[key][1])

        def measure(vals):
            plates, shape = get("plates")
            mode, period = _feature(fam, vals)
            m = W.measure_plates(plates, mode, period)
            gh_areas, _ = get("areas")
            if fam == "twisting-tower":
                exp = [tower.exact_plan_area(vals["apothem"], vals["bulge"], vals["corner"], fl["scale"]) for fl in tower.floors(vals)]
            elif fam == "segmented-twist-tower":
                exp = [torso.plate_area(vals) for _ in torso.floors(vals)]
            else:
                exp = [gherkin.plate_area(vals, fl["r"]) for fl in gherkin.floors(vals)]
            got = [float(x) for x in gh_areas if x is not None]
            ratios = [a / b for a, b in zip(got, exp) if b > 0]
            m["area_match_oracle"] = max(ratios, key=lambda r: abs(r - 1.0)) if ratios and len(got) == len(exp) else None
            msgs = W.messages(doc)
            m.update(gh_errors=len(msgs["errors"]), gh_warnings=len(msgs["warnings"]), plates_tree=shape)
            if "diagrid_lines" in outs:
                lines, _ = get("diagrid_lines")
                m["diagrid_members"] = len([x for x in lines if x is not None])
            if "spine_lines" in outs:
                lines, _ = get("spine_lines")
                m["spine_members"] = len([x for x in lines if x is not None])
            if "gap_plates" in outs:
                gp, _ = get("gap_plates")
                m["gap_levels"] = len([c for c in gp if c is not None and c.IsClosed and c.IsPlanar()])
                m["levels"] = m["floor_count"] + m["gap_levels"]
            m.pop("areas", None)
            return m, msgs

        base_vals = F.values(spec)
        base_vals.setdefault("twist_direction", spec["parameters"].get("twist_direction", {}).get("value", "ccw"))
        if "lens_radius" in spec["parameters"]:
            base_vals["lens_radius"] = spec["parameters"]["lens_radius"]["value"]
        m, msgs = measure(base_vals)
        asserts = F.evaluate_asserts(spec, m)
        step("checks", ok=all(a["status"] == "PASS" for a in asserts), measured=m, oracle=geom.metrics(base_vals),
             asserts=asserts, messages=msgs)

        sweep = []
        for knob in F.knobs(spec):
            lo, hi = spec["parameters"][knob]["band"]
            for v in (lo, hi):
                before = W.set_slider_by_nick(doc, knob, v)
                W.solve_doc(doc)
                vals = dict(base_vals)
                vals[knob] = v
                mm, _ = measure(vals)
                sweep.append({"knob": knob, "value": v, "floor_count": mm["floor_count"], "errors": mm["gh_errors"],
                              "expected_floors": geom.metrics(vals)["floor_count"],
                              "area_match_oracle": mm["area_match_oracle"]})
                W.set_slider_by_nick(doc, knob, before)
        W.solve_doc(doc)
        step("sweep", ok=all(s["floor_count"] == s["expected_floors"] and s["errors"] == 0 for s in sweep), results=sweep)

        ox, oy = origin
        bakes = []
        for key, role in (("plates", "plates"), ("slabs", "slabs"), ("gap_slabs", "gap_slabs"), ("skin", "skin"),
                          ("core", "core"), ("diagrid", "diagrid")):
            if key in outs:
                items, _ = get(key)
                bakes.append(W.bake(items, "WISE::%s::%s" % (stage, role), stage, role, offset=(ox, oy, 0.0)))
        step("bake", ok=all(b["baked"] > 0 for b in bakes), bakes=bakes)

        # earlier runs may have picked other variants: clear every variant of this family first
        cleared = 0
        for o in list(sc.doc.Objects):
            if (o.Attributes.GetUserString("wise.stage") or "").startswith(stage + "_variant_"):
                sc.doc.Objects.Delete(o, True)
                cleared += 1
        sl = V.shortlist(spec, n=12, seed=seed, pick=picks)
        vb = []
        for i, vid in enumerate(sl["picks"]):
            var = next(v for v in sl["variants"] if v["id"] == vid)
            for k, v in var["overrides"].items():
                W.set_slider_by_nick(doc, k, v)
            W.solve_doc(doc)
            vals = dict(base_vals)
            vals.update(var["overrides"])
            mm, _ = measure(vals)
            off = (ox + variant_spacing * (i + 1), oy, 0.0)
            bs = []
            for key in ("skin", "slabs", "gap_slabs", "core", "diagrid"):
                if key in outs:
                    items, _ = get(key)
                    bs.append(W.bake(items, "WISE::%s_variants::%s::%s" % (stage, vid, key), "%s_variant_%s" % (stage, vid), key, offset=off)["baked"])
            vb.append({"id": vid, "overrides": var["overrides"], "novelty": var["novelty"], "similarity": var["similarity"],
                       "floor_count": mm["floor_count"], "expected_floors": geom.metrics(vals)["floor_count"], "errors": mm["gh_errors"], "area_match_oracle": mm["area_match_oracle"],
                       "top_rotation_deg": mm["top_rotation_deg"], "baked": bs, "offset": off})
        for k in F.knobs(spec):
            W.set_slider_by_nick(doc, k, spec["parameters"][k]["value"])
        W.solve_doc(doc)
        step("variants", cleared_previous=cleared, ok=all(v["errors"] == 0 and v["floor_count"] == v["expected_floors"] for v in vb), seed=sl["seed"],
             sampled=sl["sampled"], in_family=sl["in_family"], front=sl["front"], picks=vb,
             all_scores=[{k: v.get(k) for k in ("id", "overrides", "novelty", "similarity", "in_family", "on_front", "why")} for v in sl["variants"]])

        files = []
        for ext in ("gh", "ghx"):
            try:
                files.append(W.save_copy(doc, os.path.join(out, "%s_family_%s.%s" % (name, stamp, ext))))
                # a stable copy next to the family's report, replaced on every successful run
                files.append(W.save_copy(doc, os.path.join(ROOT, "examples", name, "%s_family.%s" % (name, ext)), overwrite=True))
            except Exception as e:
                files.append({"ext": ext, "error": str(e)})
        for label, fn in (("view", lambda: W.capture_view(os.path.join(out, "%s_and_variants_%s.png" % (name, stamp)), "Perspective",
                                                           1800, 1100, ["WISE::%s" % stage])),
                          ("canvas", lambda: W.capture_canvas(os.path.join(out, "%s_canvas_%s.png" % (name, stamp))))):
            try:
                files.append(fn())
            except Exception as e:
                files.append({"capture": label, "error": str(e)})
        step("files", ok=True, files=files)
    except Exception:
        step("crash", ok=False, error=traceback.format_exc())
    finally:
        report["seconds"] = round(time.time() - t0, 2)
        report["verdict"] = "PASS" if all(s.get("ok", True) for s in report["steps"]) else "FAIL"
        with open(os.path.join(out, "report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str)
        print("[grasshopper-revit-mcp] %s verdict %s, report in %s" % (name, report["verdict"], os.path.join(out, "report.json")))
    return report
